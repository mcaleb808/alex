variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "project_number" {
  description = "GCP project number (numeric). Get via: gcloud projects describe <project_id> --format='value(projectNumber)'"
  type        = string
}

variable "region" {
  description = "Default GCP region for all resources"
  type        = string
  default     = "europe-west1"
}

variable "github_owner" {
  description = "GitHub org/user that owns the repo — the only principal that can assume the CI service accounts via WIF"
  type        = string
}

variable "github_repo" {
  description = "GitHub repository name (without owner)"
  type        = string
}

variable "billing_account_id" {
  description = "GCP billing account ID (for the budget alert). Find via: gcloud billing accounts list"
  type        = string
  default     = ""
}
