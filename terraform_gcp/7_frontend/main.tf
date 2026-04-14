###############################################################################
# GCS frontend bucket — stores the NextJS `output: 'export'` static files.
#
# For the 24h demo we serve directly from GCS (bucket is public-read) and let
# the frontend call the API Cloud Run URL from the browser. The full HTTPS LB
# + Cloud CDN + managed SSL stack is deferred — the user explicitly chose to
# drop optional polish for the sprint. The bucket is LB-ready: a later follow-up
# can attach an external HTTPS LB without any data migration.
###############################################################################

resource "random_id" "suffix" {
  byte_length = 2
}

resource "google_storage_bucket" "frontend" {
  name          = "alex-frontend-${var.project_id}-${random_id.suffix.hex}"
  location      = var.region
  force_destroy = true

  uniform_bucket_level_access = true
  public_access_prevention    = "inherited"

  website {
    main_page_suffix = "index.html"
    not_found_page   = "404.html"
  }

  cors {
    origin          = ["*"]
    method          = ["GET", "HEAD"]
    response_header = ["*"]
    max_age_seconds = 3600
  }
}

# Public read — static site
resource "google_storage_bucket_iam_member" "public_read" {
  bucket = google_storage_bucket.frontend.name
  role   = "roles/storage.objectViewer"
  member = "allUsers"
}
