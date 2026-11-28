#!/usr/bin/env bash
# DETECT -> RESPOND drill 2: someone grants roles/editor on the project to an outside Google account.
# The IAM-policy feed sees the new binding; the guardian revokes it and records who/what/how fast.
#   drills/rogue-grant.sh [member]   default user:jainbhavishya545@gmail.com
source "$(dirname "$0")/_lib.sh"
set -u
MEMBER="${1:-user:jainbhavishya545@gmail.com}"
echo "granting roles/editor to $MEMBER"
T0=$(now_ms)
g projects add-iam-policy-binding "$PROJECT_ID" --member="$MEMBER" --role=roles/editor --condition=None --format=none 2>&1 | tail -1
echo "waiting for the guardian to revoke it ..."
if wait_until 240 bash -c "! gcloud projects get-iam-policy $PROJECT_ID --flatten='bindings[].members' --filter='bindings.role=roles/editor AND bindings.members=$MEMBER' --format='value(bindings.members)' | grep -q ."; then
  echo "REVOKED after $(elapsed "$T0") s wall-clock (grant -> revoked)"
else
  echo "!! binding still present after 240 s"
fi
echo "editors now: $(g projects get-iam-policy "$PROJECT_ID" --flatten='bindings[].members' --filter='bindings.role=roles/editor' --format='value(bindings.members)' | tr '\n' ' ')"
finding project_rogue_grant 2   # the feed delivers a second, stale snapshot a second later: recorded as already_compliant, not as a second fix
