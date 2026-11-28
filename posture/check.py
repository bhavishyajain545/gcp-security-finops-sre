"""Continuous posture verification (CI, keyless, read-only). Exit 1 if the posture drifted.

Checks: the preventive policies are effective on the project, both asset feeds exist, the guardian answers,
and prints the findings of the last 24 h so the CI log doubles as a daily report.
  python posture/check.py --project bj-sec-finops --guardian-url https://... [--id-token TOKEN]
"""
from __future__ import annotations

import argparse
import sys
import urllib.request

import google.auth
from google.auth.transport.requests import AuthorizedSession

POLICIES = ["iam.disableServiceAccountKeyCreation", "storage.publicAccessPrevention", "storage.uniformBucketLevelAccess", "compute.requireOsLogin", "custom.requireCostCenterLabel"]
FEEDS = {"iam-policy-changes", "resource-changes"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--guardian-url", required=True)
    ap.add_argument("--id-token", default="")
    a = ap.parse_args()
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    s = AuthorizedSession(creds)
    hdr = {"x-goog-user-project": a.project}
    failures = []

    print("== preventive policies (effective)")
    for c in POLICIES:
        r = s.get(f"https://orgpolicy.googleapis.com/v2/projects/{a.project}/policies/{c}:getEffectivePolicy", headers=hdr)
        enforced = r.ok and any(rule.get("enforce") for rule in r.json().get("spec", {}).get("rules", []))
        print(f"  {c:<42} {'ENFORCED' if enforced else 'NOT ENFORCED' if r.ok else f'UNKNOWN (HTTP {r.status_code})'}")
        if not enforced:
            failures.append(f"policy {c} not enforced")

    print("== asset feeds")
    r = s.get(f"https://cloudasset.googleapis.com/v1/projects/{a.project}/feeds", headers=hdr)
    names = {f["name"].split("/")[-1] for f in r.json().get("feeds", [])} if r.ok else set()
    print("  " + (", ".join(sorted(names)) or f"none ({r.status_code} {r.text[:160]})"))
    if not FEEDS <= names:
        failures.append(f"feeds missing: {FEEDS - names}")

    print("== guardian")
    try:
        req = urllib.request.Request(a.guardian_url.rstrip("/") + "/health", headers={"Authorization": f"Bearer {a.id_token}"} if a.id_token else {})
        with urllib.request.urlopen(req, timeout=20) as resp:
            print(f"  {resp.status} {resp.read(200).decode()}")
    except Exception as exc:  # noqa: BLE001
        body = getattr(exc, "read", lambda: b"")()[:160]
        print(f"  unreachable: {exc} {body!r}")
        failures.append("guardian unhealthy")

    print("== findings, last 24 h")
    q = {"query": f"SELECT rule, severity, action, COUNT(*) n, ROUND(AVG(latency_s),1) avg_s FROM `{a.project}.posture.findings` WHERE ts > TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 1 DAY) GROUP BY 1,2,3 ORDER BY n DESC", "useLegacySql": False}
    r = s.post(f"https://bigquery.googleapis.com/bigquery/v2/projects/{a.project}/queries", headers=hdr, json=q)
    for row in (r.json().get("rows") or []) if r.ok else []:
        v = [c.get("v") for c in row["f"]]
        print(f"  {v[0]:<26} {v[1]:<9} {v[2]:<20} n={v[3]} avg={v[4]}s")
    if r.ok and not r.json().get("rows"):
        print("  none")

    print("\nposture:", "DRIFTED -> " + "; ".join(failures) if failures else "OK")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
