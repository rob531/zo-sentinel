"""Logic for reporting advisory alias overlap."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Set, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


def _parse_aliases(value: Any) -> List[Any]:
    """Parse the aliases JSON value into a list without changing its contents."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, (str, bytes, bytearray)):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return []
        return list(parsed) if isinstance(parsed, (list, tuple)) else []
    return []


def _normalise_alias(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalised = value.strip().casefold()
    return normalised or None


def _advisory_aliases(
    rows: Iterable[Tuple[Any, ...]],
) -> Tuple[
    int,
    int,
    int,
    Dict[str, Set[Any]],
    Dict[str, Set[str]],
]:
    total_advisories = 0
    advisories_without_aliases = 0
    multi_alias_advisories = 0
    total_alias_occurrences = 0
    alias_advisories: Dict[str, Set[Any]] = defaultdict(set)
    alias_feeds: Dict[str, Set[str]] = defaultdict(set)

    for advisory_id, feed, _severity, aliases, *_rest in rows:
        total_advisories += 1
        parsed_aliases = _parse_aliases(aliases)
        advisory_aliases = {
            alias
            for alias in (_normalise_alias(item) for item in parsed_aliases)
            if alias is not None
        }

        if not advisory_aliases:
            advisories_without_aliases += 1
            continue

        if len(advisory_aliases) > 1:
            multi_alias_advisories += 1

        for alias in advisory_aliases:
            total_alias_occurrences += 1
            alias_advisories[alias].add(advisory_id)
            if feed is not None:
                alias_feeds[alias].add(str(feed))

    return (
        total_advisories,
        advisories_without_aliases,
        multi_alias_advisories,
        total_alias_occurrences,
        alias_advisories,
        alias_feeds,
    )


def build_alias_overlap_report(db: Session, min_occurrences: int = 1) -> Dict[str, Any]:
    """Build the alias-overlap report from the real advisory table."""
    if isinstance(min_occurrences, bool) or not isinstance(min_occurrences, int):
        raise ValueError("min_occurrences must be an integer")
    if min_occurrences < 1:
        raise ValueError("min_occurrences must be at least 1")

    rows = db.execute(
        select(
            VulnAdvisory.id,
            VulnAdvisory.feed,
            VulnAdvisory.severity,
            VulnAdvisory.aliases,
            VulnAdvisory.affected_ranges,
            VulnAdvisory.ecosystem,
            VulnAdvisory.package,
            VulnAdvisory.published_at,
        ).order_by(VulnAdvisory.id)
    ).all()

    (
        total_advisories,
        advisories_without_aliases,
        multi_alias_advisories,
        total_alias_occurrences,
        alias_advisories,
        alias_feeds,
    ) = _advisory_aliases(rows)

    qualifying_aliases = {
        alias: advisory_ids
        for alias, advisory_ids in alias_advisories.items()
        if len(advisory_ids) >= min_occurrences
    }

    occurrence_groups: Dict[int, int] = defaultdict(int)
    for advisory_ids in qualifying_aliases.values():
        occurrence_groups[len(advisory_ids)] += 1

    shared_alias_counts = [
        {
            "occurrences": 1,
            "alias_count": occurrence_groups.get(1, 0),
        },
        {
            "occurrences": 2,
            "alias_count": occurrence_groups.get(2, 0),
        },
        {
            "occurrences": 3,
            "alias_count": sum(
                count
                for occurrences, count in occurrence_groups.items()
                if occurrences >= 3
            ),
        },
    ]
    shared_alias_counts = [
        entry for entry in shared_alias_counts if entry["alias_count"] > 0
    ]

    top_shared_aliases = [
        {
            "alias": alias,
            "advisory_count": len(advisory_ids),
            "feeds": sorted(alias_feeds.get(alias, set())),
        }
        for alias, advisory_ids in sorted(
            qualifying_aliases.items(),
            key=lambda item: (-len(item[1]), item[0]),
        )[:20]
    ]

    return {
        "total_advisories": total_advisories,
        "advisories_without_aliases": advisories_without_aliases,
        "multi_alias_advisories": multi_alias_advisories,
        "total_alias_occurrences": total_alias_occurrences,
        "distinct_aliases": len(qualifying_aliases),
        "shared_alias_counts": shared_alias_counts,
        "top_shared_aliases": top_shared_aliases,
    }


def compute_alias_overlap_report(db: Session, min_occurrences: int = 1) -> Dict[str, Any]:
    """Compatibility name for callers using the computation terminology."""
    return build_alias_overlap_report(db, min_occurrences)


def get_alias_overlap_report(db: Session, min_occurrences: int = 1) -> Dict[str, Any]:
    """Compatibility name for callers using a getter-style API."""
    return build_alias_overlap_report(db, min_occurrences)