"""Approximate on-demand list prices, us-central1, USD (Compute Engine pricing page, late 2026). Good enough to rank
waste and to say "this costs about X a month"; the Cloud Billing Catalog API could replace this table (it needs SKU
mapping per family/region, out of scope here). Monthly = hourly x 730."""

HOURLY_VM = {
    "e2-micro": 0.008376, "e2-small": 0.016751, "e2-medium": 0.033503,
    "e2-standard-2": 0.067006, "e2-standard-4": 0.134012, "e2-standard-8": 0.268024,
    "n1-standard-1": 0.0475, "n1-standard-2": 0.095, "n1-standard-4": 0.19,
    "n2-standard-2": 0.097118, "n2-standard-4": 0.194236, "n2d-standard-2": 0.084492,
    "c3-standard-4": 0.20904, "t2d-standard-2": 0.084492,
}
GB_MONTH_DISK = {"pd-standard": 0.04, "pd-balanced": 0.10, "pd-ssd": 0.17, "pd-extreme": 0.125, "hyperdisk-balanced": 0.08}
GB_MONTH_SNAPSHOT = 0.026
GB_MONTH_BUCKET_STANDARD = 0.020
HOURLY_UNUSED_ADDRESS = 0.010   # a reserved external IP that nothing uses
HOURLY_USED_ADDRESS = 0.005     # external IP attached to a running VM (charged since 2024)
HOURS = 730


def vm_month(machine_type: str) -> float:
    return HOURLY_VM.get(machine_type, 0.10) * HOURS


def disk_month(disk_type: str, size_gb: float) -> float:
    return GB_MONTH_DISK.get(disk_type, 0.10) * size_gb
