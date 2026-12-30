"""Logic for the freshness statistics surface ledger."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


def _computed_at_iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _payload_keys(payload: Any) -> List[str]:
    if isinstance(payload, Mapping):
        return sorted(str(key) for key in payload.keys())
    return []


def build_freshness_stats_surface_ledger(
    db: Session,
    days: Optional[int] = None,
    compute_seconds: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Build one freshness ledger entry per surface from the real app database."""
    statement = select(FreshnessStat).order_by(FreshnessStat.surface)

    if days is not None:
        cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
        statement = statement.where(FreshnessStat.computed_at >= cutoff)

    if compute_seconds is not None:
        statement = statement.where(FreshnessStat.compute_seconds <= compute_seconds)

    rows = db.execute(statement).scalars().all()
    return [
        {
            "surface": row.surface,
            "computed_at": _computed_at_iso(row.computed_at),
            "compute_seconds": row.compute_seconds,
            "payload_keys": _payload_keys(row.payload),
        }
        for row in rows
    ]


def get_freshness_stats_surface_ledger(
    db: Session,
    days: Optional[int] = None,
    compute_seconds: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Return freshness statistics grouped into the public surface ledger."""
    return build_freshness_stats_surface_ledger(db, days, compute_seconds)


def fetch_freshness_stats(
    db: Session,
    days: Optional[int] = None,
    compute_seconds: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Compatibility entry point for routers using a fetch-style function name."""
    return build_freshness_stats_surface_ledger(db, days, compute_seconds)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    FreshnessStat.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, class_=Session)

    with TestSession() as seed_session:
        seed_session.add_all(
            [
                FreshnessStat(
                    surface="catalog",
                    payload={"source": "registry", "age_days": 2},
                    computed_at=datetime(2026, 1, 1, 12, 0, 0),
                    compute_seconds=0.25,
                ),
                FreshnessStat(
                    surface="registry",
                    payload={"servers": 12, "status": "ok"},
                    computed_at=datetime(2026, 1, 2, 12, 0, 0),
                    compute_seconds=0.5,
                ),
                FreshnessStat(
                    surface="unavailable",
                    payload=None,
                    computed_at=datetime(2026, 1, 3, 12, 0, 0),
                    compute_seconds=0.75,
                ),
            ]
        )
        seed_session.commit()

    test_app = FastAPI()

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/freshness/stats")
    def freshness_stats(db: Session = Depends(get_session)):
        surfaces = build_freshness_stats_surface_ledger(db)
        return {
            "surfaces": surfaces,
            "count": len(surfaces),
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

    response = TestClient(test_app).get("/api/freshness/stats")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 3
    assert len(body["surfaces"]) == 3
    assert any(
        entry["surface"] == "catalog"
        and entry["payload_keys"] == ["age_days", "source"]
        for entry in body["surfaces"]
    )
    assert any(
        entry["surface"] == "unavailable" and entry["payload_keys"] == []
        for entry in body["surfaces"]
    )
    print("PASS")