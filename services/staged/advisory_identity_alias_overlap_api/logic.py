"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable
from typing import Any, Dict, List, Tuple

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


AliasOverlap = Dict[str, Any]


def _flatten_aliases(value: Any) -> List[str]:
    """Flatten the JSON representation used by the aliases column."""
    if value is None:
        return []

    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            decoded = json.loads(text)
        except (TypeError, ValueError, json.JSONDecodeError):
            return [text]
        return _flatten_aliases(decoded)

    if isinstance(value, (list, tuple)):
        aliases: List[str] = []
        for item in value:
            aliases.extend(_flatten_aliases(item))
        return aliases

    if isinstance(value, dict):
        return []

    text = str(value).strip()
    return [text] if text else []


def _compute_alias_overlap(rows: Iterable[Tuple[Any, Any]]) -> AliasOverlap:
    advisory_count = 0
    advisories_with_aliases = 0
    aliases_by_advisory: Dict[str, set[str]] = defaultdict(set)

    for advisory_id, raw_aliases in rows:
        advisory_count += 1
        advisory_key = str(advisory_id)
        aliases = _flatten_aliases(raw_aliases)
        if aliases:
            advisories_with_aliases += 1
        for alias in aliases:
            aliases_by_advisory[alias].add(advisory_key)

    shared = [
        {
            "alias": alias,
            "count": len(advisory_ids),
            "advisory_ids": sorted(advisory_ids),
        }
        for alias, advisory_ids in aliases_by_advisory.items()
        if len(advisory_ids) > 1
    ]
    shared.sort(key=lambda item: (-item["count"], item["alias"]))

    return {
        "advisory_count": int(advisory_count),
        "advisories_with_aliases": int(advisories_with_aliases),
        "distinct_alias_count": int(len(aliases_by_advisory)),
        "shared_aliases": shared[:50],
    }


def alias_overlap(db: Session) -> AliasOverlap:
    """Compute alias overlap across real vulnerability advisories."""
    rows = db.execute(select(VulnAdvisory.id, VulnAdvisory.aliases)).all()
    return _compute_alias_overlap(rows)


def alias_overlap_endpoint(db: Session = Depends(get_session)) -> AliasOverlap:
    """FastAPI dependency wrapper for the alias-overlap computation."""
    return alias_overlap(db)


compute_alias_overlap = alias_overlap
get_alias_overlap = alias_overlap
alias_overlap_metrics = alias_overlap


if __name__ == "__main__":
    test_result = _compute_alias_overlap(
        [
            (1, ["CVE-2024-0001"]),
            (2, ["CVE-2024-0001"]),
            (3, ["CVE-2024-0002"]),
        ]
    )
    assert test_result["advisory_count"] == 3
    assert test_result["advisories_with_aliases"] == 3
    assert test_result["distinct_alias_count"] == 2
    assert test_result["shared_aliases"][0]["alias"] == "CVE-2024-0001"
    assert len(test_result["shared_aliases"][0]["advisory_ids"]) == 2
    print("PASS")