# OBSERVE: custom metrics written by the guardian and the scanner, alerts, one dashboard.

resource "google_monitoring_metric_descriptor" "violations" {
  type         = "custom.googleapis.com/guardrails/violations"
  metric_kind  = "GAUGE"
  value_type   = "INT64"
  display_name = "guardrail violations"
  description  = "1 per finding, labelled by rule, severity and the action taken"
  labels {
    key = "rule"
  }
  labels {
    key = "severity"
  }
  labels {
    key = "action"
  }
  depends_on = [google_project_service.apis]
}

resource "google_monitoring_metric_descriptor" "remediation_seconds" {
  type         = "custom.googleapis.com/guardrails/remediation_seconds"
  metric_kind  = "GAUGE"
  value_type   = "DOUBLE"
  unit         = "s"
  display_name = "detect-to-fix seconds"
  description  = "seconds from the change (asset feed window start) to the remediation call returning"
  labels {
    key = "rule"
  }
  depends_on = [google_project_service.apis]
}

resource "google_monitoring_metric_descriptor" "waste" {
  type         = "custom.googleapis.com/finops/waste_usd_month"
  metric_kind  = "GAUGE"
  value_type   = "DOUBLE"
  display_name = "estimated waste, USD per month"
  labels {
    key = "category"
  }
  depends_on = [google_project_service.apis]
}

resource "google_monitoring_metric_descriptor" "flagged" {
  type         = "custom.googleapis.com/finops/resources_flagged"
  metric_kind  = "GAUGE"
  value_type   = "INT64"
  display_name = "resources flagged by the waste scan"
  labels {
    key = "category"
  }
  depends_on = [google_project_service.apis]
}

resource "google_monitoring_notification_channel" "email" {
  display_name = "posture alerts"
  type         = "email"
  labels       = { email_address = var.alert_email }
  depends_on   = [google_project_service.apis]
}

resource "google_monitoring_alert_policy" "critical_finding" {
  display_name = "guardrail: CRITICAL finding"
  combiner     = "OR"
  conditions {
    display_name = "any CRITICAL violation in 5 min"
    condition_threshold {
      filter          = "resource.type = \"global\" AND metric.type = \"custom.googleapis.com/guardrails/violations\" AND metric.labels.severity = \"CRITICAL\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      duration        = "0s"
      aggregations {
        alignment_period   = "300s"
        per_series_aligner = "ALIGN_MAX"
      }
      trigger { count = 1 }
    }
  }
  notification_channels = [google_monitoring_notification_channel.email.id]
  alert_strategy {
    auto_close = "1800s"
  }
  documentation {
    content = "A CRITICAL guardrail finding was recorded. Auto-remediated findings carry action=remediated; alert-only findings need a human. Query posture.findings for the asset, rule and details."
  }
  depends_on = [google_monitoring_metric_descriptor.violations]
}

resource "google_monitoring_alert_policy" "waste" {
  display_name = "finops: estimated waste above budget"
  combiner     = "OR"
  conditions {
    display_name = "waste_usd_month total"
    condition_threshold {
      filter          = "resource.type = \"global\" AND metric.type = \"custom.googleapis.com/finops/waste_usd_month\" AND metric.labels.category = \"total\""
      comparison      = "COMPARISON_GT"
      threshold_value = var.waste_alert_usd_month
      duration        = "0s"
      aggregations {
        alignment_period   = "3600s"
        per_series_aligner = "ALIGN_MAX"
      }
      trigger { count = 1 }
    }
  }
  notification_channels = [google_monitoring_notification_channel.email.id]
  alert_strategy {
    auto_close = "86400s"
  }
  depends_on = [google_monitoring_metric_descriptor.waste]
}

resource "google_monitoring_dashboard" "posture" {
  dashboard_json = jsonencode({
    displayName = "security + finops posture"
    mosaicLayout = {
      columns = 12
      tiles = [
        {
          xPos = 0, yPos = 0, width = 6, height = 4
          widget = {
            title = "guardrail violations by rule / action"
            xyChart = {
              dataSets = [{
                plotType = "STACKED_BAR"
                timeSeriesQuery = { timeSeriesFilter = {
                  filter      = "resource.type = \"global\" AND metric.type = \"custom.googleapis.com/guardrails/violations\""
                  aggregation = { alignmentPeriod = "300s", perSeriesAligner = "ALIGN_SUM", crossSeriesReducer = "REDUCE_SUM", groupByFields = ["metric.label.rule", "metric.label.action"] }
                } }
              }]
            }
          }
        },
        {
          xPos = 6, yPos = 0, width = 6, height = 4
          widget = {
            title = "detect-to-fix seconds"
            xyChart = {
              dataSets = [{
                plotType = "LINE"
                timeSeriesQuery = { timeSeriesFilter = {
                  filter      = "resource.type = \"global\" AND metric.type = \"custom.googleapis.com/guardrails/remediation_seconds\""
                  aggregation = { alignmentPeriod = "60s", perSeriesAligner = "ALIGN_MAX", crossSeriesReducer = "REDUCE_MAX", groupByFields = ["metric.label.rule"] }
                } }
              }]
            }
          }
        },
        {
          xPos = 0, yPos = 4, width = 6, height = 4
          widget = {
            title = "estimated waste, USD / month by category"
            xyChart = {
              dataSets = [{
                plotType = "STACKED_AREA"
                timeSeriesQuery = { timeSeriesFilter = {
                  filter      = "resource.type = \"global\" AND metric.type = \"custom.googleapis.com/finops/waste_usd_month\" AND metric.labels.category != \"total\""
                  aggregation = { alignmentPeriod = "3600s", perSeriesAligner = "ALIGN_MAX", crossSeriesReducer = "REDUCE_SUM", groupByFields = ["metric.label.category"] }
                } }
              }]
            }
          }
        },
        {
          xPos = 6, yPos = 4, width = 6, height = 4
          widget = {
            title = "resources flagged"
            xyChart = {
              dataSets = [{
                plotType = "STACKED_BAR"
                timeSeriesQuery = { timeSeriesFilter = {
                  filter      = "resource.type = \"global\" AND metric.type = \"custom.googleapis.com/finops/resources_flagged\""
                  aggregation = { alignmentPeriod = "3600s", perSeriesAligner = "ALIGN_MAX", crossSeriesReducer = "REDUCE_SUM", groupByFields = ["metric.label.category"] }
                } }
              }]
            }
          }
        },
      ]
    }
  })
  depends_on = [google_monitoring_metric_descriptor.violations, google_monitoring_metric_descriptor.waste]
}
