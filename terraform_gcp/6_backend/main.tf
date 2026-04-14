###############################################################################
# Upstream state lookups
###############################################################################

data "terraform_remote_state" "network" {
  backend = "gcs"
  config  = { bucket = "cyber-analyzer-492905-tf-state", prefix = "1_network" }
}

data "terraform_remote_state" "database" {
  backend = "gcs"
  config  = { bucket = "cyber-analyzer-492905-tf-state", prefix = "2_database" }
}

data "terraform_remote_state" "registry" {
  backend = "gcs"
  config  = { bucket = "cyber-analyzer-492905-tf-state", prefix = "3_artifact_registry" }
}

data "terraform_remote_state" "pubsub" {
  backend = "gcs"
  config  = { bucket = "cyber-analyzer-492905-tf-state", prefix = "5_pubsub" }
}

###############################################################################
# Service accounts — one per Cloud Run service, least privilege
###############################################################################

locals {
  # Services that live on Cloud Run. `ingest` and `researcher` are intentionally
  # skipped per the migration plan's cutline.
  services = ["api", "planner", "tagger", "reporter", "charter", "retirement"]

  # Which secrets each service needs to read at runtime.
  secrets_per_service = {
    api        = ["alex-db-password", "alex-clerk-secret-key", "alex-clerk-jwks-url", "alex-clerk-publishable-key"]
    planner    = ["alex-db-password", "alex-openai-api-key", "alex-polygon-api-key"]
    tagger     = ["alex-db-password", "alex-openai-api-key", "alex-polygon-api-key"]
    reporter   = ["alex-db-password", "alex-openai-api-key", "alex-polygon-api-key"]
    charter    = ["alex-db-password", "alex-openai-api-key", "alex-polygon-api-key"]
    retirement = ["alex-db-password", "alex-openai-api-key", "alex-polygon-api-key"]
  }

  # Env var name for the DB password inside each Cloud Run container.
  secret_env_name = {
    "alex-db-password"           = "DB_PASSWORD"
    "alex-openai-api-key"        = "OPENAI_API_KEY"
    "alex-clerk-secret-key"      = "CLERK_SECRET_KEY"
    "alex-clerk-jwks-url"        = "CLERK_JWKS_URL"
    "alex-clerk-publishable-key" = "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY"
    "alex-polygon-api-key"       = "POLYGON_API_KEY"
  }
}

resource "google_service_account" "service_sa" {
  for_each     = toset(local.services)
  account_id   = "alex-${each.value}-sa"
  display_name = "Cloud Run runtime SA: ${each.value}"
}

# Allow each service SA to read its assigned secrets
resource "google_secret_manager_secret_iam_member" "service_secret_access" {
  for_each = {
    for pair in flatten([
      for svc, secs in local.secrets_per_service : [
        for s in secs : { key = "${svc}:${s}", svc = svc, secret = s }
      ]
    ]) : pair.key => pair
  }

  project   = var.project_id
  secret_id = each.value.secret
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.service_sa[each.value.svc].email}"
}

# Allow each service SA to connect to Cloud SQL (for password+private IP auth
# this isn't strictly required, but needed if we later switch to IAM auth).
resource "google_project_iam_member" "cloudsql_client" {
  for_each = toset(local.services)
  project  = var.project_id
  role     = "roles/cloudsql.client"
  member   = "serviceAccount:${google_service_account.service_sa[each.value].email}"
}

###############################################################################
# Cloud Run v2 services
###############################################################################

locals {
  db_host = data.terraform_remote_state.database.outputs.private_ip_address

  # Common env vars that every backend service receives.
  base_env = {
    CLOUD_PROVIDER   = "gcp"
    GCP_PROJECT_ID   = var.project_id
    GCP_REGION       = var.region
    DB_HOST          = local.db_host
    DB_NAME          = "alex"
    DB_USER          = "alex_app"
    DB_SSLMODE       = "require"
    OPENAI_MODEL     = "gpt-5-nano"
    PUBSUB_TOPIC     = "analysis-jobs"
    VECTOR_NAMESPACE = "research"
    POLYGON_PLAN     = "free"
  }
}

