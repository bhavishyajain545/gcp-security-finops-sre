# Rebuild from zero

Terraform owns everything (including an org-level custom constraint); `deploy.sh` builds the two images, applies and
smoke-tests. About 8 minutes to a working posture.

## 0. Prerequisites

| Need | Notes |
|---|---|
| Billing-linked GCP project under an organisation | A billing account allows 5 linked projects by default; unlink a finished one first. You need Org Policy Administrator on the org for the custom constraint. |
| `gcloud` >= 590, `terraform` >= 1.6, Python 3.12 | `pip install pytest` to run the rule tests locally. |
| A GitHub repo at `github_repo` (tfvars) | CI auth is bound to exactly this `owner/repo` by the WIF attribute condition. |

Organisation constraints (domain-restricted sharing): override per project, then wait a minute before the first apply.

```bash
export PROJECT_ID=bj-sec-finops
gcloud services enable orgpolicy.googleapis.com --project "$PROJECT_ID"
cat > /tmp/drs.yaml <<EOF
name: projects/$PROJECT_ID/policies/iam.allowedPolicyMemberDomains
spec:
  rules:
  - allowAll: true
EOF
gcloud org-policies set-policy /tmp/drs.yaml --project "$PROJECT_ID" --billing-project "$PROJECT_ID"
gcloud auth application-default set-quota-project "$PROJECT_ID"   # the Asset and Org Policy APIs bill the quota project
```

## 1. Project

```bash
gcloud projects create "$PROJECT_ID" --organization <ORG_ID>
gcloud billing projects link "$PROJECT_ID" --billing-account <BILLING_ACCOUNT_ID>
```

## 2. Configure

```bash
git clone https://github.com/bhavishyajain545/gcp-security-finops-sre && cd gcp-security-finops-sre
$EDITOR terraform/terraform.tfvars     # project_id, org_id, billing_account, github_repo, alert_email
```

If you change `project_id`, also change it in `.github/workflows/posture.yml` (env block).

## 3. Bring-up

```bash
./deploy.sh     # 1 terraform (APIs, registry, build SA)  2 images  3 terraform (everything)  4 smoke
```

## 4. CI secret (once)

```bash
terraform -chdir=terraform output -raw workload_identity_provider   # -> repo secret GCP_WORKLOAD_IDENTITY_PROVIDER
```

## 5. Drills

```bash
drills/preventive.sh      # SA key, public bucket, unlabelled VM: refused
drills/firewall.sh        # open SSH rule -> disabled by the guardian, seconds printed
drills/rogue-grant.sh     # editor grant to an outsider -> revoked
drills/waste.sh           # plant waste -> scan (priced) -> janitor deletes the expired sandbox items
drills/budget.sh          # simulated 102% budget notification -> sandbox VM stopped
drills/cleanup.sh
```

## 6. Demo

`demo/scenes.py` drives a signed-in Chrome (`--remote-debugging-port=9222`) and WSL; narration via Google Cloud TTS;
`python -u demo/scenes.py` writes `demo/demo.mp4`, captions and transcript.

## 7. Tear down (stop all cost)

```bash
./teardown.sh   # drill leftovers -> terraform destroy (incl. the org custom constraint) -> audit
```

Rebuilding later: `./reimport.sh` first (the WIF pool/provider survive soft-deleted and 409 on create).

## Gotchas met while building

- **The org already enforced `storage.publicAccessPrevention`**, so the planned "public bucket → auto-fix" drill
  became a prevention drill: the `allUsers` binding is refused at the API. The guardian keeps the rule (unit-tested)
  for organisations where that constraint cannot be enforced everywhere; the firewall and rogue-grant drills show the
  detect → respond loop instead.
- `gcloud run services update --update-env-vars KEY=a,b,c` splits on the commas. Use the alternate-delimiter syntax
  `--update-env-vars "^|^KEY=a,b,c"`.
- Asset feeds and Org Policy calls need a quota project: the provider is configured with `user_project_override` +
  `billing_project`, and the feeds set `billing_project` explicitly.
- A custom constraint lives at the organisation; the policy that enforces it lives on the project. Both are Terraform
  resources, so `terraform destroy` removes the constraint from the org as well.
- Pub/Sub push to Cloud Run: the service keeps `ingress = all` (the push comes from Google's edge, not from your VPC)
  and is protected by IAM: only `sa-pubsub-push` holds `run.invoker`, and the subscription sends its OIDC token.
- **The posture check caught a real regression on its first green-path run.** `deploy.sh images TAG` used to pass the
  image tag only as `-var`; the next plain `terraform apply` (an IAM change) rolled the guardian and the job back to the
  default `v1` image, and CI reported the guardian's `/health` as 404. The tag now lives in `terraform.tfvars`.
- Google's front end answers `/healthz` on a Cloud Run URL with its own 404 before the request reaches the container;
  the health route is `/health`.
- `roles/cloudasset.viewer` does not include `cloudasset.feeds.list`; the CI verifier gets a two-permission custom role.
  Calls that name the project as quota project (`x-goog-user-project`) also need `serviceusage.services.use`, which
  `roles/viewer` lacks.
- A federated (WIF) identity cannot mint an audience-bound ID token through `gcloud auth print-identity-token`; a second
  `google-github-actions/auth` step with `token_format: id_token` does it.
- The asset feed fires while the offending create operation is still running: the first firewall patch returned
  "resource is not ready". Remediations retry transient errors for ~30 s. The feed also delivers a second, stale
  snapshot of an IAM change a second later; the guardian records that as `already_compliant`, not as a second fix.
- A budget notification arrives about hourly and only when a threshold is crossed; the budget drill publishes a
  message in Cloud Billing's exact JSON shape with an attribute `simulated=true`, so the response path is real and the
  record says what it was.
