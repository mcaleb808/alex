terraform {
  required_version = ">= 1.6"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.20"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  backend "gcs" {
    bucket = "cyber-analyzer-492905-tf-state"
    prefix = "2_database"
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
