from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date, datetime, timezone
from typing import Any

from fastapi import APIRouter

import app.db as app_db
from app.db import SessionLocal
from app.models import VulnAdvisory


_IMPORTED_SESSION_LOCAL = SessionLocal


def _session_factory() -> Any:
    if SessionLocal is not _IMPORTED_SESSION_LOCAL:
        return SessionLocal
    return app_db.SessionLocal


def _field(row: Any, name: str) -> Any:
    if isinstance(row, Mapping):
        return row.get(name)
    return getattr(row, name, None)


def _parse_aliases(raw: Any) -> list[str]:
    if raw is None:
        return []

    value = raw
    if isinstance(value, (str, bytes, bytearray)):
        try:
            value = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return []

    if not isinstance(value, list):
        return []

    aliases: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            continue
        alias = item.strip()
        if not alias or alias in seen:
            continue
        seen.add(alias)
        aliases.append(alias)
    return aliases


def _published_sort_key(value: Any) -> tuple[int, Any]:
    if value is None:
        return (0, 0.0)

    if isinstance(value, datetime):
        normalized = value
        if normalized.tzinfo is None:
            normalized = normalized.replace(tzinfo=timezone.utc)
        return (1, normalized.timestamp())

    if isinstance(value, date):
        normalized = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
        return (1, normalized.timestamp())

    if isinstance(value, str):
        candidate = value.strip()
        if not candidate:
            return (0, 0.0)
        try:
            normalized = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
            if normalized.tzinfo is None:
                normalized = normalized.replace(tzinfo=timezone.utc)
            return (1, normalized.timestamp())
        except ValueError:
            return (2, candidate)

    return (2, str(value))


def _format_published(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc).isoformat()
    return str(value)


def _identifier_sort_key(identifier: str) -> tuple[int, Any]:
    if identifier.isdigit():
        return (0, int(identifier))
    return (1, identifier)


def _build_collision_report(advisories: list[Any]) -> dict[str, Any]:
    groups: dict[str, dict[str, Any]] = {}
    total_advisories = 0
    unclaimed_advisory_count = 0

    for advisory in advisories:
        total_advisories += 1
        aliases = _parse_aliases(_field(advisory, "aliases"))
        if not aliases:
            unclaimed_advisory_count += 1
            continue

        advisory_id = str(_field(advisory, "id"))
        feed = _field(advisory, "feed")
        severity = _field(advisory, "severity")
        published_at = _field(advisory, "published_at")

        for alias in aliases:
            group = groups.setdefault(
                alias,
                {
                    "advisory_ids": set(),
                    "feeds": set(),
                    "severities": set(),
                    "published": [],
                },
            )
            group["advisory_ids"].add(advisory_id)
            group["feeds"].add("" if feed is None else str(feed))
            group["severities"].add("" if severity is None else str(severity))
            if published_at is not None:
                group["published"].append(published_at)

    collisions: list[dict[str, Any]] = []
    for alias, group in groups.items():
        advisory_ids = sorted(group["advisory_ids"], key=_identifier_sort_key)
        if len(advisory_ids) < 2:
            continue

        published_values = group["published"]
        if published_values:
            first_published = min(published_values, key=_published_sort_key)
            last_published = max(published_values, key=_published_sort_key)
        else:
            first_published = None
            last_published = None

        collisions.append(
            {
                "alias": alias,
                "advisory_count": len(advisory_ids),
                "advisory_ids": advisory_ids,
                "feeds": sorted(group["feeds"]),
                "severities": sorted(group["severities"]),
                "first_published_at": _format_published(first_published),
                "last_published_at": _format_published(last_published),
            }
        )

    collisions.sort(key=lambda row: (-row["advisory_count"], row["alias"]))

    return {
        "collisions": collisions,
        "total_advisories": total_advisories,
        "total_aliases": len(groups),
        "collision_count": len(collisions),
        "unclaimed_advisory_count": unclaimed_advisory_count,
    }


def collect_alias_collisions(db: Any | None = None) -> list[dict[str, Any]]:
    if db is None:
        session = _session_factory()()
        try:
            advisories = session.query(VulnAdvisory).all()
            return _build_collision_report(advisories)["collisions"]
        finally:
            session.close()

    advisories = db.query(VulnAdvisory).all()
    return _build_collision_report(advisories)["collisions"]


def get_advisory_alias_collisions(db: Any | None = None) -> dict[str, Any]:
    if db is None:
        session = _session_factory()()
        try:
            advisories = session.query(VulnAdvisory).all()
            return _build_collision_report(advisories)
        finally:
            session.close()

    advisories = db.query(VulnAdvisory).all()
    return _build_collision_report(advisories)


def build_service() -> APIRouter:
    router = APIRouter()

    @router.get("/vuln/advisory-alias-collisions")
    def advisory_alias_collisions() -> dict[str, Any]:
        return get_advisory_alias_collisions()

    return router


router = build_service()


if __name__ == "__main__":
    _test_advisories = [
        {
            "id": 1,
            "feed": "feed-a",
            "severity": "HIGH",
            "aliases": '["CVE-2024-0001"]',
            "published_at": "2024-01-01T00:00:00+00:00",
        },
        {
            "id": 2,
            "feed": "feed-b",
            "severity": "MEDIUM",
            "aliases": ["CVE-2024-0001"],
            "published_at": "2024-01-02T00:00:00+00:00",
        },
        {
            "id": 3,
            "feed": "feed-a",
            "severity": "LOW",
            "aliases": ["GHSA-test-unique"],
            "published_at": "2024-01-03T00:00:00+00:00",
        },
        {
            "id": 4,
            "feed": "feed-a",
            "severity": "LOW",
            "aliases": [],
            "published_at": "2024-01-04T00:00:00+00:00",
        },
    ]

    _test_report = _build_collision_report(_test_advisories)
    assert _test_report["total_advisories"] == 4
    assert _test_report["total_aliases"] == 2
    assert _test_report["collision_count"] == 1
    assert _test_report["unclaimed_advisory_count"] == 1
    assert _test_report["collisions"][0]["alias"] == "CVE-2024-0001"
    assert _test_report["collisions"][0]["advisory_count"] == 2
    assert _test_report["collisions"][0]["advisory_ids"] == ["1", "2"]
    print("PASS")