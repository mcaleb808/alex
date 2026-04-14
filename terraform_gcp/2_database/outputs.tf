output "instance_name" {
  value = google_sql_database_instance.alex.name
}

output "instance_connection_name" {
  description = "Use with Cloud SQL Python Connector: <project>:<region>:<instance>"
  value       = google_sql_database_instance.alex.connection_name
}

output "private_ip_address" {
  value     = google_sql_database_instance.alex.private_ip_address
  sensitive = true
}

output "database_name" {
  value = google_sql_database.alex.name
}

output "db_user" {
  value = google_sql_user.alex_app.name
}

output "db_password_secret_id" {
  value = google_secret_manager_secret.db_password.secret_id
}
