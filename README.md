# Security + FinOps posture that acts: prevent, detect, respond, optimise

[![architecture](docs/architecture.png)](demo/demo.mp4)

Guardrails on Google Cloud that do something, measured the way a service is measured. **Prevent:** org policies as
code plus a **custom constraint** written for this organisation (a Compute instance cannot be created without a
`cost-center` label). **Detect:** two **Cloud Asset Inventory feeds** publish every IAM-policy and resource change to
Pub/Sub within seconds. **Respond:** a Cloud Run **guardian** evaluates each change against a unit-tested rule set,
fixes what is safe to fix on its own (public bucket made private, internet-open firewall rule disabled, rogue
owner/editor grant revoked, sandbox VMs stopped when a budget hits 100%), alerts a human for the rest, and writes
every decision to **BigQuery** with its **detect-to-fix latency**, the SLI of the control. **Optimise:** a scheduled
**waste scanner** prices unattached disks, idle IPs, stopped VMs' disks, unlabelled VMs, old snapshots; as the
**TTL janitor** it deletes sandbox resources whose `ttl` label has passed. Terraform for everything; a keyless,
read-only CI verifies the live posture every day and fails on drift.

- Demo video: [`demo/demo.mp4`](demo/demo.mp4) · captions [`demo/captions.srt`](demo/captions.srt) · transcript [`demo/transcript.md`](demo/transcript.md)
- Docs site: [`docs/index.html`](docs/index.html) · rules: [`guardian/rules.py`](guardian/rules.py) · scanner: [`finops/scan.py`](finops/scan.py) · drills: [`drills/`](drills/)
- Project: `bj-sec-finops` · region `us-central1`
- **Rebuild from scratch, with the gotchas: [`REBUILD.md`](REBUILD.md)**

## The four layers

| Layer | What | Where |
|---|---|---|
| Prevent | `iam.disableServiceAccountKeyCreation` / `KeyUpload`, `storage.publicAccessPrevention` (org), `storage.uniformBucketLevelAccess`, `compute.requireOsLogin`, `iam.automaticIamGrantsForDefaultServiceAccounts`, custom `custom.requireCostCenterLabel` | [`terraform/orgpolicy.tf`](terraform/orgpolicy.tf) |
| Detect | feeds `iam-policy-changes` (Bucket, Project, ServiceAccount IAM) and `resource-changes` (Firewall, Bucket, Instance bodies) → topic `asset-changes` | [`terraform/feeds.tf`](terraform/feeds.tf) |
| Respond | guardian (Cloud Run, Pub/Sub push with OIDC): `bucket_public` → private, `firewall_open` → disabled, `project_rogue_grant` → revoked, `project_foreign_sa_grant` / `sa_impersonation_grant` → alert, `budget_overrun` → stop sandbox VMs; ledger `posture.findings`; metrics `guardrails/violations`, `guardrails/remediation_seconds`; CRITICAL alert | [`guardian/`](guardian/), [`terraform/guardian.tf`](terraform/guardian.tf), [`terraform/monitoring.tf`](terraform/monitoring.tf) |
| Optimise | finops-scan job (daily, on demand): categories priced in USD/month, ledger `posture.waste`, metrics `finops/waste_usd_month`, `finops/resources_flagged`, waste alert; `JANITOR=1` deletes expired `env=sandbox` resources; project budget INR 500 → Pub/Sub `budget-alerts` → guardian | [`finops/`](finops/), [`terraform/finops.tf`](terraform/finops.tf) |

## Drills

| Drill | Command | Expect |
|---|---|---|
| Prevent | `drills/preventive.sh` | SA key refused · `allUsers` on a bucket refused by public access prevention · VM without `cost-center` refused by the custom constraint, the same VM with the label created |
| Open firewall | `drills/firewall.sh` | rule `tcp:22 from 0.0.0.0/0` created → disabled by the guardian; wall-clock seconds printed; finding row with `latency_s` |
| Rogue grant | `drills/rogue-grant.sh [member]` | `roles/editor` granted to an outside account → revoked; seconds; finding |
| Waste + janitor | `drills/waste.sh` | planted disk / idle IP / stopped VM / unlabelled VM → scan 1 prices them; scan 2 (`JANITOR=1`) deletes the expired sandbox ones only |
| Budget | `drills/budget.sh` | a budget notification at 102% (same JSON as Cloud Billing, flagged simulated) → the running sandbox VM is stopped; finding |

## Measured (recorded run, 2026-11-28)

| | |
|---|---|
| Open firewall → disabled | **11.6 s** from the change (feed window) to the rule reading disabled; 13.1 s wall-clock around the drill's create call and polling |
| Rogue editor grant → revoked | **3.2 s** detect-to-fix; 9.5 s wall-clock (validation runs: 3.1–4.4 s / 12.6–13.9 s) |
| Prevented at the API | SA key, public bucket, unlabelled VM: all three refused with the constraint named; the same VM with `cost-center` created |
| Waste scan | 5 resources flagged, **US$13.10/month** (idle IP 7.30, 50 GB pd-balanced 5.00, stopped VM's disk 0.80, unlabelled VM, bucket without lifecycle); janitor deleted the 3 expired sandbox items and nothing else |
| Budget 100% → sandbox stopped | VM `STOPPING` **5.6 s** after the (simulated, flagged) 102% notification |
| Guardian on its own | the real budget also published (0%, recorded as `budget_threshold`); the second, stale snapshot of each IAM change is recorded as `already_compliant` rather than counted as a fix |

## What is where

```
guardian/       app.py (Flask: /asset, /budget, /healthz), rules.py (pure rules), test_rules.py, Dockerfile
finops/         scan.py (inventory, pricing, ledger, janitor), prices.py, Dockerfile
posture/        check.py: keyless read-only verification of the live posture (CI, daily)
drills/         preventive.sh, firewall.sh, rogue-grant.sh, waste.sh, budget.sh, cleanup.sh
terraform/      orgpolicy.tf, feeds.tf, guardian.tf (service, push subs, budget), finops.tf (job, scheduler), monitoring.tf, iam.tf (WIF), main.tf
.github/        posture.yml: pytest rules -> verify live posture (WIF)
deploy.sh       bring-up;  smoke.sh;  teardown.sh;  reimport.sh;  audit-billing.sh;  cloudbuild.yaml
docs/           index.html (GitHub Pages), architecture.html (live diagram), architecture.png
demo/           scenes.py + recorder.py, demo.mp4, captions, transcript
```

## Cost while it runs

Idle it is about nothing: Cloud Run scales to zero, Pub/Sub, BigQuery and the feeds are pennies. The drills create an
e2-micro/e2-small, a 50 GB disk and a reserved IP for minutes (cents); the janitor and `drills/cleanup.sh` remove
them. `./teardown.sh` destroys everything including the org-level custom constraint and audits the project.
