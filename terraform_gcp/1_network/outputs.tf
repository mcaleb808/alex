output "network_id" {
  value = google_compute_network.alex.id
}

output "network_name" {
  value = google_compute_network.alex.name
}

output "subnet_id" {
  value = google_compute_subnetwork.alex.id
}

output "subnet_name" {
  value = google_compute_subnetwork.alex.name
}

output "psa_range_name" {
  value = google_compute_global_address.psa_range.name
}
