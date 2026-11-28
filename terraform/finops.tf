# OPTIMISE: a scheduled Cloud Run job inventories the project, prices the waste, writes a ledger and, as the janitor,
# deletes sandbox resources whose ttl label has passed.

resource "google_service_account" "finops" {
  account_id   = "sa-finops"
  display_name = "finops-scan: inventory, waste pricing, TTL janitor"
  depends_on   = [google_project_service.apis]
}

resource "google_project_iam_member" "finops_roles" {
  for_each = toset([
    "roles/viewer",                   # inventory everything
    "roles/compute.instanceAdmin.v1", # janitor: delete expired sandbox VMs
    "roles/compute.storageAdmin",     # janitor: delete expired unattached disks / snapshots
    "roles/compute.networkAdmin",     # janitor: release expired reserved addresses
    "roles/bigquery.jobUser",
    "roles/monitoring.metricWriter",
    "roles/logging.logWriter",
  ])
  project = var.project_id
  role    = each.value
  member  = google_service_account.finops.member
}

resource "google_bigquery_dataset_iam_member" "finops_bq" {
  dataset_id = google_bigquery_dataset.posture.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = google_service_account.finops.member
}

resource "google_cloud_run_v2_job" "finops_scan" {
  name                = "finops-scan"
  location            = var.region
  deletion_protection = false
  template {
    template {
      service_account = google_service_account.finops.email
      timeout         = "600s"
      max_retries     = 0
      containers {
        image = local.finops_image
        resources {
          limits = { cpu = "1", memory = "512Mi" }
        }
        env {
          name  = "PROJECT_ID"
          value = var.project_id
        }
        env {
          name  = "DATASET"
          value = google_bigquery_dataset.posture.dataset_id
        }
        env {
          name  = "JANITOR"
          value = "0" # the scheduled scan only reports; drills/waste.sh executes with JANITOR=1
        }
      }
    }
  }
  depends_on = [google_project_iam_member.finops_roles, google_artifact_registry_repository.apps]
}

resource "google_service_account" "scheduler" {
  account_id   = "sa-scheduler"
  display_name = "Cloud Scheduler -> finops-scan"
  depends_on   = [google_project_service.apis]
}

resource "google_cloud_run_v2_job_iam_member" "scheduler_runs_scan" {
  name     = google_cloud_run_v2_job.finops_scan.name
  location = var.region
  role     = "roles/run.invoker"
  member   = google_service_account.scheduler.member
}

resource "google_cloud_scheduler_job" "finops_daily" {
  name        = "finops-scan-daily"
  description = "daily waste scan (report only)"
  schedule    = "0 3 * * *"
  time_zone   = "Etc/UTC"
  region      = var.region
  http_target {
    http_method = "POST"
    uri         = "https://${var.region}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${var.project_id}/jobs/${google_cloud_run_v2_job.finops_scan.name}:run"
    oauth_token { service_account_email = google_service_account.scheduler.email }
  }
  depends_on = [google_cloud_run_v2_job_iam_member.scheduler_runs_scan]
}
