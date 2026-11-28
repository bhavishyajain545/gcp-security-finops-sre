#!/usr/bin/env bash
# Full teardown so nothing bills afterwards: drill leftovers -> terraform destroy (incl. the org-level custom constraint) -> audit.
set -uo pipefail
cd "$(dirname "$0")"
PROJECT_ID="$(grep -E '^project_id' terraform/terraform.tfvars | cut -d'"' -f2)"
echo "== 1/3 drill leftovers"
drills/cleanup.sh
echo "== 2/3 terraform destroy"
terraform -chdir=terraform init -input=false >/dev/null 2>&1 || true
terraform -chdir=terraform destroy -input=false -auto-approve 2>&1 | grep -v 'Still destroying' | tail -4
for b in $(gcloud storage ls --project "$PROJECT_ID" 2>/dev/null); do echo "  delete bucket $b"; gcloud storage rm -r "$b" --project "$PROJECT_ID" --quiet || true; done
echo "== 3/3 what is left in $PROJECT_ID"
./audit-billing.sh "$PROJECT_ID"
echo "org custom constraints left:"; gcloud org-policies list-custom-constraints --organization "$(grep -E '^org_id' terraform/terraform.tfvars | cut -d'"' -f2)" --format='value(name)' 2>/dev/null
echo "done. The WIF pool is soft-deleted for 30 days; an empty project costs nothing. Rebuild: ./reimport.sh then ./deploy.sh."
