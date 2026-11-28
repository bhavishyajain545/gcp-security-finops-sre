#!/usr/bin/env bash
# Is the posture up? guardian healthy, feeds present, policies effective, scan job runnable.
set -uo pipefail
cd "$(dirname "$0")"
PROJECT_ID="$(grep -E '^project_id' terraform/terraform.tfvars | cut -d'"' -f2)"
REGION="${REGION:-us-central1}"
URL="$(terraform -chdir=terraform output -raw guardian_url)"
echo "guardian: $(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $(gcloud auth print-identity-token)" "$URL/health") $URL"
echo "feeds:    $(gcloud asset feeds list --project "$PROJECT_ID" --billing-project "$PROJECT_ID" --format='value(name.basename())' 2>/dev/null | tr '\n' ' ')"
for c in iam.disableServiceAccountKeyCreation storage.publicAccessPrevention storage.uniformBucketLevelAccess compute.requireOsLogin custom.requireCostCenterLabel; do
  printf "policy %-42s %s\n" "$c" "$(gcloud org-policies describe "$c" --project "$PROJECT_ID" --effective --billing-project "$PROJECT_ID" --format='value(spec.rules[0].enforce)' 2>/dev/null)"
done
echo "budget:   $(gcloud billing budgets list --billing-account="$(grep -E '^billing_account' terraform/terraform.tfvars | cut -d'"' -f2)" --filter="displayName:${PROJECT_ID}" --format='value(displayName,amount.specifiedAmount.units)' 2>/dev/null)"
echo "scan job: $(gcloud run jobs describe finops-scan --project "$PROJECT_ID" --region "$REGION" --format='value(metadata.name)' 2>/dev/null)"
