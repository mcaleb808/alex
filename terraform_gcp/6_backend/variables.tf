variable "project_id" {
  type    = string
  default = "cyber-analyzer-492905"
}

variable "region" {
  type    = string
  default = "europe-west1"
}

variable "image_tag" {
  description = "Image tag to deploy for every service. GH Actions sets this to the git SHA."
  type        = string
  default     = "bootstrap"
}

variable "placeholder_image" {
  description = "Used when a service has never been deployed yet. Cloud Run requires some image at create time."
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "frontend_origin" {
  description = "Allowed CORS origin for the API service. Updated after 7_frontend applies."
  type        = string
  default     = "*"
}
