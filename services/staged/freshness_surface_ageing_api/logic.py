"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


DEFAULT_STALE_AFTER_SECONDS = 3600


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _payload_size(payload: Any) -> int:
    if payload is None:
        return 0
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (TypeError, ValueError):
            return 0
    if isinstance(payload, list):
        return len(payload)
    if isinstance(payload, tuple):
        return len(payload)
    if isinstance(payload, Mapping):
        return len(payload)
    return 0


def get_surface_ageing(
    db: Session,
    stale_after_seconds: float = DEFAULT_STALE_AFTER_SECONDS,
    *,
    stale_threshold_seconds: Optional[float] = None,
    threshold_seconds: Optional[float] = None,
    stale_after: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Return the newest freshness measurement for each surface."""
    if stale_threshold_seconds is not None:
        stale_after_seconds = stale_threshold_seconds
    if threshold_seconds is not None:
        stale_after_seconds = threshold_seconds
    if stale_after is not None:
        stale_after_seconds = stale_after

    rows = db.execute(select(FreshnessStat)).scalars().all()
    newest: Dict[str, FreshnessStat] = {}

    for row in rows:
        surface = row.surface
        current = newest.get(surface)
        if current is None:
            newest[surface] = row
            continue
        row_time = _as_utc(row.computed_at)
        current_time = _as_utc(current.computed_at)
        if row_time >= current_time:
            newest[surface] = row

    now = _utc_now()
    result: List[Dict[str, Any]] = []
    for surface in sorted(newest):
        row = newest[surface]
        computed_at = _as_utc(row.computed_at)
        age_seconds = max(0.0, (now - computed_at).total_seconds())
        result.append(
            {
                "surface": surface,
                "last_computed_at": row.computed_at,
                "age_seconds": age_seconds,
                "compute_seconds": row.compute_seconds,
                "payload_size": _payload_size(row.payload),
                "stale": age_seconds > stale_after_seconds,
            }
        )
    return result


def surface_ageing(
    db: Session,
    stale_after_seconds: float = DEFAULT_STALE_AFTER_SECONDS,
    **kwargs: Any,
) -> List[Dict[str, Any]]:
    return get_surface_ageing(db, stale_after_seconds, **kwargs)


def freshness_surface_ageing(
    db: Session,
    stale_after_seconds: float = DEFAULT_STALE_AFTER_SECONDS,
    **kwargs: Any,
) -> List[Dict[str, Any]]:
    return get_surface_ageing(db, stale_after_seconds, **kwargs)


def compute_surface_ageing(
    db: Session,
    stale_after_seconds: float = DEFAULT_STALE_AFTER_SECONDS,
    **kwargs: Any,
) -> List[Dict[str, Any]]:
    return get_surface_ageing(db, stale_after_seconds, **kwargs)


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    FreshnessStat.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        with TestingSession() as db:
            yield db

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/freshness/surface-ageing")
    def surface_ageing_endpoint(db: Session = Depends(get_session)):
        return {"surfaces": get_surface_ageing(db)}

    with TestingSession() as db:
        now = _utc_now()
        db.add_all(
            [
                FreshnessStat(
                    surface="catalog",
                    payload=[{"id": 1}, {"id": 2}],
                    computed_at=now - timedelta(minutes=2),
                    compute_seconds=0.25,
                ),
                FreshnessStat(
                    surface="docs",
                    payload={"one": 1, "two": 2, "three": 3},
                    computed_at=now - timedelta(hours=3),
                    compute_seconds=0.5,
                ),
                FreshnessStat(
                    surface="runtime",
                    payload={"one": 1},
                    computed_at=now - timedelta(minutes=10),
                    compute_seconds=0.1,
                ),
            ]
        )
        db.commit()

    client = TestClient(test_app)
    response = client.get("/api/freshness/surface-ageing")
    assert response.status_code == 200
    body = response.json()
    assert len(body["surfaces"]) == 3
    surfaces = {item["surface"]: item for item in body["surfaces"]}
    assert surfaces["catalog"]["payload_size"] == 2
    print("PASS")