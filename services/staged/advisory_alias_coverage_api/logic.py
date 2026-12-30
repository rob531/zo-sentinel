"""logic.py -- advisory alias coverage computation over the real vuln_advisories table.

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub model. Pure functions over a Session so the router stays
thin and the contract can exercise this directly.

JSON columns (aliases, identities) are treated as absent when NULL, an empty
list, or an empty/blank string; a JSON-encoded string is decoded first.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


def _has_values(raw: Any, _depth: int = 0) -> bool:
    """True when a JSON column carries at least one meaningful value."""
    if raw is None:
        return False
    if _depth > 4:
        return True
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return False
        try:
            parsed = json.loads(text)
        except (ValueError, TypeError):
            return True
        if parsed is raw:
            return True
        return _has_values(parsed, _depth + 1)
    if isinstance(raw, (list, tuple, set)):
        for item in raw:
            if item is None:
                continue
            if isinstance(item, str) and not item.strip():
                continue
            return True
        return False
    if isinstance(raw, dict):
        return len(raw) > 0
    return True


def alias_coverage(db: Session) -> Dict[str, Any]:
    """Alias/identity coverage across advisories plus a per-feed breakdown."""
    rows = db.execute(
        select(VulnAdvisory.feed, VulnAdvisory.aliases, VulnAdvisory.identities)
    ).all()

    total = 0
    with_aliases = 0
    with_identities = 0
    per_feed: Dict[str, List[int]] = {}

    for feed, aliases, identities in rows:
        total += 1
        feed_name = feed if feed else "unknown"
        bucket = per_feed.setdefault(feed_name, [0, 0])
        bucket[0] += 1
        if _has_values(aliases):
            with_aliases += 1
            bucket[1] += 1
        if _has_values(identities):
            with_identities += 1

    feeds: List[Dict[str, Any]] = [
        {"feed": name, "total": counts[0], "with_aliases": counts[1]}
        for name, counts in sorted(per_feed.items())
    ]

    coverage_ratio = (with_aliases / total) if total else 0.0

    return {
        "total": int(total),
        "with_aliases": int(with_aliases),
        "with_identities": int(with_identities),
        "coverage_ratio": float(coverage_ratio),
        "feeds": feeds,
    }


compute_alias_coverage = alias_coverage
get_alias_coverage = alias_coverage


def _self_test() -> None:
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import JSON, Column, MetaData, Table, create_engine
    from sqlalchemy.dialects import postgresql
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    try:
        VulnAdvisory.__table__.create(engine, checkfirst=True)
    except Exception:
        metadata = MetaData()
        columns = []
        for col in VulnAdvisory.__table__.columns:
            col_type = col.type
            if isinstance(col_type, (postgresql.JSONB, postgresql.ARRAY)):
                col_type = JSON()
            columns.append(
                Column(
                    col.name,
                    col_type,
                    nullable=col.nullable,
                    primary_key=col.primary_key,
                )
            )
        Table(VulnAdvisory.__tablename__, metadata, *columns).create(
            engine, checkfirst=True
        )

    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()

    rows = [
        dict(
            feed="feed-alpha",
            source_url="https://example.invalid/alpha",
            summary="alpha advisory",
            severity="high",
            ecosystem="npm",
            package="alpha-pkg",
            aliases=["CVE-1"],
            identities=[{"kind": "ghsa", "value": "GHSA-1"}],
        ),
        dict(
            feed="feed-beta",
            source_url="https://example.invalid/beta",
            summary="beta advisory",
            severity="medium",
            ecosystem="pypi",
            package="beta-pkg",
            aliases=[],
            identities=[],
        ),
        dict(
            feed="feed-gamma",
            source_url="https://example.invalid/gamma",
            summary="gamma advisory",
            severity="low",
            ecosystem="go",
            package="gamma-pkg",
            aliases=None,
            identities=None,
        ),
    ]

    for index, payload in enumerate(rows, start=1):
        try:
            session.add(VulnAdvisory(**payload))
            session.commit()
        except Exception:
            session.rollback()
            payload = dict(payload)
            payload["id"] = index
            session.add(VulnAdvisory(**payload))
            session.commit()

    def _override():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()

    @app.get("/api/advisories/alias-coverage")
    def _route(db: Session = Depends(get_session)):
        return alias_coverage(db)

    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/advisories/alias-coverage")
    assert response.status_code == 200, response.status_code
    body = response.json()
    assert body["total"] == 3, body
    assert body["with_aliases"] == 1, body
    assert abs(body["coverage_ratio"] - (1 / 3)) < 1e-6, body
    assert body["with_identities"] == 1, body
    assert len(body["feeds"]) == 3, body

    session.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()