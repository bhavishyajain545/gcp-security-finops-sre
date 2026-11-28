"""Unit tests for the rule set (run in CI on every push: pytest guardian)."""
from rules import evaluate

P = "bj-sec-finops"
ALLOW = {"user:owner@example.com"}


def feed(asset_type, name, *, iam=None, data=None, deleted=False):
    asset = {"name": name, "assetType": asset_type}
    if iam is not None:
        asset["iamPolicy"] = {"bindings": iam}
    if data is not None:
        asset["resource"] = {"data": data}
    return {"asset": asset, "deleted": deleted, "window": {"startTime": "2026-11-28T00:00:00Z"}}


def test_public_bucket_is_critical_and_remediated():
    f = evaluate(feed("storage.googleapis.com/Bucket", "//storage.googleapis.com/b1",
                      iam=[{"role": "roles/storage.objectViewer", "members": ["allUsers", "user:a@b.c"]}]), P, ALLOW)
    assert [x.rule for x in f] == ["bucket_public"]
    assert f[0].severity == "CRITICAL" and f[0].remediation == "bucket_make_private" and f[0].asset == "b1"


def test_private_bucket_is_clean():
    assert evaluate(feed("storage.googleapis.com/Bucket", "//storage.googleapis.com/b1",
                         iam=[{"role": "roles/storage.objectViewer", "members": ["user:a@b.c"]}]), P, ALLOW) == []


def test_open_ssh_firewall():
    f = evaluate(feed("compute.googleapis.com/Firewall", "//compute.googleapis.com/projects/p/global/firewalls/fw",
                      data={"name": "fw", "direction": "INGRESS", "sourceRanges": ["0.0.0.0/0"], "allowed": [{"IPProtocol": "tcp", "ports": ["22"]}]}), P, ALLOW)
    assert f[0].rule == "firewall_open" and f[0].severity == "HIGH" and f[0].remediation == "firewall_disable"


def test_open_everything_is_critical_and_port_ranges_count():
    f = evaluate(feed("compute.googleapis.com/Firewall", "//x/fw", data={"name": "fw", "sourceRanges": ["::/0"], "allowed": [{"IPProtocol": "all"}]}), P, ALLOW)
    assert f[0].severity == "CRITICAL"
    f = evaluate(feed("compute.googleapis.com/Firewall", "//x/fw", data={"name": "fw", "sourceRanges": ["0.0.0.0/0"], "allowed": [{"IPProtocol": "tcp", "ports": ["3000-4000"]}]}), P, ALLOW)
    assert f[0].details["why"].startswith("admin ports tcp:3000-4000")


def test_firewall_web_from_internet_is_fine_and_disabled_rule_ignored():
    assert evaluate(feed("compute.googleapis.com/Firewall", "//x/fw", data={"name": "fw", "sourceRanges": ["0.0.0.0/0"], "allowed": [{"IPProtocol": "tcp", "ports": ["443"]}]}), P, ALLOW) == []
    assert evaluate(feed("compute.googleapis.com/Firewall", "//x/fw", data={"name": "fw", "disabled": True, "sourceRanges": ["0.0.0.0/0"], "allowed": [{"IPProtocol": "all"}]}), P, ALLOW) == []


def test_rogue_editor_grant_is_revoked_but_project_sas_and_owner_are_allowlisted():
    f = evaluate(feed("cloudresourcemanager.googleapis.com/Project", "//cloudresourcemanager.googleapis.com/projects/1",
                      iam=[{"role": "roles/editor", "members": ["user:intruder@gmail.com", f"serviceAccount:sa-x@{P}.iam.gserviceaccount.com", "serviceAccount:123@cloudbuild.gserviceaccount.com"]},
                           {"role": "roles/owner", "members": ["user:owner@example.com"]},
                           {"role": "roles/viewer", "members": ["user:anyone@gmail.com"]}]), P, ALLOW)
    assert [x.rule for x in f] == ["project_rogue_grant"]
    assert f[0].details["revoke"] == {"roles/editor": ["user:intruder@gmail.com"]}


def test_foreign_service_account_owner_is_alert_only():
    f = evaluate(feed("cloudresourcemanager.googleapis.com/Project", "//c/projects/1",
                      iam=[{"role": "roles/owner", "members": ["serviceAccount:bot@other-project.iam.gserviceaccount.com"]}]), P, ALLOW)
    assert f[0].rule == "project_foreign_sa_grant" and f[0].action == "alert"


def test_all_authenticated_users_editor_is_revoked():
    f = evaluate(feed("cloudresourcemanager.googleapis.com/Project", "//c/projects/1", iam=[{"role": "roles/editor", "members": ["allAuthenticatedUsers"]}]), P, ALLOW)
    assert f[0].remediation == "project_revoke" and f[0].severity == "CRITICAL"


def test_sa_impersonation_by_outsider_alerts():
    f = evaluate(feed("iam.googleapis.com/ServiceAccount", f"//iam.googleapis.com/projects/{P}/serviceAccounts/sa-guardian@{P}.iam.gserviceaccount.com",
                      iam=[{"role": "roles/iam.serviceAccountTokenCreator", "members": ["user:someone@gmail.com"]}]), P, ALLOW)
    assert f[0].rule == "sa_impersonation_grant" and f[0].action == "alert"


def test_deleted_assets_are_ignored():
    assert evaluate(feed("storage.googleapis.com/Bucket", "//storage.googleapis.com/b1", iam=[{"role": "r", "members": ["allUsers"]}], deleted=True), P, ALLOW) == []
