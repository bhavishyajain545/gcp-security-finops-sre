#!/usr/bin/env bash
# OPTIMISE drill: plant typical waste, scan (report), then let the janitor delete what has expired.
#   an unattached 50 GB disk (sandbox, ttl expired) · a reserved external IP nobody uses · a stopped VM that still pays for its disk
source "$(dirname "$0")/_lib.sh"
set -u
PAST="$(date -u -d '-1 day' +%Y-%m-%dt%H-%M 2>/dev/null || date -u +%Y-%m-%dt00-00)"
echo "== planting waste (labels: env=sandbox, ttl=$PAST)"
g compute disks create drill-orphan-disk --zone "$ZONE" --size 50GB --type pd-balanced --labels=env=sandbox,ttl="$PAST",cost-center=sre-portfolio >/dev/null 2>&1 && echo "   disk/drill-orphan-disk 50 GB pd-balanced, attached to nothing"
g compute addresses create drill-idle-ip --region "$REGION" >/dev/null 2>&1 \
  && g compute addresses update drill-idle-ip --region "$REGION" --update-labels=env=sandbox,ttl="$PAST" >/dev/null 2>&1 && echo "   address/drill-idle-ip reserved, unused"
g compute instances create drill-stopped-vm --zone "$ZONE" --machine-type e2-small --no-address --boot-disk-size 20GB --labels=cost-center=sre-portfolio,env=sandbox,ttl="$PAST" >/dev/null 2>&1 \
  && g compute instances stop drill-stopped-vm --zone "$ZONE" >/dev/null 2>&1 && echo "   instance/drill-stopped-vm e2-small, STOPPED (its 20 GB disk still bills)"
g compute instances create drill-unlabelled --zone "$ZONE" --machine-type e2-micro --no-address --labels=cost-center=unknown >/dev/null 2>&1 && echo "   instance/drill-unlabelled e2-micro RUNNING, no owner label"

echo "== scan 1: report only"
g run jobs execute finops-scan --region "$REGION" --wait --format=none 2>/dev/null
EX=$(g run jobs executions list --job finops-scan --region "$REGION" --limit 1 --format='value(name)')
g logging read "resource.type=cloud_run_job AND labels.\"run.googleapis.com/execution_name\"=$EX" --format='value(textPayload)' --limit 60 2>/dev/null | tac | grep -vE '^$|Container called'

echo "== scan 2: JANITOR=1 (deletes env=sandbox resources whose ttl has passed)"
g run jobs execute finops-scan --region "$REGION" --wait --update-env-vars JANITOR=1 --format=none 2>/dev/null
EX=$(g run jobs executions list --job finops-scan --region "$REGION" --limit 1 --format='value(name)')
g logging read "resource.type=cloud_run_job AND labels.\"run.googleapis.com/execution_name\"=$EX" --format='value(textPayload)' --limit 60 2>/dev/null | tac | grep -vE '^$|Container called'
g run jobs update finops-scan --region "$REGION" --update-env-vars JANITOR=0 --format=none 2>/dev/null

echo "== left behind (the janitor never touches resources without an expired ttl)"
g compute instances list --format='table(name,zone.basename(),machineType.basename(),status,labels.list())'
g compute disks list --filter='-users:*' --format='table(name,zone.basename(),sizeGb,type.basename())'
g compute addresses list --format='table(name,region.basename(),status)'
