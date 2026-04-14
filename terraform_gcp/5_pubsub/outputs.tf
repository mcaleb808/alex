output "topic_name" {
  value = google_pubsub_topic.analysis_jobs.name
}

output "topic_id" {
  value = google_pubsub_topic.analysis_jobs.id
}

output "dlq_topic_name" {
  value = google_pubsub_topic.analysis_jobs_dlq.name
}

output "dlq_topic_id" {
  value = google_pubsub_topic.analysis_jobs_dlq.id
}

output "pubsub_pusher_sa_email" {
  value = google_service_account.pubsub_pusher.email
}
