output "repository_id" {
  value = google_artifact_registry_repository.alex_images.repository_id
}

output "repository_url" {
  description = "Docker image prefix — use as <repository_url>/<service>:<tag>"
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.alex_images.repository_id}"
}
