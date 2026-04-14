output "service_urls" {
  description = "HTTPS URL for each Cloud Run service"
  value = {
    for name, svc in google_cloud_run_v2_service.service : name => svc.uri
  }
}

output "service_sa_emails" {
  description = "Runtime service account email for each service"
  value = {
    for name, sa in google_service_account.service_sa : name => sa.email
  }
}

output "api_url" {
  value = google_cloud_run_v2_service.service["api"].uri
}

output "planner_url" {
  value = google_cloud_run_v2_service.service["planner"].uri
}
