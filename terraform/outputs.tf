output "project_number" { value = data.google_project.this.number }
output "guardian_url" { value = google_cloud_run_v2_service.guardian.uri }
output "guardian_service_account" { value = google_service_account.guardian.email }
output "finops_service_account" { value = google_service_account.finops.email }
output "ci_service_account" { value = google_service_account.ci.email }
output "guardian_image" { value = local.guardian_image }
output "finops_image" { value = local.finops_image }
output "asset_topic" { value = google_pubsub_topic.asset_changes.id }
output "budget_topic" { value = google_pubsub_topic.budget_alerts.id }
output "findings_table" { value = "${var.project_id}.${google_bigquery_dataset.posture.dataset_id}.findings" }
output "waste_table" { value = "${var.project_id}.${google_bigquery_dataset.posture.dataset_id}.waste" }
output "custom_constraint" { value = google_org_policy_custom_constraint.cost_center_label.name }
output "workload_identity_provider" { value = google_iam_workload_identity_pool_provider.github.name }
output "dashboard_url" { value = "https://console.cloud.google.com/monitoring/dashboards/builder/${element(split("/", google_monitoring_dashboard.posture.id), length(split("/", google_monitoring_dashboard.posture.id)) - 1)}?project=${var.project_id}" }
output "orgpolicy_url" { value = "https://console.cloud.google.com/iam-admin/orgpolicies/list?project=${var.project_id}" }
output "findings_console_url" { value = "https://console.cloud.google.com/bigquery?project=${var.project_id}&ws=!1m5!1m4!4m3!1s${var.project_id}!2sposture!3sfindings" }
output "guardian_logs_url" { value = "https://console.cloud.google.com/run/detail/${var.region}/guardian/logs?project=${var.project_id}" }
