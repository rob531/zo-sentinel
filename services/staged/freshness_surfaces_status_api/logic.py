"""Freshness surface status computation over the application database."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import FreshnessStat

STALE_THRESHOLD_SECONDS = 900


def _computed_at_utc(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def get_surface_statuses(db: Session) -> List[Dict[str, Any]]:
    """Return the current freshness status for every known surface."""
    stats = db.execute(
        select(FreshnessStat).order_by(FreshnessStat.surface)
    ).scalars().all()

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    results: List[Dict[str, Any]] = []

    for stat in stats:
        computed_at = _computed_at_utc(stat.computed_at)
        if computed_at is None:
            age_seconds = STALE_THRESHOLD_SECONDS + 1
            computed_at_text = ""
        else:
            age_seconds = max(0, int((now - computed_at).total_seconds()))
            computed_at_text = stat.computed_at.isoformat()

        results.append(
            {
                "surface": str(stat.surface),
                "computed_at": computed_at_text,
                "compute_seconds": float(stat.compute_seconds or 0.0),
                "age_seconds": age_seconds,
                "status": (
                    "stale"
                    if age_seconds > STALE_THRESHOLD_SECONDS
                    else "fresh"
                ),
            }
        )

    return results


def summarize_surface_statuses(db: Session) -> Dict[str, Any]:
    """Return the complete freshness surfaces response payload."""
    surfaces = get_surface_statuses(db)
    return {
        "surfaces": surfaces,
        "stale_count": sum(row["status"] == "stale" for row in surfaces),
        "total": len(surfaces),
    }


def get_surfaces_status(db: Session) -> List[Dict[str, Any]]:
    """Compatibility name for the surface status collection."""
    return get_surface_statuses(db)


def get_freshness_surfaces(db: Session) -> List[Dict[str, Any]]:
    """Compatibility name for the surface status collection."""
    return get_surface_statuses(db)


def list_surface_statuses(db: Session) -> List[Dict[str, Any]]:
    """Compatibility name for the surface status collection."""
    return get_surface_statuses(db)


def _self_test() -> None:
    from datetime import timedelta

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    FreshnessStat.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/freshness/surfaces")
    def freshness_surfaces(session: Session = Depends(get_session)):
        return summarize_surface_statuses(session)

    now = datetime.now(timezone.utc)
    with session_factory() as session:
        session.add_all(
            [
                FreshnessStat(
                    surface="alpha",
                    payload={"state": "ready"},
                    computed_at=now - timedelta(seconds=30),
                ),
                FreshnessStat(
                    surface="beta",
                    payload={"state": "ready"},
                    computed_at=now - timedelta(seconds=120),
                ),
                FreshnessStat(
                    surface="gamma",
                    payload={"state": "ready"},
                    computed_at=now - timedelta(hours=1),
                ),
            ]
        )
        session.commit()

    with TestClient(that_app) as client:
        response = client.get("/api/freshness/surfaces")
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 3
        assert body["stale_count"] == 1
        assert [row["surface"] for row in body["surfaces"]] == [
            "alpha",
            "beta",
            "gamma",
        ]

    print("PASS")


if __name__ == "__main__":
    _self_test()