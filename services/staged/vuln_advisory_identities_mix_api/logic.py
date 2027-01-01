"""Logic for vulnerability advisory identity-shape aggregation."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


BUCKETS = ("empty", "object-with-cve", "object-with-ghsa", "other")


def _decoded_identity(raw: Any) -> Any:
    if isinstance(raw, str):
        value = raw.strip()
        if not value:
            return None
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return raw
    return raw


def normalise_identities(raw: Any) -> str:
    """Return the advisory identity shape bucket for a JSON value."""
    value = _decoded_identity(raw)
    if value is None:
        return "empty"
    if isinstance(value, (dict, list, tuple, set, str)):
        if len(value) == 0:
            return "empty"
    if isinstance(value, dict):
        keys = {str(key).strip().lower() for key in value.keys()}
        if any("cve" in key for key in keys):
            return "object-with-cve"
        if any("ghsa" in key for key in keys):
            return "object-with-ghsa"
    return "other"


def summarise(rows: List[dict]) -> Dict[str, Any]:
    """Summarise advisory identity shapes and retain a small ID sample."""
    counts: Dict[str, int] = {}
    samples: Dict[str, List[str]] = {}

    for row in rows:
        bucket = normalise_identities(row.get("identities"))
        counts[bucket] = counts.get(bucket, 0) + 1
        samples.setdefault(bucket, [])
        identifier = row.get("id")
        if identifier is not None and len(samples[bucket]) < 5:
            samples[bucket].append(str(identifier))

    ordered_buckets = [bucket for bucket in BUCKETS if bucket in counts]
    ordered_buckets.extend(
        bucket for bucket in sorted(counts) if bucket not in ordered_buckets
    )

    return {
        "scanned": len(rows),
        "buckets": [
            {
                "bucket": bucket,
                "count": counts[bucket],
                "sample_ids": samples[bucket],
            }
            for bucket in ordered_buckets
        ],
        "total": len(rows),
        "empty_bucket_count": counts.get("empty", 0),
    }


def fetch_rows(
    db: Session,
    feed: Optional[str] = None,
    limit: int = 2000,
) -> List[dict]:
    """Fetch advisory IDs and identities from the real application model."""
    statement = select(VulnAdvisory.id, VulnAdvisory.identities)
    if feed:
        statement = statement.where(VulnAdvisory.feed == feed)
    statement = statement.order_by(VulnAdvisory.id).limit(max(0, int(limit)))

    return [
        {"id": identifier, "identities": identities}
        for identifier, identities in db.execute(statement).all()
    ]


if __name__ == "__main__":
    test_rows = [
        {"id": "empty-advisory", "identities": None},
        {
            "id": "cve-advisory",
            "identities": {"cve": ["CVE-2024-0001"]},
        },
    ]
    result = summarise(test_rows)
    assert result["total"] == 2
    assert len({bucket["bucket"] for bucket in result["buckets"]}) >= 2
    assert result["empty_bucket_count"] == 1
    print("PASS")