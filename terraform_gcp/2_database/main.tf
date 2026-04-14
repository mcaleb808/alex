data "terraform_remote_state" "network" {
  backend = "gcs"
  config = {
    bucket = "cyber-analyzer-492905-tf-state"
    prefix = "1_network"
  }
}

resource "random_password" "db" {
  length  = 24
  special = false
}

resource "google_sql_database_instance" "alex" {
  name             = "alex-pg"
  database_version = "POSTGRES_16"
  region           = var.region

  deletion_protection = false # for demo; flip true for real prod

  settings {
    tier              = var.tier
    edition           = "ENTERPRISE"
    availability_type = "ZONAL"
    disk_size         = 10
    disk_type         = "PD_SSD"
    disk_autoresize   = true

    ip_configuration {
      ipv4_enabled    = false
      private_network = data.terraform_remote_state.network.outputs.network_id
      ssl_mode        = "ENCRYPTED_ONLY"
    }

    # pgvector is enabled via CREATE EXTENSION at migration time — no flag needed.

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
      start_time                     = "03:00"
    }

    insights_config {
      query_insights_enabled = true
    }
  }
}

resource "google_sql_database" "alex" {
  name     = "alex"
  instance = google_sql_database_instance.alex.name
}

resource "google_sql_user" "alex_app" {
  name     = "alex_app"
  instance = google_sql_database_instance.alex.name
  password = random_password.db.result
}

# Stash DB password in Secret Manager — consumed by Cloud Run services
resource "google_secret_manager_secret" "db_password" {
  secret_id = "alex-db-password"
  replication {
    auto {}
  }
}

resource "google_secret_manager_secret_version" "db_password" {
  secret      = google_secret_manager_secret.db_password.id
  secret_data = random_password.db.result
}
