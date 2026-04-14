###############################################################################
# Frontend = NextJS SSR on Cloud Run + Cloud CDN + global HTTPS Load Balancer.
#
# This is the GCP equivalent of CloudFront-in-front-of-S3 from the AWS deploy
# (Guide 7), upgraded to SSR so the app is dynamic instead of a static dump.
#
# Layout:
#   alex-frontend (Cloud Run, Node SSR) ←  serverless NEG  ←  backend service
#                                                                     ↑
#                                                          (Cloud CDN enabled)
#                                                                     ↑
#                                                                  URL map
#                                                                     ↑
#                                              target HTTPS proxy + managed cert
#                                                                     ↑
#                                              global forwarding rule (port 443)
#                                                                     ↑
#                                                  reserved global static IP
#
# We use a sslip.io-derived hostname for the managed SSL cert because the
# project doesn't yet own a domain. `<lb-ip>.sslip.io` resolves to <lb-ip>
# without any DNS setup needed.
###############################################################################

variable "image_tag" {
  description = "Frontend image tag. GH Actions sets this; default is the placeholder."
  type        = string
  default     = "ssr-v1"
}

variable "placeholder_image" {
  type    = string
  default = "us-docker.pkg.dev/cloudrun/container/hello"
}

# A leftover GCS bucket from the previous static-deploy attempt. Kept around
# (force_destroy=true) so previously-uploaded files don't break anything; the
# CDN no longer points at it.
resource "random_id" "suffix" {
  byte_length = 2
}

###############################################################################
# Cloud Run service — SSR NextJS
###############################################################################

resource "google_service_account" "frontend" {
  account_id   = "alex-frontend-sa"
  display_name = "Cloud Run runtime SA: frontend"
}

resource "google_cloud_run_v2_service" "frontend" {
  name                = "alex-frontend"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account = google_service_account.frontend.email

    scaling {
      min_instance_count = 0
      max_instance_count = 5
    }

    timeout = "60s"

    containers {
      image = var.placeholder_image

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
        cpu_idle          = true
        startup_cpu_boost = true
      }

      ports {
        container_port = 8080
      }

      # All NEXT_PUBLIC_* vars are baked into the build, not runtime — so we
      # don't pass them here. Anything we DO pass at runtime (none for now)
      # would be SSR-only env.
      env {
        name  = "NEXT_TELEMETRY_DISABLED"
        value = "1"
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].containers[0].image, client, client_version]
  }
}

# Public access — the SSR pages are intentionally public; Clerk gates auth.
resource "google_cloud_run_v2_service_iam_member" "frontend_public" {
  project  = var.project_id
  location = google_cloud_run_v2_service.frontend.location
  name     = google_cloud_run_v2_service.frontend.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

###############################################################################
# Reserve a global IPv4 — needed before the SSL cert (whose domain encodes it)
###############################################################################

resource "google_compute_global_address" "frontend" {
  name = "alex-frontend-ip"
}

###############################################################################
# Serverless NEGs — one per Cloud Run service the LB fronts
###############################################################################

resource "google_compute_region_network_endpoint_group" "frontend" {
  name                  = "alex-frontend-neg"
  region                = var.region
  network_endpoint_type = "SERVERLESS"

  cloud_run {
    service = google_cloud_run_v2_service.frontend.name
  }
}

resource "google_compute_region_network_endpoint_group" "api" {
  name                  = "alex-api-neg"
  region                = var.region
  network_endpoint_type = "SERVERLESS"

  cloud_run {
    service = "alex-api"
  }
}

###############################################################################
# Backend services
###############################################################################

# Frontend backend — static-asset CDN caching enabled.
resource "google_compute_backend_service" "frontend" {
  name                  = "alex-frontend-backend"
  enable_cdn            = true
  load_balancing_scheme = "EXTERNAL_MANAGED"
  protocol              = "HTTPS"

  backend {
    group = google_compute_region_network_endpoint_group.frontend.id
  }

  cdn_policy {
    cache_mode                   = "CACHE_ALL_STATIC"
    default_ttl                  = 3600
    client_ttl                   = 3600
    max_ttl                      = 86400
    negative_caching             = true
    serve_while_stale            = 86400
    signed_url_cache_max_age_sec = 0
  }

  log_config {
    enable      = true
    sample_rate = 1.0
  }
}

# API backend — no CDN. POST/PUT/DELETE responses must never be cached, and
# the dynamic GETs are user-scoped via Clerk JWT.
resource "google_compute_backend_service" "api" {
  name                  = "alex-api-backend"
  enable_cdn            = false
  load_balancing_scheme = "EXTERNAL_MANAGED"
  protocol              = "HTTPS"

  backend {
    group = google_compute_region_network_endpoint_group.api.id
  }

  log_config {
    enable      = true
    sample_rate = 1.0
  }
}

###############################################################################
# Managed SSL cert (domain via sslip.io, which auto-resolves to the LB IP)
###############################################################################

locals {
  cert_domain = "${replace(google_compute_global_address.frontend.address, ".", "-")}.sslip.io"
}

resource "google_compute_managed_ssl_certificate" "frontend" {
  name = "alex-frontend-cert-${random_id.suffix.hex}"

  managed {
    domains = [local.cert_domain]
  }
}

###############################################################################
# URL map → target HTTPS proxy → forwarding rule
###############################################################################

resource "google_compute_url_map" "frontend" {
  name            = "alex-frontend-urlmap"
  default_service = google_compute_backend_service.frontend.id

  # Single-origin model — `/api/*` goes to the API Cloud Run, everything else
  # to the frontend Cloud Run. Browser only ever sees one host, so CORS is
  # moot and Clerk's JWT cookies stay first-party.
  host_rule {
    hosts        = ["*"]
    path_matcher = "main"
  }

  path_matcher {
    name            = "main"
    default_service = google_compute_backend_service.frontend.id

    path_rule {
      paths   = ["/api", "/api/*"]
      service = google_compute_backend_service.api.id
    }
  }
}

resource "google_compute_target_https_proxy" "frontend" {
  name             = "alex-frontend-https-proxy"
  url_map          = google_compute_url_map.frontend.id
  ssl_certificates = [google_compute_managed_ssl_certificate.frontend.id]
}

resource "google_compute_global_forwarding_rule" "frontend" {
  name                  = "alex-frontend-forwarding-rule"
  ip_address            = google_compute_global_address.frontend.address
  port_range            = "443"
  target                = google_compute_target_https_proxy.frontend.id
  load_balancing_scheme = "EXTERNAL_MANAGED"
}

# HTTP → HTTPS redirect (so http://<host>/ takes the user to https://<host>/)
resource "google_compute_url_map" "redirect" {
  name = "alex-frontend-redirect-urlmap"

  default_url_redirect {
    https_redirect         = true
    redirect_response_code = "MOVED_PERMANENTLY_DEFAULT"
    strip_query            = false
  }
}

resource "google_compute_target_http_proxy" "redirect" {
  name    = "alex-frontend-http-proxy"
  url_map = google_compute_url_map.redirect.id
}

resource "google_compute_global_forwarding_rule" "redirect" {
  name                  = "alex-frontend-redirect-rule"
  ip_address            = google_compute_global_address.frontend.address
  port_range            = "80"
  target                = google_compute_target_http_proxy.redirect.id
  load_balancing_scheme = "EXTERNAL_MANAGED"
}
