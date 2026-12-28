"""logic.py -- the service's data/computation layer (one concern, one file)."""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


def _top_level_keys(payload: str) -> Set[str]:
    """Return the top-level keys from a JSON payload stored as text."""
    try:
        decoded = json.loads(payload)
    except (TypeError, ValueError):
        return set()

    if isinstance(decoded, str):
        try:
            decoded = json.loads(decoded)
        except (TypeError, ValueError):
            return set()

    if not isinstance(decoded, dict):
        return set()

    return {str(key) for key in decoded}


def payload_key_cardinality(db: Session) -> Dict[str, Any]:
    """Compute payload key counts and cross-surface key frequencies."""
    rows = db.execute(
        select(
            FreshnessStat.surface,
            FreshnessStat.payload,
            FreshnessStat.computed_at,
            FreshnessStat.compute_seconds,
        ).order_by(FreshnessStat.surface, FreshnessStat.computed_at)
    ).all()

    by_surface: Dict[str, Dict[str, Any]] = {}

    for surface, payload, computed_at, compute_seconds in rows:
        surface_name = str(surface)
        keys = _top_level_keys(payload)

        if surface_name not in by_surface:
            by_surface[surface_name] = {
                "surface": surface_name,
                "keys": set(),
                "computed_at": computed_at,
                "compute_seconds": compute_seconds,
            }

        by_surface[surface_name]["keys"].update(keys)
        by_surface[surface_name]["computed_at"] = computed_at
        by_surface[surface_name]["compute_seconds"] = compute_seconds

    surfaces: list[Dict[str, Any]] = []
    frequency: Counter[str] = Counter()

    for surface_name in sorted(by_surface):
        item = by_surface[surface_name]
        keys = sorted(item["keys"])
        frequency.update(keys)
        surfaces.append(
            {
                "surface": surface_name,
                "key_count": len(keys),
                "keys": keys,
                "computed_at": item["computed_at"],
                "compute_seconds": item["compute_seconds"],
            }
        )

    return {
        "surfaces": surfaces,
        "distinct_key_count": len(frequency),
        "key_frequency": [
            {"key": key, "surface_count": frequency[key]}
            for key in sorted(frequency)
        ],
    }


def get_payload_key_cardinality(db: Session) -> Dict[str, Any]:
    """Compatibility alias for callers using the get_* service naming."""
    return payload_key_cardinality(db)


def _self_test() -> None:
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
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        session.add(
            FreshnessStat(
                surface="alpha",
                payload='{"shared": 1}',
                computed_at=datetime.now(timezone.utc),
                compute_seconds=0.1,
            )
        )
        session.add(
            FreshnessStat(
                surface="beta",
                payload='{"shared": 2, "beta_only": 3}',
                computed_at=datetime.now(timezone.utc),
                compute_seconds=0.2,
            )
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app = FastAPI()

    @test_app.get("/api/freshness/payload-keys")
    def endpoint(db: Session = Depends(get_session)):
        return payload_key_cardinality(db)

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/freshness/payload-keys")
    assert response.status_code == 200
    body = response.json()
    assert len(body["surfaces"]) == 2
    assert any(
        item["surface"] == "beta" and item["key_count"] == 2
        for item in body["surfaces"]
    )
    shared = next(
        item for item in body["key_frequency"] if item["key"] == "shared"
    )
    assert shared["surface_count"] == 2
    print("PASS")


if __name__ == "__main__":
    _self_test()