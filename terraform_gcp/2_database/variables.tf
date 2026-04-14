variable "project_id" {
  type    = string
  default = "cyber-analyzer-492905"
}

variable "region" {
  type    = string
  default = "europe-west1"
}

variable "tier" {
  description = "Cloud SQL machine tier. db-f1-micro is cheapest but shared; db-custom-1-3840 ≈ $30/mo."
  type        = string
  default     = "db-custom-1-3840"
}
