"""guardian: Cloud Run service behind two Pub/Sub push subscriptions.

  POST /asset   Cloud Asset Inventory feed message -> rules.evaluate -> remediate / alert -> finding (BigQuery, metrics, log)
  POST /budget  Cloud Billing budget notification -> at 100% (actual or forecast) stop every running VM labelled env=sandbox
  GET  /health

Every finding carries the detect-to-fix latency: seconds from the change (feed window start) to the remediation
returning. That number is the SLI of this control.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import logging
import os
import time

from flask import Flask, jsonify, request
from google.api_core.exceptions import GoogleAPICallError
from google.cloud import bigquery, compute_v1, monitoring_v3, resourcemanager_v3, storage
from google.iam.v1 import iam_policy_pb2, policy_pb2  # type: ignore

from rules import Finding, PUBLIC_MEMBERS, evaluate

PROJECT = os.environ["PROJECT_ID"]
DATASET = os.environ.get("DATASET", "posture")
ALLOW = {m.strip() for m in os.environ.get("ALLOWED_PRIMITIVE_MEMBERS", "").split(",") if m.strip()}

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("guardian")
app = Flask(__name__)
_bq = bigquery.Client(project=PROJECT)
_mon = monitoring_v3.MetricServiceClient()


# ------------------------------------------------------------------ remediations
class AlreadyCompliant(Exception):
    """The feed delivered a stale or duplicate snapshot: the live resource is already fine. Recorded, not counted as a fix."""


def bucket_make_private(name: str, f: Finding) -> str:
    b = storage.Client(project=PROJECT).bucket(name)
    policy = b.get_iam_policy(requested_policy_version=3)
    removed = 0
    for binding in policy.bindings:
        before = len(binding["members"])
        binding["members"] = {m for m in binding["members"] if m not in PUBLIC_MEMBERS}
        removed += before - len(binding["members"])
    if removed == 0:
        raise AlreadyCompliant("no public member on the live bucket")
    policy.bindings = [bd for bd in policy.bindings if bd["members"]]
    b.set_iam_policy(policy)
    b.iam_configuration.public_access_prevention = "enforced"
    b.patch()
    return f"removed {removed} public member(s); public access prevention enforced"


def firewall_disable(name: str, f: Finding) -> str:
    client = compute_v1.FirewallsClient()
    if client.get(project=PROJECT, firewall=name).disabled:
        raise AlreadyCompliant("rule already disabled")
    op = client.patch(project=PROJECT, firewall=name, firewall_resource=compute_v1.Firewall(disabled=True))
    op.result(timeout=120)
    return "rule disabled (kept for forensics)"


def project_revoke(name: str, f: Finding) -> str:
    client = resourcemanager_v3.ProjectsClient()
    resource = f"projects/{PROJECT}"
    policy = client.get_iam_policy(request=iam_policy_pb2.GetIamPolicyRequest(resource=resource))
    revoke = f.details.get("revoke", {})
    removed, kept = [], []
    for binding in policy.bindings:  # protobuf repeated fields: rebuild, no slice assignment
        bad = set(revoke.get(binding.role, []))
        removed += [f"{m}:{binding.role}" for m in binding.members if m in bad]
        members = [m for m in binding.members if m not in bad]
        if members:
            nb = policy_pb2.Binding(role=binding.role, members=members)
            if binding.HasField("condition"):
                nb.condition.CopyFrom(binding.condition)
            kept.append(nb)
    if not removed:
        raise AlreadyCompliant("binding already gone from the live policy")
    del policy.bindings[:]
    policy.bindings.extend(kept)
    client.set_iam_policy(request=iam_policy_pb2.SetIamPolicyRequest(resource=resource, policy=policy))
    return "revoked " + ", ".join(removed)


REMEDIATIONS = {"bucket_make_private": bucket_make_private, "firewall_disable": firewall_disable, "project_revoke": project_revoke}
TRANSIENT = ("is not ready", "resourceNotReady", "etag", "Conflict", "409", "412", "Deadline", "503")


def remediate(f: Finding, attempts: int = 15, delay: float = 2.0) -> str:
    """The feed often fires while the offending create operation is still running ('resource is not ready'), and
    IAM writes race on etags: retry transient failures for ~30 s before giving up."""
    for i in range(attempts):
        try:
            return REMEDIATIONS[f.remediation](f.asset, f)
        except AlreadyCompliant:
            raise
        except Exception as exc:  # noqa: BLE001
            if i + 1 == attempts or not any(t in str(exc) for t in TRANSIENT):
                raise
            time.sleep(delay)
    raise RuntimeError("unreachable")


# ------------------------------------------------------------------ sinks
def _metric(kind: str, value, labels: dict) -> None:
    try:
        series = monitoring_v3.TimeSeries()
        series.metric.type = f"custom.googleapis.com/{kind}"
        for k, v in labels.items():
            series.metric.labels[k] = str(v)
        series.resource.type = "global"
        series.resource.labels["project_id"] = PROJECT
        now = time.time()
        point = monitoring_v3.Point({"interval": {"end_time": {"seconds": int(now)}},
                                     "value": {"int64_value": int(value)} if isinstance(value, int) else {"double_value": float(value)}})
        series.points = [point]
        _mon.create_time_series(name=f"projects/{PROJECT}", time_series=[series])
    except GoogleAPICallError as exc:  # metrics must never break the control loop
        log.warning(json.dumps({"metric_error": str(exc)[:200]}))


def record(f: Finding, action: str, latency: float | None, note: str) -> None:
    row = {
        "ts": dt.datetime.now(dt.timezone.utc).isoformat(), "rule": f.rule, "severity": f.severity, "asset": f.asset,
        "asset_type": f.asset_type, "action": action, "latency_s": latency, "details": json.dumps({**f.details, "note": note}),
    }
    errors = _bq.insert_rows_json(f"{PROJECT}.{DATASET}.findings", [row])
    if errors:
        log.error(json.dumps({"bq_insert_errors": errors}))
    _metric("guardrails/violations", 1, {"rule": f.rule, "severity": f.severity, "action": action})
    if latency is not None and action == "remediated":
        _metric("guardrails/remediation_seconds", latency, {"rule": f.rule})
    log.info(json.dumps({"finding": row, "severity": f.severity}))


def _pubsub_payload() -> tuple[dict, dict]:
    envelope = request.get_json(silent=True) or {}
    m = envelope.get("message") or {}
    data = json.loads(base64.b64decode(m.get("data", "")).decode() or "{}") if m.get("data") else {}
    return data, m.get("attributes") or {}


def _window_start(msg: dict) -> float | None:
    ts = (msg.get("window") or {}).get("startTime")
    if not ts:
        return None
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


# ------------------------------------------------------------------ routes
@app.get("/health")  # not /healthz: Google's front end answers that path itself with a 404 before Cloud Run sees it
def health():
    return jsonify(ok=True, project=PROJECT, rules=["bucket_public", "firewall_open", "project_rogue_grant", "project_foreign_sa_grant", "sa_impersonation_grant", "budget_overrun"])


@app.post("/asset")
def asset():
    msg, _ = _pubsub_payload()
    findings = evaluate(msg, PROJECT, ALLOW)
    t_change = _window_start(msg)
    a = msg.get("asset") or {}
    log.info(json.dumps({"event": a.get("assetType", "?"), "asset": a.get("name", "?").split("/")[-1], "deleted": bool(msg.get("deleted")),
                         "content": "iamPolicy" if a.get("iamPolicy") else "resource" if a.get("resource") else "?", "findings": [f.rule for f in findings]}))
    for f in findings:
        if f.action == "remediate" and f.remediation in REMEDIATIONS:
            try:
                note = remediate(f)
                latency = (time.time() - t_change) if t_change else None
                record(f, "remediated", latency, note)
            except AlreadyCompliant as exc:
                record(f, "already_compliant", None, str(exc))
            except Exception as exc:  # noqa: BLE001  record the failure, ack the message (retrying will not help a 403)
                record(f, "remediation_failed", None, f"{type(exc).__name__}: {str(exc)[:300]}")
        else:
            record(f, "alerted", (time.time() - t_change) if t_change else None, "needs a human")
    return jsonify(findings=len(findings)), 204 if not findings else 200


@app.post("/budget")
def budget():
    msg, attrs = _pubsub_payload()
    exceeded = max(float(msg.get("alertThresholdExceeded") or 0), float(msg.get("forecastThresholdExceeded") or 0))
    basis = "forecast" if float(msg.get("forecastThresholdExceeded") or 0) >= float(msg.get("alertThresholdExceeded") or 0) else "actual"
    details = {"budget": msg.get("budgetDisplayName"), "cost": msg.get("costAmount"), "budgetAmount": msg.get("budgetAmount"),
               "currency": msg.get("currencyCode"), "threshold": exceeded, "basis": basis, "simulated": attrs.get("simulated", "false")}
    if exceeded < 1.0:
        record(Finding("budget_threshold", "INFO", PROJECT, "billing.budget", "alert", "", details), "alerted", None, f"{int(exceeded * 100)}% of budget")
        return jsonify(stopped=0), 200
    stopped = []
    client = compute_v1.InstancesClient()
    for zone, scoped in client.aggregated_list(project=PROJECT):
        for inst in scoped.instances or []:
            if inst.status == "RUNNING" and (inst.labels or {}).get("env") == "sandbox":
                client.stop(project=PROJECT, zone=zone.split("/")[-1], instance=inst.name).result(timeout=180)
                stopped.append(inst.name)
    record(Finding("budget_overrun", "HIGH", PROJECT, "billing.budget", "remediate", "", {**details, "stopped": stopped}),
           "remediated", None, f"stopped {len(stopped)} sandbox VM(s): {', '.join(stopped) or 'none running'}")
    return jsonify(stopped=stopped), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
