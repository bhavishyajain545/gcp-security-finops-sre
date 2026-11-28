# PREVENT: policy as code. Project-level org policies plus one custom constraint written for this org.
# Deliberately NOT enforced: storage.publicAccessPrevention. A public bucket is the detective drill: the guardian
# must see it and close it, which it cannot demonstrate if the platform forbids it up front.

resource "google_org_policy_policy" "no_sa_keys" {
  name   = "projects/${var.project_id}/policies/iam.disableServiceAccountKeyCreation"
  parent = "projects/${var.project_id}"
  spec {
    rules { enforce = "TRUE" }
  }
  depends_on = [google_project_service.apis]
}

resource "google_org_policy_policy" "no_sa_key_upload" {
  name   = "projects/${var.project_id}/policies/iam.disableServiceAccountKeyUpload"
  parent = "projects/${var.project_id}"
  spec {
    rules { enforce = "TRUE" }
  }
  depends_on = [google_project_service.apis]
}

resource "google_org_policy_policy" "no_default_sa_grants" {
  name   = "projects/${var.project_id}/policies/iam.automaticIamGrantsForDefaultServiceAccounts"
  parent = "projects/${var.project_id}"
  spec {
    rules { enforce = "TRUE" }
  }
  depends_on = [google_project_service.apis]
}

resource "google_org_policy_policy" "uniform_bucket_access" {
  name   = "projects/${var.project_id}/policies/storage.uniformBucketLevelAccess"
  parent = "projects/${var.project_id}"
  spec {
    rules { enforce = "TRUE" }
  }
  depends_on = [google_project_service.apis]
}

resource "google_org_policy_policy" "os_login" {
  name   = "projects/${var.project_id}/policies/compute.requireOsLogin"
  parent = "projects/${var.project_id}"
  spec {
    rules { enforce = "TRUE" }
  }
  depends_on = [google_project_service.apis]
}

# Custom constraint: every Compute instance must carry a cost-center label (FinOps attribution is a release gate too).
resource "google_org_policy_custom_constraint" "cost_center_label" {
  name           = "custom.requireCostCenterLabel"
  parent         = "organizations/${var.org_id}"
  display_name   = "Compute instances must carry a cost-center label"
  description    = "CREATE of compute.googleapis.com/Instance is allowed only when resource.labels has a cost-center key."
  action_type    = "ALLOW"
  condition      = "has(resource.labels) && 'cost-center' in resource.labels"
  method_types   = ["CREATE"]
  resource_types = ["compute.googleapis.com/Instance"]
  depends_on     = [google_project_service.apis]
}

resource "google_org_policy_policy" "cost_center_label" {
  name   = "projects/${var.project_id}/policies/${google_org_policy_custom_constraint.cost_center_label.name}"
  parent = "projects/${var.project_id}"
  spec {
    rules { enforce = "TRUE" }
  }
}
