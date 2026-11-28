# shared by the drills: project, region, timing, and the last finding for a rule
cd "$(dirname "${BASH_SOURCE[0]}")/.."
PROJECT_ID="$(grep -E '^project_id' terraform/terraform.tfvars | cut -d'"' -f2)"
REGION="${REGION:-us-central1}"
ZONE="${ZONE:-us-central1-a}"
g() { gcloud "$@" --project "$PROJECT_ID" --quiet; }
now_ms() { date +%s%3N; }
elapsed() { echo "scale=1; ($(now_ms) - $1) / 1000" | bc; }

finding() {  # RULE [N]
  bq query --project_id="$PROJECT_ID" --use_legacy_sql=false --format=pretty \
    "SELECT FORMAT_TIMESTAMP('%H:%M:%S', ts) AS time, rule, severity, action, ROUND(latency_s, 1) AS detect_to_fix_s, SUBSTR(details, 1, 110) AS details
     FROM \`${PROJECT_ID}.posture.findings\` WHERE rule = '$1' ORDER BY ts DESC LIMIT ${2:-1}" 2>/dev/null | grep -v '^$'
}

wait_until() {  # SECONDS CMD...  -> prints nothing, returns 0 when CMD succeeds
  local deadline=$(( $(date +%s) + $1 )); shift
  until "$@" >/dev/null 2>&1; do [ "$(date +%s)" -ge "$deadline" ] && return 1; sleep 2; done
}
