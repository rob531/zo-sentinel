"""logic.py -- freshness staleness rollup data and computation layer."""

from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


def _as_utc(value: datetime) -> datetime:
    """Return a timezone-aware UTC datetime for both SQLite and Postgres values."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def get_staleness_rollup(db: Session) -> Dict[str, Any]:
    """Build a per-surface freshness rollup from the real application model."""
    rows = db.execute(
        select(
            FreshnessStat.surface,
            FreshnessStat.computed_at,
            FreshnessStat.compute_seconds,
        )
    ).all()

    grouped: Dict[str, List[Any]] = {}
    for surface, computed_at, compute_seconds in rows:
        grouped.setdefault(str(surface), []).append((computed_at, compute_seconds))

    now = datetime.now(timezone.utc)
    surfaces: List[Dict[str, Any]] = []

    for surface, entries in sorted(grouped.items()):
        valid_entries = [
            entry for entry in entries if entry[0] is not None
        ]
        if not valid_entries:
            continue

        newest = max(_as_utc(computed_at) for computed_at, _ in valid_entries)
        age_hours = (now - newest).total_seconds() / 3600.0
        durations = [
            float(compute_seconds)
            for _, compute_seconds in entries
            if compute_seconds is not None
        ]

        surfaces.append(
            {
                "surface": surface,
                "last_computed_at": newest,
                "age_hours": age_hours,
                "median_compute_seconds": (
                    float(median(durations)) if durations else None
                ),
                "stale": age_hours > 24.0,
            }
        )

    return {
        "surfaces": surfaces,
        "totals": {
            "surfaces": len(surfaces),
            "stale_surfaces": sum(1 for item in surfaces if item["stale"]),
        },
    }


# Keep a descriptive alias available to routers that use the conventional name.
staleness_rollup = get_staleness_rollup


def _self_test() -> None:
    """Exercise the rollup against a temporary local SQLite database."""
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    session = TestingSession()
    try:
        session.add_all(
            [
                FreshnessStat(
                    surface="alpha",
                    payload="{}",
                    computed_at=now,
                    compute_seconds=1.0,
                ),
                FreshnessStat(
                    surface="beta",
                    payload="{}",
                    computed_at=now.replace(microsecond=0)
                    - __import__("datetime").timedelta(hours=48),
                    compute_seconds=3.0,
                ),
                FreshnessStat(
                    surface="gamma",
                    payload="{}",
                    computed_at=now.replace(microsecond=0)
                    - __import__("datetime").timedelta(hours=2),
                    compute_seconds=2.0,
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    test_app = FastAPI()

    @test_app.get("/api/freshness/staleness-rollup")
    def endpoint(db: Session = Depends(get_session)):
        result = get_staleness_rollup(db)
        return {
            "generated_at": datetime.now(timezone.utc),
            **result,
        }

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get("/api/freshness/staleness-rollup")
    assert response.status_code == 200
    body = response.json()
    assert len(body["surfaces"]) == 3
    assert body["totals"]["stale_surfaces"] == 1
    print("PASS")


if __name__ == "__main__":
    _self_test()