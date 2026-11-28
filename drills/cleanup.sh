#!/usr/bin/env bash
# Remove everything the drills create (idempotent).
source "$(dirname "$0")/_lib.sh"
for i in $(g compute instances list --filter='name~^drill-' --format='value(name,zone.basename())' | tr '\t' ','); do
  g compute instances delete "${i%,*}" --zone "${i#*,}" >/dev/null 2>&1 && echo "  deleted instance ${i%,*}"
done
for d in $(g compute disks list --filter='name~^drill-' --format='value(name,zone.basename())' | tr '\t' ','); do
  g compute disks delete "${d%,*}" --zone "${d#*,}" >/dev/null 2>&1 && echo "  deleted disk ${d%,*}"
done
for a in $(g compute addresses list --filter='name~^drill-' --format='value(name,region.basename())' | tr '\t' ','); do
  g compute addresses delete "${a%,*}" --region "${a#*,}" >/dev/null 2>&1 && echo "  deleted address ${a%,*}"
done
for f in $(g compute firewall-rules list --filter='name~^drill-' --format='value(name)'); do
  g compute firewall-rules delete "$f" >/dev/null 2>&1 && echo "  deleted firewall $f"
done
for b in $(gcloud storage ls --project "$PROJECT_ID" 2>/dev/null | grep drill-public); do
  gcloud storage rm -r "$b" --project "$PROJECT_ID" --quiet >/dev/null 2>&1 && echo "  deleted bucket $b"
done
g projects remove-iam-policy-binding "$PROJECT_ID" --member=user:jainbhavishya545@gmail.com --role=roles/editor --condition=None --format=none >/dev/null 2>&1 && echo "  removed drill editor grant"
true
