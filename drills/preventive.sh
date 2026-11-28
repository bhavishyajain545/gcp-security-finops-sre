#!/usr/bin/env bash
# PREVENT drill: three things the platform refuses before any detector has to notice them.
#   1 a service-account key (iam.disableServiceAccountKeyCreation)
#   2 a public bucket (storage.publicAccessPrevention, inherited from the org)
#   3 a VM without a cost-center label (custom constraint custom.requireCostCenterLabel), then the same VM with the label
source "$(dirname "$0")/_lib.sh"
set -u

echo "== 1 service-account key"
rm -f /tmp/drill-key.json
g iam service-accounts keys create /tmp/drill-key.json --iam-account "sa-finops@${PROJECT_ID}.iam.gserviceaccount.com" 2>&1 | grep -m1 -oE "FAILED_PRECONDITION.*" | sed 's/^/   /'
[ -f /tmp/drill-key.json ] && echo "   !!! key created" && rm -f /tmp/drill-key.json || echo "   -> refused: no key exists"

echo "== 2 public bucket"
B="${PROJECT_ID}-drill-public-$RANDOM"
g storage buckets create "gs://$B" --location="$REGION" --uniform-bucket-level-access >/dev/null 2>&1
g storage buckets add-iam-policy-binding "gs://$B" --member=allUsers --role=roles/storage.objectViewer 2>&1 | grep -m1 -oE "(ERROR|FAILED_PRECONDITION|constraints/storage.publicAccessPrevention).{0,150}" | sed 's/^/   /'
echo "   -> allUsers binding: $(g storage buckets get-iam-policy "gs://$B" --format=json 2>/dev/null | grep -c allUsers) (0 = refused)"
g storage buckets delete "gs://$B" >/dev/null 2>&1

echo "== 3 VM without a cost-center label"
g compute instances create drill-nolabel --zone "$ZONE" --machine-type e2-micro --no-address --labels=env=sandbox 2>&1 | grep -oE "custom.requireCostCenterLabel|Constraint [^ ]+ violated|Operation denied by custom org polic[a-z]*" | head -1 | sed 's/^/   /'
echo "   -> exists: $(g compute instances list --filter='name:drill-nolabel' --format='value(name)' 2>/dev/null | grep -c drill-nolabel) (0 = refused)"
echo "== 3b the same VM with cost-center=sre-portfolio"
g compute instances create drill-nolabel --zone "$ZONE" --machine-type e2-micro --no-address --labels=env=sandbox,cost-center=sre-portfolio,owner=bhavishya,ttl=expired --format='value(name,status)' 2>&1 | tail -1 | sed 's/^/   created: /'
g compute instances delete drill-nolabel --zone "$ZONE" >/dev/null 2>&1 && echo "   (deleted again: the point was the refusal)"
