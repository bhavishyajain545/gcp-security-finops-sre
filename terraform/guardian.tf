# RESPOND: the guardian is a Cloud Run service fed by Pub/Sub push. It evaluates each asset change against a small
# rule set, remediates what is safe to remediate on its own (public bucket, open firewall), alerts on the rest,
# and writes every decision to BigQuery with the detect-to-fix latency.

resource "google_service_account" "guardian" {
  account_id   = "sa-guardian"
  display_name = "guardian: evaluates asset changes, remediates, records findings"
  depends_on   = [google_project_service.apis]
}

resource "google_project_iam_member" "guardian_roles" {
  for_each = toset([
    "roles/storage.admin",            # remove allUsers bindings, enforce public access prevention on a bucket
    "roles/compute.securityAdmin",    # disable an open firewall rule
    "roles/compute.instanceAdmin.v1", # stop sandbox VMs on a budget overrun
    "roles/compute.viewer",
    "roles/resourcemanager.projectIamAdmin", # revoke a rogue owner/editor grant on the project
    "roles/bigquery.jobUser",
    "roles/monitoring.metricWriter",
    "roles/logging.logWriter",
  ])
  project = var.project_id
  role    = each.value
  member  = google_service_account.guardian.member
}

resource "google_bigquery_dataset_iam_member" "guardian_bq" {
  dataset_id = google_bigquery_dataset.posture.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = google_service_account.guardian.member
}

resource "google_cloud_run_v2_service" "guardian" {
  name                = "guardian"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL" # Pub/Sub push arrives over the internet; IAM (OIDC token) is the gate, not the network
  deletion_protection = false
  template {
    service_account = google_service_account.guardian.email
    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }
    containers {
      image = local.guardian_image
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
        name  = "ALLOWED_PRIMITIVE_MEMBERS"
        value = "user:${var.alert_email}"
      }
    }
  }
  depends_on = [google_project_iam_member.guardian_roles, google_artifact_registry_repository.apps]
}

# Pub/Sub -> Cloud Run, authenticated: the push identity may invoke the guardian and nothing else may
resource "google_service_account" "pubsub_push" {
  account_id   = "sa-pubsub-push"
  display_name = "Pub/Sub push -> guardian"
  depends_on   = [google_project_service.apis]
}

resource "google_cloud_run_v2_service_iam_member" "push_invoker" {
  name     = google_cloud_run_v2_service.guardian.name
  location = var.region
  role     = "roles/run.invoker"
  member   = google_service_account.pubsub_push.member
}

resource "google_pubsub_subscription" "asset_changes_push" {
  name                 = "asset-changes-guardian"
  topic                = google_pubsub_topic.asset_changes.id
  ack_deadline_seconds = 60
  push_config {
    push_endpoint = "${google_cloud_run_v2_service.guardian.uri}/asset"
    oidc_token { service_account_email = google_service_account.pubsub_push.email }
  }
  retry_policy {
    minimum_backoff = "5s"
    maximum_backoff = "60s"
  }
  expiration_policy { ttl = "" }
  depends_on = [google_cloud_run_v2_service_iam_member.push_invoker]
}

resource "google_pubsub_subscription" "budget_alerts_push" {
  name                 = "budget-alerts-guardian"
  topic                = google_pubsub_topic.budget_alerts.id
  ack_deadline_seconds = 60
  push_config {
    push_endpoint = "${google_cloud_run_v2_service.guardian.uri}/budget"
    oidc_token { service_account_email = google_service_account.pubsub_push.email }
  }
  expiration_policy { ttl = "" }
  depends_on = [google_cloud_run_v2_service_iam_member.push_invoker]
}

# A real budget on this project publishes to the same topic (thresholds + forecast); drills/budget.sh publishes
# a message in the same format so the response can be watched without waiting for a billing cycle.
resource "google_billing_budget" "project" {
  billing_account = var.billing_account
  display_name    = "${var.project_id} monthly"
  budget_filter {
    projects               = ["projects/${data.google_project.this.number}"]
    credit_types_treatment = "EXCLUDE_ALL_CREDITS"
  }
  amount {
    specified_amount {
      currency_code = "INR"
      units         = tostring(var.budget_amount_inr)
    }
  }
  threshold_rules { threshold_percent = 0.5 }
  threshold_rules { threshold_percent = 0.9 }
  threshold_rules { threshold_percent = 1.0 }
  threshold_rules {
    threshold_percent = 1.0
    spend_basis       = "FORECASTED_SPEND"
  }
  all_updates_rule {
    pubsub_topic                   = google_pubsub_topic.budget_alerts.id
    disable_default_iam_recipients = false
  }
  depends_on = [google_project_service.apis]
}
