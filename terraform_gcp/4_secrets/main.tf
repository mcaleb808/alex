locals {
  # Shells of each secret — values are populated out-of-band via `gcloud secrets versions add`
  # because they come from user's .env (OpenAI, Clerk, Polygon). No secrets live in tfvars.
  secret_ids = [
    "alex-openai-api-key",
    "alex-clerk-secret-key",
    "alex-clerk-publishable-key",
    "alex-clerk-jwks-url",
    "alex-polygon-api-key",
  ]
}

resource "google_secret_manager_secret" "secrets" {
  for_each  = toset(local.secret_ids)
  secret_id = each.value

  replication {
    auto {}
  }
}
