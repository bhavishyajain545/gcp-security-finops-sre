"""Pure rule evaluation over Cloud Asset Inventory feed messages. No cloud calls here, so it is unit-testable.

A feed message looks like
  {"asset": {"name": "//compute.googleapis.com/projects/p/global/firewalls/x", "assetType": "compute.googleapis.com/Firewall",
             "resource": {"data": {...}}, "iamPolicy": {"bindings": [...]}, "updateTime": "..."},
   "priorAsset": {...}, "priorAssetState": "PRESENT", "window": {"startTime": "..."}, "deleted": false}
"""
from __future__ import annotations

from dataclasses import dataclass, field

PUBLIC_MEMBERS = {"allUsers", "allAuthenticatedUsers"}
SENSITIVE_ROLES = {
    "roles/owner", "roles/editor", "roles/iam.securityAdmin", "roles/resourcemanager.projectIamAdmin",
    "roles/iam.serviceAccountTokenCreator", "roles/iam.serviceAccountKeyAdmin", "roles/iam.serviceAccountAdmin",
}
GOOGLE_MANAGED_SUFFIXES = (
    "@cloudbuild.gserviceaccount.com", "@cloudservices.gserviceaccount.com", "@developer.gserviceaccount.com",
    "@containerregistry.iam.gserviceaccount.com", "@system.gserviceaccount.com",
)
ADMIN_PORTS = {"22", "3389"}


@dataclass
class Finding:
    rule: str
    severity: str            # CRITICAL | HIGH | MEDIUM | INFO
    asset: str
    asset_type: str
    action: str              # remediate | alert
    remediation: str = ""    # bucket_make_private | firewall_disable | project_revoke
    details: dict = field(default_factory=dict)


def _short(asset_name: str) -> str:
    return asset_name.split("/")[-1] if asset_name else asset_name


def is_allowlisted(member: str, project_id: str, allow: set[str]) -> bool:
    if member in allow:
        return True
    if member.startswith("serviceAccount:"):
        email = member.split(":", 1)[1]
        if email.endswith(f"@{project_id}.iam.gserviceaccount.com"):
            return True
        if "gcp-sa-" in email or email.endswith(GOOGLE_MANAGED_SUFFIXES):
            return True
    return False


def _firewall_is_open(data: dict) -> tuple[bool, str]:
    if data.get("disabled"):
        return False, ""
    if data.get("direction", "INGRESS") != "INGRESS":
        return False, ""
    ranges = set(data.get("sourceRanges") or [])
    if not ranges & {"0.0.0.0/0", "::/0"}:
        return False, ""
    hits = []
    for rule in data.get("allowed") or []:
        proto = (rule.get("IPProtocol") or rule.get("ipProtocol") or "").lower()
        ports = rule.get("ports") or []
        if proto == "all":
            return True, "all protocols from the internet"
        if proto in ("tcp", "udp") and not ports:
            return True, f"all {proto} ports from the internet"
        for p in ports:
            lo, _, hi = str(p).partition("-")
            if hi:
                if any(int(lo) <= int(ap) <= int(hi) for ap in ADMIN_PORTS):
                    hits.append(f"{proto}:{p}")
            elif lo in ADMIN_PORTS:
                hits.append(f"{proto}:{p}")
    return (True, "admin ports " + ", ".join(hits) + " from the internet") if hits else (False, "")


def evaluate(msg: dict, project_id: str, allow: set[str]) -> list[Finding]:
    if msg.get("deleted"):
        return []
    asset = msg.get("asset") or {}
    name, atype = asset.get("name", ""), asset.get("assetType", "")
    findings: list[Finding] = []

    if atype == "storage.googleapis.com/Bucket" and asset.get("iamPolicy"):
        public = sorted({m for b in asset["iamPolicy"].get("bindings", []) for m in b.get("members", []) if m in PUBLIC_MEMBERS})
        if public:
            findings.append(Finding("bucket_public", "CRITICAL", _short(name), atype, "remediate", "bucket_make_private",
                                    {"members": public, "roles": sorted({b["role"] for b in asset["iamPolicy"]["bindings"] if set(b.get("members", [])) & PUBLIC_MEMBERS})}))

    elif atype == "compute.googleapis.com/Firewall" and asset.get("resource"):
        data = asset["resource"].get("data") or {}
        is_open, why = _firewall_is_open(data)
        if is_open:
            sev = "CRITICAL" if why.startswith("all") else "HIGH"
            findings.append(Finding("firewall_open", sev, data.get("name") or _short(name), atype, "remediate", "firewall_disable",
                                    {"why": why, "network": _short(data.get("network", "")), "sourceRanges": data.get("sourceRanges")}))

    elif atype == "cloudresourcemanager.googleapis.com/Project" and asset.get("iamPolicy"):
        revoke: dict[str, list[str]] = {}
        alert: dict[str, list[str]] = {}
        for b in asset["iamPolicy"].get("bindings", []):
            role = b.get("role", "")
            if role not in SENSITIVE_ROLES:
                continue
            for m in b.get("members", []):
                if is_allowlisted(m, project_id, allow):
                    continue
                if m in PUBLIC_MEMBERS or m.split(":", 1)[0] in ("user", "group", "domain"):
                    revoke.setdefault(role, []).append(m)
                else:
                    alert.setdefault(role, []).append(m)  # a foreign service account: a human decides
        if revoke:
            findings.append(Finding("project_rogue_grant", "CRITICAL", project_id, atype, "remediate", "project_revoke", {"revoke": revoke}))
        if alert:
            findings.append(Finding("project_foreign_sa_grant", "HIGH", project_id, atype, "alert", "", {"members": alert}))

    elif atype == "iam.googleapis.com/ServiceAccount" and asset.get("iamPolicy"):
        risky = {}
        for b in asset["iamPolicy"].get("bindings", []):
            if b.get("role") in ("roles/iam.serviceAccountTokenCreator", "roles/iam.serviceAccountUser", "roles/iam.serviceAccountKeyAdmin"):
                outsiders = [m for m in b.get("members", []) if not is_allowlisted(m, project_id, allow)]
                if outsiders:
                    risky[b["role"]] = outsiders
        if risky:
            findings.append(Finding("sa_impersonation_grant", "HIGH", _short(name), atype, "alert", "", {"members": risky}))

    return findings
