# CI (GitHub Actions via WIF, keyless) and Cloud Build. The CI identity can only READ: it verifies the posture,
# it does not change it.

resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "github"
  display_name              = "GitHub Actions"
  depends_on                = [google_project_service.apis]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github-oidc"
  display_name                       = "GitHub OIDC"
  attribute_mapping = {
    "google.subject"       = "assertion.sub"
    "attribute.repository" = "assertion.repository"
  }
  attribute_condition = "assertion.repository == \"${var.github_repo}\""
  oidc { issuer_uri = "https://token.actions.githubusercontent.com" }
}

resource "google_service_account" "ci" {
  account_id   = "sa-github-ci"
  display_name = "GitHub Actions: posture verification (read-only)"
  depends_on   = [google_project_service.apis]
}

resource "google_project_iam_member" "ci_roles" {
  # serviceUsageConsumer: viewer lacks serviceusage.services.use, which every call that names this project as its quota
  # project (x-goog-user-project: Org Policy, Asset Inventory) needs
  for_each = toset(["roles/viewer", "roles/orgpolicy.policyViewer", "roles/cloudasset.viewer", "roles/bigquery.jobUser", "roles/run.invoker", "roles/serviceusage.serviceUsageConsumer"])
  project  = var.project_id
  role     = each.value
  member   = google_service_account.ci.member
}

# roles/cloudasset.viewer covers assets, not feeds; the verifier needs to list the feeds without owning them
resource "google_project_iam_custom_role" "feed_reader" {
  role_id     = "assetFeedReader"
  title       = "Asset feed reader"
  description = "list/get Cloud Asset Inventory feeds (posture verification)"
  permissions = ["cloudasset.feeds.get", "cloudasset.feeds.list"]
}

resource "google_project_iam_member" "ci_feed_reader" {
  project = var.project_id
  role    = google_project_iam_custom_role.feed_reader.id
  member  = google_service_account.ci.member
}

resource "google_bigquery_dataset_iam_member" "ci_bq" {
  dataset_id = google_bigquery_dataset.posture.dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = google_service_account.ci.member
}

resource "google_service_account_iam_member" "ci_wif" {
  service_account_id = google_service_account.ci.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.repository/${var.github_repo}"
}

# Cloud Build (deploy.sh builds the two images)
resource "google_service_account" "build" {
  account_id   = "sa-build"
  display_name = "Cloud Build"
  depends_on   = [google_project_service.apis]
}

resource "google_project_iam_member" "build_roles" {
  for_each = toset(["roles/artifactregistry.writer", "roles/logging.logWriter", "roles/storage.objectViewer"])
  project  = var.project_id
  role     = each.value
  member   = google_service_account.build.member
}
