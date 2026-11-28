#!/usr/bin/env bash
# Before a rebuild: the WIF pool/provider survive teardown soft-deleted (30 days) and 409 on create. Undelete + import.
set -uo pipefail
cd "$(dirname "$0")"
PROJECT_ID="$(grep -E '^project_id' terraform/terraform.tfvars | cut -d'"' -f2)"
terraform -chdir=terraform init -input=false >/dev/null
gcloud iam workload-identity-pools undelete github --location global --project "$PROJECT_ID" --quiet 2>/dev/null && echo "pool undeleted"
gcloud iam workload-identity-pools providers undelete github-oidc --workload-identity-pool github --location global --project "$PROJECT_ID" --quiet 2>/dev/null && echo "provider undeleted"
terraform -chdir=terraform import google_iam_workload_identity_pool.github "projects/${PROJECT_ID}/locations/global/workloadIdentityPools/github" 2>/dev/null | tail -1
terraform -chdir=terraform import google_iam_workload_identity_pool_provider.github "projects/${PROJECT_ID}/locations/global/workloadIdentityPools/github/providers/github-oidc" 2>/dev/null | tail -1
echo "now: ./deploy.sh"
