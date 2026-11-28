#!/usr/bin/env bash
# Bring-up: Terraform (APIs, registry, build SA) -> images -> Terraform (everything) -> smoke.
#   ./deploy.sh              # full bring-up (~8 min)
#   ./deploy.sh images TAG   # rebuild both images and roll the service + job to TAG
#   ./deploy.sh scan         # run the waste scan once (report only)
set -euo pipefail
cd "$(dirname "$0")"
PROJECT_ID="$(grep -E '^project_id' terraform/terraform.tfvars | cut -d'"' -f2)"
REGION="${REGION:-us-central1}"
MODE="${1:-full}"
tf_out() { terraform -chdir=terraform output -raw "$1"; }

case "$MODE" in
  images)
    TAG="${2:-v$(date -u +%m%d%H%M)}"
    gcloud builds submit --project "$PROJECT_ID" --region "$REGION" --config cloudbuild.yaml --substitutions="_TAG=${TAG},_REGION=${REGION}" . --quiet | tail -2
    # persist the tag in tfvars: a later plain `terraform apply` must not roll the service back to the default tag
    if grep -qE '^image_tag' terraform/terraform.tfvars; then sed -i "s/^image_tag.*/image_tag       = \"${TAG}\"/" terraform/terraform.tfvars; else echo "image_tag       = \"${TAG}\"" >> terraform/terraform.tfvars; fi
    terraform -chdir=terraform apply -input=false -auto-approve | grep -E "Apply complete|Error"
    exit 0 ;;
  scan)
    gcloud run jobs execute finops-scan --project "$PROJECT_ID" --region "$REGION" --wait --quiet
    exit 0 ;;
esac

echo "== 1/4 terraform: APIs, Artifact Registry, Cloud Build SA"
terraform -chdir=terraform init -input=false >/dev/null
terraform -chdir=terraform apply -input=false -auto-approve \
  -target=google_project_service.apis -target=google_artifact_registry_repository.apps \
  -target=google_service_account.build -target=google_project_iam_member.build_roles >/dev/null
echo "== 2/4 images v1 (guardian, finops-scan)"
gcloud builds submit --project "$PROJECT_ID" --region "$REGION" --config cloudbuild.yaml --substitutions="_TAG=v1,_REGION=${REGION}" . --quiet | tail -2
echo "== 3/4 terraform: org policies + custom constraint, asset feeds, guardian, finops job, budget, metrics, alerts, dashboard, WIF"
terraform -chdir=terraform apply -input=false -auto-approve | tail -3
echo "== 4/4 smoke"
./smoke.sh
