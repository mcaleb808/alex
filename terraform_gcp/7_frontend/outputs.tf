output "bucket_name" {
  value = google_storage_bucket.frontend.name
}

output "public_url" {
  description = "Direct GCS-served URL for the frontend index.html"
  value       = "https://storage.googleapis.com/${google_storage_bucket.frontend.name}/index.html"
}
