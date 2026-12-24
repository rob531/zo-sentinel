"""logic.py -- the service's data/computation layer (one concern, one file).

Profiles the JSON payload keys stored for each freshness surface using the
real FreshnessStat model and application database session.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


def _payload_keys(payload: Any) -> List[str]:
    """Return the distinct keys in a JSON object payload."""
    if isinstance(payload, Mapping):
        return sorted({str(key) for key in payload.keys()})
    return []


def payload_key_profiles(db: Session) -> Dict[str, List[Dict[str, Any]]]:
    """Build the payload-key profile for every freshness surface."""
    rows = db.execute(
        select(
            FreshnessStat.surface,
            FreshnessStat.payload,
            FreshnessStat.computed_at,
            FreshnessStat.compute_seconds,
        ).order_by(FreshnessStat.surface)
    ).all()

    surfaces: List[Dict[str, Any]] = []
    for surface, payload, computed_at, compute_seconds in rows:
        payload_keys = _payload_keys(payload)
        surfaces.append(
            {
                "surface": surface,
                "compute_seconds": compute_seconds,
                "computed_at": computed_at,
                "payload_keys": payload_keys,
                "payload_key_count": len(payload_keys),
            }
        )

    return {"surfaces": surfaces}


# Public aliases keep the computation layer convenient for the thin router.
get_payload_key_profile = payload_key_profiles
get_payload_key_profiles = payload_key_profiles
build_payload_key_profile = payload_key_profiles
freshness_payload_key_profile = payload_key_profiles


def _self_test() -> None:
    """Exercise the service against two locally seeded ORM rows."""
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session as OrmSession
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    FreshnessStat.__table__.create(engine)
    session_factory = OrmSession

    with session_factory(bind=engine) as session:
        session.add(
            FreshnessStat(
                surface="alpha",
                payload={"a": 1, "b": 2, "c": 3},
                compute_seconds=0.25,
            )
        )
        session.add(
            FreshnessStat(
                surface="beta",
                payload={"only": True},
                compute_seconds=0.5,
            )
        )
        session.commit()

    that_app = FastAPI()

    def override_get_session():
        with session_factory(bind=engine) as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/freshness/payload-keys")
    def payload_keys(session: OrmSession = Depends(get_session)):
        return payload_key_profiles(session)

    with TestClient(that_app) as client:
        response = client.get("/api/freshness/payload-keys")
        assert response.status_code == 200
        surfaces = response.json()["surfaces"]
        assert surfaces[0]["payload_key_count"] == 3
        assert surfaces[1]["payload_key_count"] == 1

    print("PASS")


if __name__ == "__main__":
    _self_test()