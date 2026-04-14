resource "google_artifact_registry_repository" "alex_images" {
  location      = var.region
  repository_id = "alex-images"
  description   = "Docker images for all Alex Cloud Run services"
  format        = "DOCKER"

  cleanup_policies {
    id     = "keep-latest-10"
    action = "KEEP"

    most_recent_versions {
      keep_count = 10
    }
  }

  cleanup_policies {
    id     = "delete-old-untagged"
    action = "DELETE"

    condition {
      tag_state  = "UNTAGGED"
      older_than = "604800s" # 7 days
    }
  }
}
