"""Data and computation layer for the freshness surface runtime ranking service."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


_MAX_LIMIT = 100
_MIN_LIMIT = 1
_DEFAULT_LIMIT = 20
_STALE_AFTER_SECONDS = 3600
_MAX_PAYLOAD_KEYS = 25


def _clamp_limit(limit: int) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError):
        value = _DEFAULT_LIMIT
    return max(_MIN_LIMIT, min(_MAX_LIMIT, value))


def _as_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed
    return datetime.now(timezone.utc)


def _payload_object(payload: Any) -> Mapping[str, Any] | None:
    if isinstance(payload, Mapping):
        return payload
    if isinstance(payload, bytes):
        try:
            payload = payload.decode("utf-8")
        except UnicodeDecodeError:
            return None
    if isinstance(payload, str):
        try:
            decoded = json.loads(payload)
        except (TypeError, ValueError, json.JSONDecodeError):
            return None
        if isinstance(decoded, Mapping):
            return decoded
    return None


def _payload_keys(payload: Any) -> List[str]:
    obj = _payload_object(payload)
    if obj is None:
        return []
    return sorted(str(key) for key in obj.keys())[:_MAX_PAYLOAD_KEYS]


def _age_seconds(computed_at: datetime) -> int:
    normalized = computed_at
    now = datetime.now(timezone.utc)
    if normalized.tzinfo is None:
        normalized = normalized.replace(tzinfo=timezone.utc)
    else:
        normalized = normalized.astimezone(timezone.utc)
    return max(0, int((now - normalized).total_seconds()))


def rank_freshness_surfaces(db: Session, limit: int = _DEFAULT_LIMIT) -> List[Dict[str, Any]]:
    """Return freshness surfaces ordered by descending compute time."""
    bounded_limit = _clamp_limit(limit)
    rows = db.execute(
        select(
            FreshnessStat.surface,
            FreshnessStat.payload,
            FreshnessStat.computed_at,
            FreshnessStat.compute_seconds,
        )
        .order_by(FreshnessStat.compute_seconds.desc(), FreshnessStat.surface.asc())
        .limit(bounded_limit)
    ).all()

    result: List[Dict[str, Any]] = []
    for surface, payload, computed_at, compute_seconds in rows:
        computed = _as_datetime(computed_at)
        age = _age_seconds(computed)
        result.append(
            {
                "surface": surface,
                "compute_seconds": compute_seconds,
                "computed_at": computed.isoformat(),
                "age_seconds": age,
                "stale": age > _STALE_AFTER_SECONDS,
                "payload_keys": _payload_keys(payload),
            }
        )
    return result


def surface_runtime_ranking(
    db: Session, limit: int = _DEFAULT_LIMIT
) -> Dict[str, Any]:
    """Build the response envelope for the surface runtime ranking endpoint."""
    surfaces = rank_freshness_surfaces(db, limit)
    return {"surfaces": surfaces, "count": len(surfaces)}


get_surface_runtime_ranking = surface_runtime_ranking


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    FreshnessStat.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()

    @test_app.get("/api/freshness/surface-runtime-ranking")
    def ranking_endpoint(
        limit: int = 20,
        db: Session = Depends(get_session),
    ):
        return surface_runtime_ranking(db, limit)

    test_app.dependency_overrides[get_session] = override_get_session

    now = datetime.now(timezone.utc)
    with TestSession() as session:
        session.add(
            FreshnessStat(
                surface="fast_scan",
                payload=json.dumps({"failed": 0, "scanned": 3}),
                computed_at=now - timedelta(seconds=30),
                compute_seconds=1.5,
            )
        )
        session.add(
            FreshnessStat(
                surface="slow_scan",
                payload=json.dumps({"failed": 1, "scanned": 100}),
                computed_at=now,
                compute_seconds=42.5,
            )
        )
        session.commit()

    response = TestClient(test_app).get(
        "/api/freshness/surface-runtime-ranking?limit=20"
    )
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 2
    assert body["surfaces"][0]["surface"] == "slow_scan"
    assert body["surfaces"][0]["stale"] is False
    print("PASS")