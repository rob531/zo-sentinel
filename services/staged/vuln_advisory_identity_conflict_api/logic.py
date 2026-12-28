"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real advisory and link tables through the application SQLAlchemy
session.  Identity arrays are normalized in Python so the query remains
portable across the application database and the contract's SQLite database.
"""
from __future__ import annotations

import json
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import VulnAdvisory, VulnLink


def _array_values(value: Any) -> List[str]:
    """Return string identity values from a JSON array-like value."""
    if value is None:
        return []
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            decoded = [value]
        value = decoded
    if not isinstance(value, (list, tuple, set)):
        return []
    result: List[str] = []
    for item in value:
        if isinstance(item, str):
            text = item.strip()
        elif isinstance(item, dict):
            text = item.get("identity") or item.get("value") or ""
            text = str(text).strip()
        else:
            text = ""
        if text:
            result.append(text)
    return result


def _confidence(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def find_identity_conflicts(
    db: Session, limit: int = 50, min_occurrences: int = 2
) -> List[Dict[str, Any]]:
    """Find identities attached to multiple distinct advisories.

    Both ``aliases`` and ``identities`` are treated as identity sources.  A
    conflicting identity is returned with its distinct advisory ids, advisory
    summaries, severities, feeds, and link information.
    """
    limit = max(0, int(limit))
    min_occurrences = max(1, int(min_occurrences))

    advisories = db.execute(select(VulnAdvisory)).scalars().all()
    links = db.execute(select(VulnLink)).scalars().all()

    advisory_by_id = {advisory.id: advisory for advisory in advisories}
    identities: Dict[str, Set[int]] = defaultdict(set)
    for advisory in advisories:
        values = set(_array_values(advisory.aliases)) | set(
            _array_values(advisory.identities)
        )
        for identity in values:
            identities[identity].add(advisory.id)

    links_by_advisory: Dict[int, List[VulnLink]] = defaultdict(list)
    for link in links:
        links_by_advisory[link.advisory_id].append(link)

    conflicts: List[Dict[str, Any]] = []
    for identity, advisory_ids in identities.items():
        if len(advisory_ids) < min_occurrences:
            continue

        ordered_ids = sorted(advisory_ids)
        selected = [advisory_by_id[advisory_id] for advisory_id in ordered_ids]
        severity_values = sorted(
            {
                str(advisory.severity)
                for advisory in selected
                if advisory.severity is not None and str(advisory.severity)
            }
        )
        feeds = sorted(
            {
                str(advisory.feed)
                for advisory in selected
                if advisory.feed is not None and str(advisory.feed)
            }
        )

        matching_links = [
            link
            for advisory_id in ordered_ids
            for link in links_by_advisory.get(advisory_id, [])
        ]
        linked_servers = sorted(
            {
                str(link.server_id)
                for link in matching_links
                if link.server_id is not None
            }
        )
        max_match_confidence = max(
            (_confidence(link.match_confidence) for link in matching_links),
            default=0.0,
        )

        conflicts.append(
            {
                "identity": identity,
                "advisory_ids": ordered_ids,
                "advisories": [
                    {
                        "id": advisory.id,
                        "feed": advisory.feed,
                        "summary": advisory.summary,
                        "severity": advisory.severity,
                        "ecosystem": advisory.ecosystem,
                        "package": advisory.package,
                    }
                    for advisory in selected
                ],
                "severity_values": severity_values,
                "feeds": feeds,
                "linked_servers": linked_servers,
                "max_match_confidence": max_match_confidence,
            }
        )

    conflicts.sort(key=lambda item: item["identity"])
    return conflicts[:limit]