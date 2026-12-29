"""Logic for vulnerability link freshness over the real application database."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink


def _date_bucket(value: Any) -> str:
    """Return a day bucket in ISO format for SQLite and PostgreSQL."""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def get_link_recency(db: Session, days: int = 30) -> Dict[str, Any]:
    """Build the vulnerability-link recency report from ``vuln_links``."""
    if days < 1:
        raise ValueError("days must be at least 1")

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    recent_cutoff = now - timedelta(days=days)
    stale_cutoff = now - timedelta(days=90)

    total_links = int(
        db.execute(select(func.count()).select_from(VulnLink)).scalar_one()
    )

    daily_rows = db.execute(
        select(
            func.date(VulnLink.linked_at).label("bucket"),
            func.count().label("link_count"),
        )
        .where(VulnLink.linked_at >= recent_cutoff)
        .group_by(func.date(VulnLink.linked_at))
        .order_by(func.date(VulnLink.linked_at))
    ).all()

    daily: List[Dict[str, Any]] = [
        {"date": _date_bucket(bucket), "count": int(count)}
        for bucket, count in daily_rows
    ]

    oldest_linked_at, newest_linked_at = db.execute(
        select(func.min(VulnLink.linked_at), func.max(VulnLink.linked_at))
    ).one()

    stale_link_count = int(
        db.execute(
            select(func.count())
            .select_from(VulnLink)
            .where(VulnLink.linked_at < stale_cutoff)
        ).scalar_one()
    )

    return {
        "days": days,
        "total_links": total_links,
        "daily": daily,
        "oldest_linked_at": oldest_linked_at,
        "newest_linked_at": newest_linked_at,
        "stale_link_count": stale_link_count,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def get_vuln_link_recency(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility alias for callers using the service-specific name."""
    return get_link_recency(db, days)


def build_recency_report(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility alias for callers using the report-oriented name."""
    return get_link_recency(db, days)


def _self_test() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnLink.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        today = datetime.now(timezone.utc).replace(tzinfo=None)
        session.add_all(
            [
                VulnLink(
                    id=1,
                    advisory_id="ADV-1",
                    server_id="SERVER-1",
                    match_basis="cve",
                    match_confidence=0.9,
                    match_value="CVE-2024-0001",
                    linked_at=today,
                ),
                VulnLink(
                    id=2,
                    advisory_id="ADV-2",
                    server_id="SERVER-2",
                    match_basis="cve",
                    match_confidence=0.8,
                    match_value="CVE-2024-0002",
                    linked_at=today,
                ),
                VulnLink(
                    id=3,
                    advisory_id="ADV-3",
                    server_id="SERVER-3",
                    match_basis="cve",
                    match_confidence=0.7,
                    match_value="CVE-2024-0003",
                    linked_at=today - timedelta(days=1),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/vuln/links/recency")
    def recency_endpoint(
        db: Session = Depends(get_session), days: int = 30
    ) -> Dict[str, Any]:
        return get_link_recency(db, days)

    response = TestClient(test_app).get("/vuln/links/recency")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_links"] == 3
    assert len(payload["daily"]) == 2
    assert any(item["count"] == 2 for item in payload["daily"])
    assert payload["stale_link_count"] == 0
    print("PASS")


if __name__ == "__main__":
    _self_test()