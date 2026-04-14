output "service_name" {
  value = google_cloud_run_v2_service.frontend.name
}

output "cloud_run_url" {
  description = "Direct Cloud Run URL — bypasses the LB+CDN, useful for sanity tests"
  value       = google_cloud_run_v2_service.frontend.uri
}

output "lb_ip" {
  value = google_compute_global_address.frontend.address
}

output "frontend_url" {
  description = "Public HTTPS URL behind Cloud CDN — the canonical frontend"
  value       = "https://${local.cert_domain}"
}

output "ssl_cert_domain" {
  value = local.cert_domain
}
