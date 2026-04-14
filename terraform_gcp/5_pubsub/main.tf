resource "google_pubsub_topic" "analysis_jobs" {
  name = "analysis-jobs"

  message_retention_duration = "86600s" # ~24h
}

resource "google_pubsub_topic" "analysis_jobs_dlq" {
  name = "analysis-jobs-dlq"
}

# Dedicated SA that Pub/Sub uses to invoke the planner Cloud Run service via OIDC
resource "google_service_account" "pubsub_pusher" {
  account_id   = "pubsub-pusher"
  display_name = "Pub/Sub Pusher → Planner"
  description  = "Identity Pub/Sub assumes when delivering messages to planner's HTTPS endpoint"
}

# The default Pub/Sub service agent needs roles/iam.serviceAccountTokenCreator
# on pubsub_pusher to mint OIDC tokens for push delivery.
data "google_project" "current" {}

resource "google_service_account_iam_member" "pubsub_token_creator" {
  service_account_id = google_service_account.pubsub_pusher.name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-pubsub.iam.gserviceaccount.com"
}
