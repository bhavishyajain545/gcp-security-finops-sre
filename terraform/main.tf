terraform {
  required_version = ">= 1.6"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.30, < 8"
    }
    google-beta = {
      source  = "hashicorp/google-beta"
      version = ">= 6.30, < 8"
    }
  }
}

provider "google" {
  project               = var.project_id
  region                = var.region
  user_project_override = true
  billing_project       = var.project_id
}

provider "google-beta" {
  project               = var.project_id
  region                = var.region
  user_project_override = true
  billing_project       = var.project_id
}

variable "project_id" { type = string }
variable "org_id" { type = string }
variable "billing_account" { type = string }
variable "region" {
  type    = string
  default = "us-central1"
}
variable "github_repo" { type = string }
variable "alert_email" { type = string }
variable "image_tag" {
  type    = string
  default = "v1"
}
variable "budget_amount_inr" {
  type    = number
  default = 500
}
variable "waste_alert_usd_month" {
  type    = number
  default = 20
}

resource "google_project_service" "apis" {
  for_each = toset([
    "cloudresourcemanager.googleapis.com", "orgpolicy.googleapis.com", "iam.googleapis.com", "iamcredentials.googleapis.com", "sts.googleapis.com",
    "cloudasset.googleapis.com", "pubsub.googleapis.com", "run.googleapis.com", "cloudbuild.googleapis.com", "artifactregistry.googleapis.com",
    "bigquery.googleapis.com", "monitoring.googleapis.com", "logging.googleapis.com", "compute.googleapis.com", "cloudscheduler.googleapis.com",
    "cloudbilling.googleapis.com", "billingbudgets.googleapis.com", "storage.googleapis.com",
  ])
  service            = each.value
  disable_on_destroy = false
}

data "google_project" "this" {}

locals {
  guardian_image = "${var.region}-docker.pkg.dev/${var.project_id}/apps/guardian:${var.image_tag}"
  finops_image   = "${var.region}-docker.pkg.dev/${var.project_id}/apps/finops-scan:${var.image_tag}"
}

# ---------------------------------------------------------------- Artifact Registry (guardian + finops images)
resource "google_artifact_registry_repository" "apps" {
  location      = var.region
  repository_id = "apps"
  format        = "DOCKER"
  depends_on    = [google_project_service.apis]
}

# ---------------------------------------------------------------- Pub/Sub: asset changes (detective loop) + budget alerts
resource "google_pubsub_topic" "asset_changes" {
  name       = "asset-changes"
  depends_on = [google_project_service.apis]
}

resource "google_pubsub_topic" "budget_alerts" {
  name       = "budget-alerts"
  depends_on = [google_project_service.apis]
}

# ---------------------------------------------------------------- BigQuery: the audit trail (findings) and the waste ledger
resource "google_bigquery_dataset" "posture" {
  dataset_id                 = "posture"
  location                   = "US"
  description                = "guardrail findings (what was detected, what was done, how fast) and FinOps waste scans"
  delete_contents_on_destroy = true
  depends_on                 = [google_project_service.apis]
}

resource "google_bigquery_table" "findings" {
  dataset_id          = google_bigquery_dataset.posture.dataset_id
  table_id            = "findings"
  deletion_protection = false
  time_partitioning {
    type  = "DAY"
    field = "ts"
  }
  schema = jsonencode([
    { name = "ts", type = "TIMESTAMP", mode = "REQUIRED" },
    { name = "rule", type = "STRING", mode = "REQUIRED" },
    { name = "severity", type = "STRING", mode = "REQUIRED" },
    { name = "asset", type = "STRING", mode = "REQUIRED" },
    { name = "asset_type", type = "STRING" },
    { name = "action", type = "STRING", mode = "REQUIRED" },
    { name = "latency_s", type = "FLOAT" },
    { name = "details", type = "STRING" },
  ])
}

resource "google_bigquery_table" "waste" {
  dataset_id          = google_bigquery_dataset.posture.dataset_id
  table_id            = "waste"
  deletion_protection = false
  time_partitioning {
    type  = "DAY"
    field = "ts"
  }
  schema = jsonencode([
    { name = "ts", type = "TIMESTAMP", mode = "REQUIRED" },
    { name = "scan_id", type = "STRING", mode = "REQUIRED" },
    { name = "category", type = "STRING", mode = "REQUIRED" },
    { name = "resource", type = "STRING", mode = "REQUIRED" },
    { name = "location", type = "STRING" },
    { name = "est_usd_month", type = "FLOAT" },
    { name = "action", type = "STRING" },
    { name = "labels", type = "STRING" },
  ])
}