resource "google_cloud_run_v2_service" "service" {
  for_each = toset(local.services)

  name                = "alex-${each.value}"
  location            = var.region
  deletion_protection = false

  # All services accept public HTTPS. Access is gated by IAM invoker bindings
  # (allUsers on api; specific SAs on every other service), and the API
  # additionally enforces Clerk JWT auth in-app.
  ingress = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.service_sa[each.value].email

    # Direct VPC egress — Cloud Run puts an interface in our subnet so it can
    # reach Cloud SQL's private IP without a serverless connector.
    vpc_access {
      network_interfaces {
        network    = data.terraform_remote_state.network.outputs.network_name
        subnetwork = data.terraform_remote_state.network.outputs.subnet_name
      }
      egress = "PRIVATE_RANGES_ONLY"
    }

    scaling {
      min_instance_count = 0
      max_instance_count = each.value == "planner" ? 3 : 5
    }

    timeout = each.value == "planner" ? "900s" : "300s"

    containers {
      # On first apply we use a placeholder image so Cloud Run accepts the
      # resource. GH Actions (deploy-backend.yml) replaces the image on every
      # push to main; `ignore_changes = [containers[0].image]` below keeps
      # terraform from fighting those subsequent updates.
      image = var.placeholder_image

      resources {
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }
        cpu_idle          = true
        startup_cpu_boost = true
      }

      ports {
        container_port = 8080
      }

      dynamic "env" {
        for_each = local.base_env
        content {
          name  = env.key
          value = env.value
        }
      }

      env {
        name  = "FRONTEND_URL"
        value = var.frontend_origin
      }

      # API needs explicit CORS allowlist for the browser → cross-origin fetches.
      # The frontend Cloud Run + LB sslip.io domain + localhost dev all need to
      # be allowed. FastAPI's CORSMiddleware reads the comma-separated list.
      dynamic "env" {
        for_each = each.value == "api" ? {
          CORS_ORIGINS = join(",", [
            "https://34-49-17-192.sslip.io",
            "https://alex-frontend-2i32qrsysq-ew.a.run.app",
            "https://alex-frontend-${data.google_project.current.number}.${var.region}.run.app",
            "http://localhost:3000",
          ])
        } : {}
        content {
          name  = env.key
          value = env.value
        }
      }

      # Planner needs to know how to reach the four worker services.
      # On AWS these were Lambda function names; on GCP they're Cloud Run URLs
      # that the OIDC invoker (`backend/common/invoker.py`) POSTs to.
      # We construct URLs using the deterministic `{name}-{project_number}.{region}.run.app`
      # format rather than referencing the sibling resources, otherwise terraform
      # sees a self-cycle on the `google_cloud_run_v2_service.service` for_each.
      dynamic "env" {
        for_each = each.value == "planner" ? {
          TAGGER_URL     = "https://alex-tagger-${data.google_project.current.number}.${var.region}.run.app"
          REPORTER_URL   = "https://alex-reporter-${data.google_project.current.number}.${var.region}.run.app"
          CHARTER_URL    = "https://alex-charter-${data.google_project.current.number}.${var.region}.run.app"
          RETIREMENT_URL = "https://alex-retirement-${data.google_project.current.number}.${var.region}.run.app"
        } : {}
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = toset(local.secrets_per_service[each.value])
        content {
          name = local.secret_env_name[env.value]
          value_source {
            secret_key_ref {
              secret  = env.value
              version = "latest"
            }
          }
        }
      }

      startup_probe {
        http_get {
          path = "/healthz"
          port = 8080
        }
        initial_delay_seconds = 5
        period_seconds        = 10
        failure_threshold     = 12
        timeout_seconds       = 5
      }
    }
  }

  lifecycle {
    # On first apply we deploy the placeholder `hello` image; GH Actions updates
    # the tag on every deploy. Terraform should not fight that.
    ignore_changes = [
      template[0].containers[0].image,
      client,
      client_version,
    ]
  }
}

###############################################################################
# IAM invoker bindings — who can call whom
###############################################################################

# Public access to the API only (Clerk JWT is checked by the API itself).
resource "google_cloud_run_v2_service_iam_member" "api_public" {
  project  = var.project_id
  location = google_cloud_run_v2_service.service["api"].location
  name     = google_cloud_run_v2_service.service["api"].name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# API SA is the one that publishes to Pub/Sub — no Cloud Run invoker needed.
resource "google_pubsub_topic_iam_member" "api_can_publish" {
  project = var.project_id
  topic   = data.terraform_remote_state.pubsub.outputs.topic_name
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:${google_service_account.service_sa["api"].email}"
}

# pubsub-pusher SA is granted invoker on the planner, so Pub/Sub push delivery
# (authenticated with pubsub-pusher's OIDC token) can reach /pubsub.
resource "google_cloud_run_v2_service_iam_member" "pubsub_can_invoke_planner" {
  project  = var.project_id
  location = google_cloud_run_v2_service.service["planner"].location
  name     = google_cloud_run_v2_service.service["planner"].name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${data.terraform_remote_state.pubsub.outputs.pubsub_pusher_sa_email}"
}

# Planner invokes the four worker agents — so its SA needs invoker on each.
resource "google_cloud_run_v2_service_iam_member" "planner_to_workers" {
  for_each = toset(["tagger", "reporter", "charter", "retirement"])

  project  = var.project_id
  location = google_cloud_run_v2_service.service[each.value].location
  name     = google_cloud_run_v2_service.service[each.value].name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.service_sa["planner"].email}"
}

###############################################################################
# Pub/Sub push subscription → planner /pubsub
###############################################################################

resource "google_pubsub_subscription" "analysis_jobs_to_planner" {
  name  = "analysis-jobs-to-planner"
  topic = data.terraform_remote_state.pubsub.outputs.topic_id

  ack_deadline_seconds       = 600
  message_retention_duration = "86400s"

  push_config {
    push_endpoint = "${google_cloud_run_v2_service.service["planner"].uri}/pubsub"

    oidc_token {
      service_account_email = data.terraform_remote_state.pubsub.outputs.pubsub_pusher_sa_email
      audience              = google_cloud_run_v2_service.service["planner"].uri
    }
  }

  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "600s"
  }

  dead_letter_policy {
    dead_letter_topic     = data.terraform_remote_state.pubsub.outputs.dlq_topic_id
    max_delivery_attempts = 5
  }

  depends_on = [
    google_cloud_run_v2_service_iam_member.pubsub_can_invoke_planner,
  ]
}

# Pub/Sub subscriber SA (auto-created) needs publish rights on the DLQ topic
# so it can push failed messages there.
data "google_project" "current" {}

resource "google_pubsub_topic_iam_member" "pubsub_publisher_to_dlq" {
  project = var.project_id
  topic   = data.terraform_remote_state.pubsub.outputs.dlq_topic_name
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-pubsub.iam.gserviceaccount.com"
}

resource "google_pubsub_subscription_iam_member" "pubsub_subscriber_from_sub" {
  project      = var.project_id
  subscription = google_pubsub_subscription.analysis_jobs_to_planner.name
  role         = "roles/pubsub.subscriber"
  member       = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-pubsub.iam.gserviceaccount.com"
}
