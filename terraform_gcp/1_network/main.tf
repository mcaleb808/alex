resource "google_compute_network" "alex" {
  name                    = "alex-vpc"
  auto_create_subnetworks = false
  routing_mode            = "REGIONAL"
}

resource "google_compute_subnetwork" "alex" {
  name                     = "alex-subnet"
  ip_cidr_range            = "10.20.0.0/20"
  region                   = var.region
  network                  = google_compute_network.alex.id
  private_ip_google_access = true
}

# Serverless connector subnet — needed only if we ever fall back from Direct VPC egress
# Direct VPC egress (preferred) uses the main subnet directly, no connector required.

# Private Service Access range — Cloud SQL will allocate private IPs out of this
resource "google_compute_global_address" "psa_range" {
  name          = "alex-psa-range"
  purpose       = "VPC_PEERING"
  address_type  = "INTERNAL"
  prefix_length = 16
  network       = google_compute_network.alex.id
}

resource "google_service_networking_connection" "psa" {
  network                 = google_compute_network.alex.id
  service                 = "servicenetworking.googleapis.com"
  reserved_peering_ranges = [google_compute_global_address.psa_range.name]

  # Required so destroy properly releases the peering range
  deletion_policy = "ABANDON"
}

# Cloud NAT so Cloud Run (Direct VPC egress) can reach the public internet (OpenAI, Clerk, Polygon)
resource "google_compute_router" "alex" {
  name    = "alex-router"
  region  = var.region
  network = google_compute_network.alex.id
}

resource "google_compute_router_nat" "alex" {
  name                               = "alex-nat"
  router                             = google_compute_router.alex.name
  region                             = var.region
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "ALL_SUBNETWORKS_ALL_IP_RANGES"

  log_config {
    enable = false
    filter = "ERRORS_ONLY"
  }
}

# Firewall — allow internal + allow Cloud Run health checks
resource "google_compute_firewall" "allow_internal" {
  name    = "alex-allow-internal"
  network = google_compute_network.alex.name

  allow {
    protocol = "tcp"
  }
  allow {
    protocol = "udp"
  }
  allow {
    protocol = "icmp"
  }

  source_ranges = ["10.20.0.0/20"]
}
