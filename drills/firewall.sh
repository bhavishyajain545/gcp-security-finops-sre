#!/usr/bin/env bash
# DETECT -> RESPOND drill 1: an SSH-from-anywhere firewall rule. The asset feed sees it, the guardian disables it.
source "$(dirname "$0")/_lib.sh"
set -u
NAME="drill-open-ssh-$(date -u +%H%M%S)"
echo "creating $NAME: tcp:22 from 0.0.0.0/0 on default"
T0=$(now_ms)
g compute firewall-rules create "$NAME" --network default --direction INGRESS --allow tcp:22 --source-ranges 0.0.0.0/0 --format='value(name,disabled)' 2>&1 | tail -1
echo "waiting for the guardian to disable it ..."
if wait_until 240 bash -c "gcloud compute firewall-rules describe $NAME --project $PROJECT_ID --format='value(disabled)' | grep -q True"; then
  echo "DISABLED after $(elapsed "$T0") s wall-clock (change -> remediated)"
else
  echo "!! still enabled after 240 s"
fi
g compute firewall-rules describe "$NAME" --format='table(name,direction,sourceRanges.list(),allowed[].map().firewall_rule().list(),disabled)' 2>/dev/null
finding firewall_open
g compute firewall-rules delete "$NAME" >/dev/null 2>&1 &
