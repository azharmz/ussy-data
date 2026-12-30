"""Explicit active-universe exclusions, separate from source compliance labels."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from compliance import is_eligible

REGISTRY = Path(__file__).resolve().parents[1] / "config" / "active-universe-exclusions.json"


@lru_cache(maxsize=1)
def records() -> dict[str, dict]:
    payload = json.loads(REGISTRY.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1 or not isinstance(payload.get("records"), list):
        raise ValueError("Invalid active-universe exclusion registry")
    result = {}
    for row in payload["records"]:
        sid = str(row.get("security_id", "")).strip()
        if not sid or sid in result:
            raise ValueError("Missing or duplicate security_id in active-universe exclusions")
        if row.get("preserve_historical_data") is not True:
            raise ValueError(f"Historical preservation must be explicit for {sid}")
        result[sid] = row
    return result


def is_active_eligible(record: dict) -> bool:
    """Source-compliant and not explicitly excluded from active operations."""
    sid = str(record.get("security_id", "")).strip()
    return is_eligible(record) and bool(sid) and sid not in records()


def excluded_security_ids() -> set[str]:
    return set(records())
