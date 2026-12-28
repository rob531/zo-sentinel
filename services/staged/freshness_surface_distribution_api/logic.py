"""logic.py -- the service's data/computation layer (one concern, one file)."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


def _payload_key_count(payload: Any) -> int:
    if isinstance(payload, Mapping):
        return len(payload)
    if isinstance(payload, str):
        try:
            decoded = json.loads(payload)
        except (TypeError, ValueError):
            return 0
        if isinstance(decoded, Mapping):
            return len(decoded)
    return 0


def _payload_size_bytes(payload: Any) -> int:
    if isinstance(payload, str):
        serialised = payload
    else:
        serialised = json.dumps(payload, ensure_ascii=False)
    return len(serialised.encode("utf-8"))


def _computed_at_iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def get_surface_distribution(db: Session) -> List[Dict[str, Any]]:
    """Return the freshness payload summary for each registered surface."""
    rows = db.execute(
        select(FreshnessStat).order_by(FreshnessStat.surface.asc())
    ).scalars().all()

    result: List[Dict[str, Any]] = []
    for row in rows:
        payload = row.payload
        result.append(
            {
                "surface": row.surface,
                "computed_at": _computed_at_iso(row.computed_at),
                "compute_seconds": (
                    float(row.compute_seconds)
                    if row.compute_seconds is not None
                    else None
                ),
                "payload_key_count": _payload_key_count(payload),
                "payload_size_bytes": _payload_size_bytes(payload),
            }
        )
    return result


surface_distribution = get_surface_distribution


if __name__ == "__main__":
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
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestSession() as session:
        session.add(
            FreshnessStat(
                surface="alpha",
                payload={"one": 1, "two": 2, "three": 3, "four": 4},
                computed_at=datetime(2025, 1, 1, 12, 0, 0),
                compute_seconds=1.25,
            )
        )
        session.add(
            FreshnessStat(
                surface="beta",
                payload={"one": 1, "two": 2},
                computed_at=datetime(2025, 1, 1, 12, 1, 0),
                compute_seconds=2.5,
            )
        )
        session.add(
            FreshnessStat(
                surface="gamma",
                payload={},
                computed_at=datetime(2025, 1, 1, 12, 2, 0),
                compute_seconds=0.5,
            )
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/freshness/surfaces")
    def surfaces(db: Session = Depends(get_session)):
        return get_surface_distribution(db)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get("/api/freshness/surfaces")

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 3
    assert body[0]["surface"] == "alpha"
    assert body[1]["surface"] == "beta"
    assert body[2]["surface"] == "gamma"
    assert body[0]["payload_key_count"] == 4
    assert isinstance(body[0]["compute_seconds"], float)
    print("PASS")