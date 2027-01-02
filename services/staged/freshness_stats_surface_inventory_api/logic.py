"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the authoritative freshness statistics through the real application data
layer and computes one inventory entry per distinct surface.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


def get_surface_inventory(db: Session) -> List[Dict[str, Any]]:
    """Return the latest freshness record for each distinct surface."""
    rows = db.execute(
        select(FreshnessStat).order_by(
            FreshnessStat.computed_at.desc(),
            FreshnessStat.surface.asc(),
        )
    ).scalars().all()

    inventory: List[Dict[str, Any]] = []
    seen = set()

    for row in rows:
        if row.surface in seen:
            continue
        seen.add(row.surface)

        payload = row.payload
        payload_keys = sorted(str(key) for key in payload) if isinstance(payload, dict) else []

        inventory.append(
            {
                "surface": row.surface,
                "compute_seconds": row.compute_seconds,
                "computed_at": row.computed_at,
                "payload_keys": payload_keys,
            }
        )

    return inventory


def list_surface_inventory(db: Session) -> List[Dict[str, Any]]:
    """Compatibility alias for callers that use the list-oriented name."""
    return get_surface_inventory(db)


def surface_inventory(db: Session) -> List[Dict[str, Any]]:
    """Compatibility alias for callers that use the service-oriented name."""
    return get_surface_inventory(db)


if __name__ == "__main__":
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
    session_factory = sessionmaker(bind=engine)

    now = datetime.now(timezone.utc)
    with session_factory() as session:
        session.add_all(
            [
                FreshnessStat(
                    surface="registry",
                    payload={"beta": 2, "alpha": 1},
                    computed_at=now,
                    compute_seconds=0.25,
                ),
                FreshnessStat(
                    surface="docs",
                    payload={"title": "docs", "updated": True},
                    computed_at=now,
                    compute_seconds=0.5,
                ),
                FreshnessStat(
                    surface="search",
                    payload={"indexed": 4},
                    computed_at=now,
                    compute_seconds=0.75,
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    @that_app.get("/api/freshness/surfaces")
    def freshness_surfaces(db: Session = Depends(get_session)):
        surfaces = get_surface_inventory(db)
        return {
            "surfaces": [
                {
                    **surface,
                    "payload_key_count": len(surface["payload_keys"]),
                }
                for surface in surfaces
            ],
            "total": len(surfaces),
        }

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/freshness/surfaces")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    registry = next(
        surface for surface in body["surfaces"] if surface["surface"] == "registry"
    )
    assert registry["payload_keys"] == ["alpha", "beta"]
    print("PASS")