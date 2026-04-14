locals {
  state_bucket_name = "${var.project_id}-tf-state"
  wif_pool_id       = "github-actions"
  wif_provider_id   = "github"
}

# Terraform state bucket — shared by modules 1-7 via terraform_remote_state
resource "google_storage_bucket" "tf_state" {
  name          = local.state_bucket_name
  location      = var.region
  force_destroy = false

  versioning {
    enabled = true
  }

  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  lifecycle_rule {
    condition {
      num_newer_versions = 10
    }
    action {
      type = "Delete"
    }
  }
}

# Workload Identity Pool — trust anchor for GitHub OIDC tokens
resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = local.wif_pool_id
  display_name              = "GitHub Actions"
  description               = "WIF pool for keyless auth from GitHub Actions"
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = local.wif_provider_id
  display_name                       = "GitHub"

  attribute_mapping = {
    "google.subject"             = "assertion.sub"
    "attribute.repository"       = "assertion.repository"
    "attribute.repository_owner" = "assertion.repository_owner"
    "attribute.ref"              = "assertion.ref"
    "attribute.actor"            = "assertion.actor"
  }

  # Narrow OIDC claims — only tokens from the expected repo can authenticate
  attribute_condition = "assertion.repository_owner == \"${var.github_owner}\" && assertion.repository == \"${var.github_owner}/${var.github_repo}\""

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

# Service account for terraform-apply workflow (broad roles)
resource "google_service_account" "tf_applier" {
  account_id   = "tf-applier"
  display_name = "Terraform Apply (GitHub Actions)"
  description  = "Used by the terraform-apply workflow to manage all infra"
}

# Broad roles — terraform needs to create networks, cloud sql, cloud run, pubsub, secrets, storage, iam
resource "google_project_iam_member" "tf_applier_roles" {
  for_each = toset([
    "roles/compute.admin",
    "roles/cloudsql.admin",
    "roles/run.admin",
    "roles/pubsub.admin",
    "roles/secretmanager.admin",
    "roles/artifactregistry.admin",
    "roles/storage.admin",
    "roles/iam.serviceAccountAdmin",
    "roles/iam.serviceAccountUser",
    "roles/iam.workloadIdentityPoolAdmin",
    "roles/servicenetworking.networksAdmin",
    "roles/resourcemanager.projectIamAdmin",
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.tf_applier.email}"
}

# Service account for deploy-backend workflow (narrow)
resource "google_service_account" "backend_deployer" {
  account_id   = "backend-deployer"
  display_name = "Backend Deployer (GitHub Actions)"
  description  = "Builds & pushes images, deploys Cloud Run revisions"
}

resource "google_project_iam_member" "backend_deployer_roles" {
  for_each = toset([
    "roles/run.developer",
    "roles/artifactregistry.writer",
    "roles/iam.serviceAccountUser", # to set the runtime SA on Cloud Run revisions
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.backend_deployer.email}"
}

# Service account for deploy-frontend workflow.
# Frontend now ships as an SSR Cloud Run service built on Cloud Build, so
# this SA needs Cloud Build + Cloud Run + serviceAccountUser too — not just
# the legacy GCS+LB roles for the abandoned static path.
resource "google_service_account" "frontend_deployer" {
  account_id   = "frontend-deployer"
  display_name = "Frontend Deployer (GitHub Actions)"
  description  = "Builds + deploys the alex-frontend Cloud Run service"
}

resource "google_project_iam_member" "frontend_deployer_roles" {
  for_each = toset([
    "roles/storage.admin",                # gcloud builds submit uploads source to gs://<proj>_cloudbuild via resumable upload; needs full storage access on that bucket
    "roles/compute.loadBalancerAdmin",    # CDN cache invalidation
    "roles/run.developer",                # gcloud run deploy alex-frontend
    "roles/cloudbuild.builds.editor",     # gcloud builds submit
    "roles/iam.serviceAccountUser",       # set runtime SA on Cloud Run revisions
    "roles/artifactregistry.writer",      # Cloud Build pushes the built image
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.frontend_deployer.email}"
}

# Allow GH Actions from the target repo to impersonate each CI SA via WIF
locals {
  wif_principal = "principalSet://iam.googleapis.com/projects/${var.project_number}/locations/global/workloadIdentityPools/${google_iam_workload_identity_pool.github.workload_identity_pool_id}/attribute.repository/${var.github_owner}/${var.github_repo}"
}

resource "google_service_account_iam_member" "tf_applier_wif" {
  service_account_id = google_service_account.tf_applier.name
  role               = "roles/iam.workloadIdentityUser"
  member             = local.wif_principal
}

resource "google_service_account_iam_member" "backend_deployer_wif" {
  service_account_id = google_service_account.backend_deployer.name
  role               = "roles/iam.workloadIdentityUser"
  member             = local.wif_principal
}

resource "google_service_account_iam_member" "frontend_deployer_wif" {
  service_account_id = google_service_account.frontend_deployer.name
  role               = "roles/iam.workloadIdentityUser"
  member             = local.wif_principal
}

# Cost guardrail — alert at 33% / 66% / 93% of the $300 free-trial credit
resource "google_billing_budget" "trial_alert" {
  count           = var.billing_account_id != "" ? 1 : 0
  billing_account = var.billing_account_id
  display_name    = "Alex GCP trial budget"

  budget_filter {
    projects = ["projects/${var.project_number}"]
  }

  amount {
    specified_amount {
      currency_code = "USD"
      units         = "300"
    }
  }

  threshold_rules {
    threshold_percent = 0.33
  }
  threshold_rules {
    threshold_percent = 0.66
  }
  threshold_rules {
    threshold_percent = 0.93
  }
}
