"""finops-scan: inventory the project, price the waste, write the ledger, and (JANITOR=1) delete what has expired.

Categories
  unattached_disk          a persistent disk no VM uses                       -> est = disk price
  stopped_vm_disks         a TERMINATED VM still pays for its disks           -> est = its disks
  idle_address             a reserved external IP nothing uses                -> $0.01/h
  unlabelled_vm            a VM without cost-center / owner labels            -> est = 0, attribution gap
  old_snapshot             snapshot older than 30 days                        -> est = snapshot price
  bucket_no_lifecycle      a bucket without any lifecycle rule                -> est = 0, hygiene
  sandbox_expired          env=sandbox with a ttl label in the past (format YYYY-MM-DDtHH-MM, UTC)  -> the janitor deletes it

The scheduled run reports only. drills/waste.sh runs it twice: report, then JANITOR=1.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
import uuid

from google.api_core.exceptions import GoogleAPICallError
from google.cloud import bigquery, compute_v1, monitoring_v3, storage

import prices

PROJECT = os.environ["PROJECT_ID"]
DATASET = os.environ.get("DATASET", "posture")
JANITOR = os.environ.get("JANITOR", "0") == "1"
NOW = dt.datetime.now(dt.timezone.utc)
SCAN_ID = NOW.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
TTL_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})t(\d{2})-(\d{2})$")

rows: list[dict] = []


def _loc(url: str) -> str:
    return url.rstrip("/").split("/")[-1] if url else ""


def ttl_expired(labels: dict) -> bool:
    v = (labels or {}).get("ttl", "")
    if v == "expired":
        return True
    m = TTL_RE.match(v)
    if not m:
        return False
    y, mo, d, h, mi = (int(x) for x in m.groups())
    return dt.datetime(y, mo, d, h, mi, tzinfo=dt.timezone.utc) < NOW


def flag(category: str, resource: str, location: str, est: float, labels: dict | None = None, action: str = "report") -> dict:
    row = {"ts": NOW.isoformat(), "scan_id": SCAN_ID, "category": category, "resource": resource, "location": location,
           "est_usd_month": round(est, 2), "action": action, "labels": json.dumps(labels or {}, sort_keys=True)}
    rows.append(row)
    return row


# ------------------------------------------------------------------ inventory
def scan_compute() -> None:
    inst_client, disk_client, addr_client, snap_client = compute_v1.InstancesClient(), compute_v1.DisksClient(), compute_v1.AddressesClient(), compute_v1.SnapshotsClient()
    disks_by_url: dict[str, compute_v1.Disk] = {}
    for zone, scoped in disk_client.aggregated_list(project=PROJECT):
        for d in scoped.disks or []:
            disks_by_url[d.self_link] = d
            z = _loc(zone)
            if not d.users:
                exp = (d.labels or {}).get("env") == "sandbox" and ttl_expired(d.labels)
                r = flag("sandbox_expired" if exp else "unattached_disk", f"disk/{d.name}", z, prices.disk_month(_loc(d.type_), d.size_gb), dict(d.labels))
                if exp and JANITOR:
                    disk_client.delete(project=PROJECT, zone=z, disk=d.name).result(timeout=180)
                    r["action"] = "deleted"
    for zone, scoped in inst_client.aggregated_list(project=PROJECT):
        for i in scoped.instances or []:
            z = _loc(zone)
            labels = dict(i.labels or {})
            mtype = _loc(i.machine_type)
            disk_cost = sum(prices.disk_month(_loc(disks_by_url[a.source].type_), disks_by_url[a.source].size_gb) for a in i.disks if a.source in disks_by_url)
            if labels.get("env") == "sandbox" and ttl_expired(labels):
                est = (prices.vm_month(mtype) if i.status == "RUNNING" else 0) + disk_cost
                r = flag("sandbox_expired", f"instance/{i.name}", z, est, labels)
                if JANITOR:
                    inst_client.delete(project=PROJECT, zone=z, instance=i.name).result(timeout=300)
                    r["action"] = "deleted"
                continue
            if i.status == "TERMINATED":
                flag("stopped_vm_disks", f"instance/{i.name}", z, disk_cost, labels)
            if "cost-center" not in labels or "owner" not in labels:
                flag("unlabelled_vm", f"instance/{i.name}", z, 0.0, labels)
    for region, scoped in addr_client.aggregated_list(project=PROJECT):
        for a in scoped.addresses or []:
            if a.status == "RESERVED" and a.address_type != "INTERNAL":
                exp = (a.labels or {}).get("env") == "sandbox" and ttl_expired(a.labels)
                r = flag("sandbox_expired" if exp else "idle_address", f"address/{a.name}", _loc(region), prices.HOURLY_UNUSED_ADDRESS * prices.HOURS, dict(a.labels))
                if exp and JANITOR:
                    addr_client.delete(project=PROJECT, region=_loc(region), address=a.name).result(timeout=120)
                    r["action"] = "deleted"
    for s in snap_client.list(project=PROJECT):
        created = dt.datetime.fromisoformat(s.creation_timestamp)
        if (NOW - created).days > 30:
            flag("old_snapshot", f"snapshot/{s.name}", "global", prices.GB_MONTH_SNAPSHOT * s.storage_bytes / 2**30, dict(s.labels or {}))


def scan_storage() -> None:
    for b in storage.Client(project=PROJECT).list_buckets():
        if not list(b.lifecycle_rules):
            flag("bucket_no_lifecycle", f"bucket/{b.name}", b.location.lower(), 0.0, dict(b.labels or {}))


# ------------------------------------------------------------------ sinks
def write_metrics(by_cat: dict[str, tuple[int, float]]) -> None:
    client = monitoring_v3.MetricServiceClient()
    series = []
    now = int(time.time())
    total = sum(v[1] for v in by_cat.values())
    for cat, (n, usd) in list(by_cat.items()) + [("total", (sum(v[0] for v in by_cat.values()), total))]:
        for kind, val in (("finops/waste_usd_month", float(usd)), ("finops/resources_flagged", int(n))):
            ts = monitoring_v3.TimeSeries()
            ts.metric.type = f"custom.googleapis.com/{kind}"
            ts.metric.labels["category"] = cat
            ts.resource.type = "global"
            ts.resource.labels["project_id"] = PROJECT
            value = {"double_value": val} if isinstance(val, float) else {"int64_value": val}
            ts.points = [monitoring_v3.Point({"interval": {"end_time": {"seconds": now}}, "value": value})]
            series.append(ts)
    try:
        for i in range(0, len(series), 50):
            client.create_time_series(name=f"projects/{PROJECT}", time_series=series[i:i + 50])
    except GoogleAPICallError as exc:
        print("metric write failed:", str(exc)[:200])


def main() -> None:
    print(f"finops-scan {SCAN_ID} project={PROJECT} janitor={'ON' if JANITOR else 'off'}")
    scan_compute()
    scan_storage()
    by_cat: dict[str, tuple[int, float]] = {}
    for r in rows:
        n, usd = by_cat.get(r["category"], (0, 0.0))
        by_cat[r["category"]] = (n + 1, usd + r["est_usd_month"])
    if rows:
        errors = bigquery.Client(project=PROJECT).insert_rows_json(f"{PROJECT}.{DATASET}.waste", rows)
        if errors:
            print("bq insert errors:", errors)
    write_metrics(by_cat)
    print(f"{'category':<20} {'resource':<34} {'location':<14} {'USD/month':>10}  action")
    for r in sorted(rows, key=lambda x: -x["est_usd_month"]):
        print(f"{r['category']:<20} {r['resource']:<34} {r['location']:<14} {r['est_usd_month']:>10.2f}  {r['action']}")
    total = sum(r["est_usd_month"] for r in rows)
    print(f"{len(rows)} resources flagged; estimated waste US${total:.2f}/month" + (f"; deleted {sum(1 for r in rows if r['action'] == 'deleted')}" if JANITOR else ""))


if __name__ == "__main__":
    main()
