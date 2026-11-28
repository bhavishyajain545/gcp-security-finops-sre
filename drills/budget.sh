#!/usr/bin/env bash
# BUDGET drill: a budget notification at 100% reaches the guardian, which stops every running env=sandbox VM.
# Billing budgets notify on their own schedule (roughly hourly), so the drill publishes a message in the exact
# format Cloud Billing uses, flagged simulated=true in the attributes. The response path is the real one.
source "$(dirname "$0")/_lib.sh"
set -u
g compute instances describe drill-sandbox-vm --zone "$ZONE" --format='value(status)' >/dev/null 2>&1 \
  || g compute instances create drill-sandbox-vm --zone "$ZONE" --machine-type e2-micro --no-address --labels=env=sandbox,cost-center=sre-portfolio,owner=bhavishya >/dev/null 2>&1
g compute instances start drill-sandbox-vm --zone "$ZONE" >/dev/null 2>&1 || true
echo "sandbox VM: $(g compute instances describe drill-sandbox-vm --zone "$ZONE" --format='value(name,status)')"
MSG="{\"budgetDisplayName\":\"${PROJECT_ID} monthly\",\"alertThresholdExceeded\":1.0,\"costAmount\":512.40,\"budgetAmount\":500.0,\"currencyCode\":\"INR\",\"costIntervalStart\":\"$(date -u +%Y-%m-01T00:00:00Z)\"}"
echo "publishing budget notification: 102% of INR 500 spent"
T0=$(now_ms)
g pubsub topics publish budget-alerts --message "$MSG" --attribute simulated=true,budgetId=drill --format='value(messageIds)' | sed 's/^/   message /'
if wait_until 240 bash -c "gcloud compute instances describe drill-sandbox-vm --zone $ZONE --project $PROJECT_ID --format='value(status)' | grep -qE 'STOPPING|TERMINATED'"; then
  echo "sandbox VM stopping after $(elapsed "$T0") s"
else
  echo "!! VM still running after 240 s"
fi
echo "sandbox VM: $(g compute instances describe drill-sandbox-vm --zone "$ZONE" --format='value(name,status)')"
finding budget_overrun
