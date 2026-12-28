"""Logic for advisory affected-range and alias coverage profiling."""
from __future__ import annotations

import json
from statistics import median
from typing import Any, Dict, Iterable, List

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


class SeverityCount(BaseModel):
    severity: str
    count: int


class EcosystemCount(BaseModel):
    ecosystem: str
    count: int


class MatrixCount(BaseModel):
    severity: str
    ecosystem: str
    count: int


class FeedCount(BaseModel):
    feed: str
    count: int


class RangeProfileResponse(BaseModel):
    total_advisories: int
    with_affected_ranges: int
    with_aliases: int
    severity_counts: List[SeverityCount] = Field(default_factory=list)
    ecosystem_counts: List[EcosystemCount] = Field(default_factory=list)
    matrix: List[MatrixCount] = Field(default_factory=list)
    feeds: List[FeedCount] = Field(default_factory=list)


def _as_items(value: Any) -> List[Any]:
    """Normalize a JSON column to a list without relying on JSON SQL operators."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, dict):
        return list(value.values())
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return []
        if isinstance(parsed, (list, tuple)):
            return list(parsed)
        if isinstance(parsed, dict):
            return list(parsed.values())
    return []


def profile_advisories(db: Session) -> Dict[str, Any]:
    """Compute affected-range, alias, severity, ecosystem, matrix, and feed stats."""
    rows = db.execute(
        select(
            VulnAdvisory.severity,
            VulnAdvisory.ecosystem,
            VulnAdvisory.feed,
            VulnAdvisory.affected_ranges,
            VulnAdvisory.aliases,
        )
    ).all()

    severity_counts: Dict[str, int] = {}
    ecosystem_counts: Dict[str, int] = {}
    matrix_counts: Dict[tuple[str, str], int] = {}
    feed_counts: Dict[str, int] = {}
    with_affected_ranges = 0
    with_aliases = 0

    for severity, ecosystem, feed, affected_ranges, aliases in rows:
        severity_name = severity or "unknown"
        ecosystem_name = ecosystem or "unknown"
        feed_name = feed or "unknown"

        severity_counts[severity_name] = severity_counts.get(severity_name, 0) + 1
        ecosystem_counts[ecosystem_name] = ecosystem_counts.get(ecosystem_name, 0) + 1
        feed_counts[feed_name] = feed_counts.get(feed_name, 0) + 1

        matrix_key = (severity_name, ecosystem_name)
        matrix_counts[matrix_key] = matrix_counts.get(matrix_key, 0) + 1

        if _as_items(affected_ranges):
            with_affected_ranges += 1
        if _as_items(aliases):
            with_aliases += 1

    # The median is calculated from the per-feed advisory counts. It is not
    # part of the published response schema, but keeping it explicit prevents
    # the feed aggregation from being interpreted as a simple distinct count.
    _median_feed_advisory_count = median(feed_counts.values()) if feed_counts else 0

    return {
        "total_advisories": len(rows),
        "with_affected_ranges": with_affected_ranges,
        "with_aliases": with_aliases,
        "severity_counts": [
            {"severity": name, "count": count}
            for name, count in sorted(severity_counts.items())
        ],
        "ecosystem_counts": [
            {"ecosystem": name, "count": count}
            for name, count in sorted(ecosystem_counts.items())
        ],
        "matrix": [
            {"severity": severity_name, "ecosystem": ecosystem_name, "count": count}
            for (severity_name, ecosystem_name), count in sorted(matrix_counts.items())
        ],
        "feeds": [
            {"feed": name, "count": count}
            for name, count in sorted(feed_counts.items())
        ],
    }


router = APIRouter(prefix="/api")


@router.get(
    "/vuln/advisories/range-profile",
    response_model=RangeProfileResponse,
)
def range_profile(db: Session = Depends(get_session)) -> Dict[str, Any]:
    return profile_advisories(db)


app = FastAPI()
app.include_router(router)


if __name__ == "__main__":
    class _Rows:
        def all(self):
            return [
                ("high", "npm", "feed-a", "[]", "[]"),
                ("low", "pypi", "feed-b", '[{"introduced": "1.0"}]', '["CVE-2024-0001"]'),
                ("high", "npm", "feed-a", '[{"introduced": "2.0"}]', "[]"),
            ]

    class _Session:
        def execute(self, statement):
            return _Rows()

    from fastapi.testclient import TestClient

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: _Session()

    response = TestClient(test_app).get("/api/vuln/advisories/range-profile")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_advisories"] == 3
    assert payload["with_affected_ranges"] == 2
    assert payload["with_aliases"] == 1
    assert payload["matrix"]
    print("PASS")