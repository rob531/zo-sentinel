"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


def _unknown(value: Any) -> str:
    return value if value not in (None, "") else "unknown"


def advisory_mix_report(
    db: Session,
    severity: Optional[str] = None,
    ecosystem: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """Return severity/ecosystem counts and filtered advisory summaries."""
    total = int(db.execute(select(func.count()).select_from(VulnAdvisory)).scalar() or 0)

    severity_rows = db.execute(
        select(VulnAdvisory.severity, func.count())
        .group_by(VulnAdvisory.severity)
        .order_by(VulnAdvisory.severity)
    ).all()
    by_severity: List[Dict[str, Any]] = [
        {"severity": _unknown(value), "count": int(count)}
        for value, count in severity_rows
    ]

    ecosystem_rows = db.execute(
        select(VulnAdvisory.ecosystem, func.count())
        .group_by(VulnAdvisory.ecosystem)
        .order_by(VulnAdvisory.ecosystem)
    ).all()
    by_ecosystem: List[Dict[str, Any]] = [
        {"ecosystem": _unknown(value), "count": int(count)}
        for value, count in ecosystem_rows
    ]

    latest_published_at = db.execute(
        select(func.max(VulnAdvisory.published_at))
    ).scalar()
    latest_fetched_at = db.execute(
        select(func.max(VulnAdvisory.fetched_at))
    ).scalar()

    filters = []
    if severity is not None:
        filters.append(VulnAdvisory.severity == severity)
    if ecosystem is not None:
        filters.append(VulnAdvisory.ecosystem == ecosystem)

    statement = select(
        VulnAdvisory.id,
        VulnAdvisory.feed,
        VulnAdvisory.severity,
        VulnAdvisory.ecosystem,
        VulnAdvisory.package,
        VulnAdvisory.summary,
        VulnAdvisory.source_url,
        VulnAdvisory.published_at,
    )
    if filters:
        statement = statement.where(*filters)
    statement = statement.order_by(
        VulnAdvisory.published_at.desc(), VulnAdvisory.id.desc()
    ).limit(max(0, int(limit)))

    rows = db.execute(statement).all()
    advisories: List[Dict[str, Any]] = []
    for row in rows:
        summary = row.summary
        if summary is not None and len(summary) > 300:
            summary = summary[:300]
        advisories.append(
            {
                "id": row.id,
                "feed": row.feed,
                "severity": row.severity,
                "ecosystem": row.ecosystem,
                "package": row.package,
                "summary": summary,
                "source_url": row.source_url,
                "published_at": row.published_at,
            }
        )

    return {
        "generated_at": datetime.now(timezone.utc),
        "total": total,
        "by_severity": by_severity,
        "by_ecosystem": by_ecosystem,
        "latest_published_at": latest_published_at,
        "latest_fetched_at": latest_fetched_at,
        "advisories": advisories,
    }


def get_advisory_mix(
    db: Session,
    severity: Optional[str] = None,
    ecosystem: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """Compatibility name for the advisory mix report."""
    return advisory_mix_report(db, severity, ecosystem, limit)


def build_advisory_mix(
    db: Session,
    severity: Optional[str] = None,
    ecosystem: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """Compatibility name for the advisory mix report."""
    return advisory_mix_report(db, severity, ecosystem, limit)


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import FastAPI, Query
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    seed = [
        VulnAdvisory(
            id=1,
            feed="feed-a",
            summary="Critical advisory one",
            severity="critical",
            ecosystem="npm",
            package="alpha",
            affected_ranges="<1.0.0",
            aliases="",
            source_url="https://example.test/1",
            published_at=now - timedelta(days=4),
            fetched_at=now - timedelta(days=3),
            identities="",
            content_hash="hash-1",
        ),
        VulnAdvisory(
            id=2,
            feed="feed-b",
            summary="Critical advisory two",
            severity="critical",
            ecosystem="pip",
            package="beta",
            affected_ranges="<2.0.0",
            aliases="",
            source_url="https://example.test/2",
            published_at=now - timedelta(days=3),
            fetched_at=now - timedelta(days=2),
            identities="",
            content_hash="hash-2",
        ),
        VulnAdvisory(
            id=3,
            feed="feed-c",
            summary="High advisory one",
            severity="high",
            ecosystem="npm",
            package="gamma",
            affected_ranges="<3.0.0",
            aliases="",
            source_url="https://example.test/3",
            published_at=now - timedelta(days=2),
            fetched_at=now - timedelta(days=1),
            identities="",
            content_hash="hash-3",
        ),
        VulnAdvisory(
            id=4,
            feed="feed-d",
            summary="High advisory two",
            severity="high",
            ecosystem="pip",
            package="delta",
            affected_ranges="<4.0.0",
            aliases="",
            source_url="https://example.test/4",
            published_at=now - timedelta(days=1),
            fetched_at=now,
            identities="",
            content_hash="hash-4",
        ),
    ]

    with SessionLocal() as session:
        session.add_all(seed)
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/vuln/advisory-mix")
    def advisory_mix_endpoint(
        severity: Optional[str] = Query(default=None),
        ecosystem: Optional[str] = Query(default=None),
        limit: int = Query(default=50),
    ):
        with SessionLocal() as session:
            return advisory_mix_report(session, severity, ecosystem, limit)

    client = TestClient(that_app)
    response = client.get(
        "/api/vuln/advisory-mix",
        params={"severity": "critical", "ecosystem": "npm", "limit": 50},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    assert len(payload["by_severity"]) == 2
    assert len(payload["by_ecosystem"]) == 2
    assert len(payload["advisories"]) == 1
    assert payload["advisories"][0]["severity"] == "critical"
    print("PASS")