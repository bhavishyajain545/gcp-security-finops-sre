# DETECT: Cloud Asset Inventory feeds push every relevant change to Pub/Sub within seconds.
# One feed per content type: IAM policies (who can reach what) and resource bodies (firewall rules, bucket config).

resource "google_project_service_identity" "cloudasset" {
  provider   = google-beta
  service    = "cloudasset.googleapis.com"
  depends_on = [google_project_service.apis]
}

resource "google_pubsub_topic_iam_member" "cloudasset_publisher" {
  topic  = google_pubsub_topic.asset_changes.id
  role   = "roles/pubsub.publisher"
  member = "serviceAccount:${google_project_service_identity.cloudasset.email}"
}

resource "google_cloud_asset_project_feed" "iam_policy" {
  project         = var.project_id
  billing_project = var.project_id
  feed_id         = "iam-policy-changes"
  content_type    = "IAM_POLICY"
  asset_types = [
    "storage.googleapis.com/Bucket",
    "cloudresourcemanager.googleapis.com/Project",
    "iam.googleapis.com/ServiceAccount",
  ]
  feed_output_config {
    pubsub_destination { topic = google_pubsub_topic.asset_changes.id }
  }
  depends_on = [google_pubsub_topic_iam_member.cloudasset_publisher]
}

resource "google_cloud_asset_project_feed" "resources" {
  project         = var.project_id
  billing_project = var.project_id
  feed_id         = "resource-changes"
  content_type    = "RESOURCE"
  asset_types = [
    "compute.googleapis.com/Firewall",
    "storage.googleapis.com/Bucket",
    "compute.googleapis.com/Instance",
  ]
  feed_output_config {
    pubsub_destination { topic = google_pubsub_topic.asset_changes.id }
  }
  depends_on = [google_pubsub_topic_iam_member.cloudasset_publisher]
}
