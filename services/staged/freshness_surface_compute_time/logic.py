"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

import json
from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


def surface_compute_times(session: Session) -> Dict[str, Any]:
    """Return the latest freshness computation timing for each surface."""
    rows = session.execute(
        select(
            FreshnessStat.surface,
            FreshnessStat.payload,
            FreshnessStat.computed_at,
            FreshnessStat.compute_seconds,
        ).order_by(FreshnessStat.computed_at.desc())
    ).all()

    latest: Dict[str, Dict[str, Any]] = {}
    for surface, payload, computed_at, compute_seconds in rows:
        surface_name = str(surface)
        if surface_name in latest:
            continue

        payload_dict = payload if isinstance(payload, dict) else {}
        payload_bytes = len(
            json.dumps(
                payload_dict,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
        )

        if hasattr(computed_at, "isoformat"):
            computed_at_iso = computed_at.isoformat()
        else:
            computed_at_iso = str(computed_at)

        latest[surface_name] = {
            "surface": surface_name,
            "compute_seconds": float(compute_seconds or 0.0),
            "computed_at": computed_at_iso,
            "payload_keys": [str(key) for key in payload_dict.keys()],
            "payload_bytes": payload_bytes,
        }

    surfaces = sorted(
        latest.values(),
        key=lambda item: item["compute_seconds"],
        reverse=True,
    )
    return {"surfaces": surfaces}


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
    test_session = sessionmaker(bind=engine)()

    test_session.add(
        FreshnessStat(
            surface="registry_scan",
            payload={"a": 1},
            compute_seconds=1.5,
        )
    )
    test_session.add(
        FreshnessStat(
            surface="advisory_fetch",
            payload={"b": 2, "c": 3},
            compute_seconds=0.25,
        )
    )
    test_session.commit()

    test_app = FastAPI()

    def override_get_session():
        yield test_session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/freshness/surface-compute-times")
    def surface_compute_times_endpoint(session: Session = Depends(get_session)):
        return surface_compute_times(session)

    response = TestClient(test_app).get(
        "/api/freshness/surface-compute-times"
    )
    assert response.status_code == 200
    result = response.json()
    assert len(result["surfaces"]) == 2
    assert result["surfaces"][0]["surface"] == "registry_scan"
    assert result["surfaces"][0]["compute_seconds"] == 1.5
    assert result["surfaces"][0]["payload_keys"] == ["a"]
    assert result["surfaces"][0]["payload_bytes"] > 0
    print("PASS")