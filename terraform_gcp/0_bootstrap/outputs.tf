output "state_bucket" {
  description = "GCS bucket for terraform state — set as backend config in modules 1-7"
  value       = google_storage_bucket.tf_state.name
}

output "wif_provider" {
  description = "Fully-qualified WIF provider resource — paste into GH Secret GCP_WIF_PROVIDER"
  value       = "projects/${var.project_number}/locations/global/workloadIdentityPools/${google_iam_workload_identity_pool.github.workload_identity_pool_id}/providers/${google_iam_workload_identity_pool_provider.github.workload_identity_pool_provider_id}"
}

output "tf_applier_sa_email" {
  description = "Paste into GH Secret GCP_TF_APPLIER_SA"
  value       = google_service_account.tf_applier.email
}

output "backend_deployer_sa_email" {
  description = "Paste into GH Secret GCP_BACKEND_DEPLOYER_SA"
  value       = google_service_account.backend_deployer.email
}

output "frontend_deployer_sa_email" {
  description = "Paste into GH Secret GCP_FRONTEND_DEPLOYER_SA"
  value       = google_service_account.frontend_deployer.email
}

output "region" {
  value = var.region
}

output "project_id" {
  value = var.project_id
}
