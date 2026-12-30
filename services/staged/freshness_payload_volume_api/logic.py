"""Logic for freshness payload-volume reporting."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


def _payload_bytes(payload: Any) -> int:
    """Return the UTF-8 byte length of the JSON-serialized payload."""
    return len(json.dumps(payload).encode("utf-8"))


def _computed_at(value: Any) -> str:
    if isinstance(value, (datetime,)):
        return value.isoformat()
    return str(value)


def get_freshness_payload_volumes(db: Session) -> Dict[str, List[Dict[str, Any]]]:
    """Compute payload volume and refresh cost for each freshness surface."""
    rows = db.execute(select(FreshnessStat)).scalars().all()
    surfaces: List[Dict[str, Any]] = []

    for row in rows:
        payload = row.payload if row.payload is not None else {}
        payload_keys = sorted(payload.keys()) if isinstance(payload, dict) else []
        doc_count: Optional[int] = (
            payload.get("count") if isinstance(payload, dict) else None
        )

        surfaces.append(
            {
                "surface": str(row.surface),
                "compute_seconds": float(row.compute_seconds or 0),
                "computed_at": _computed_at(row.computed_at),
                "payload_bytes": _payload_bytes(payload),
                "payload_keys": payload_keys,
                "doc_count": doc_count,
            }
        )

    surfaces.sort(key=lambda item: (-item["payload_bytes"], item["surface"]))
    return {"surfaces": surfaces}


def freshness_payload_volumes(db: Session) -> Dict[str, List[Dict[str, Any]]]:
    """Compatibility alias for the payload-volume report."""
    return get_freshness_payload_volumes(db)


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
    TestingSessionLocal = sessionmaker(bind=test_engine)
    FreshnessStat.__table__.create(bind=test_engine)

    test_session = TestingSessionLocal()
    test_session.add_all(
        [
            FreshnessStat(
                surface="catalog",
                payload={"alpha": 1, "beta": 2, "gamma": 3},
                compute_seconds=0.25,
                computed_at=datetime.now(timezone.utc),
            ),
            FreshnessStat(
                surface="empty",
                payload={},
                compute_seconds=0.01,
                computed_at=datetime.now(timezone.utc),
            ),
            FreshnessStat(
                surface="large",
                payload={"items": ["x" * 1000] * 100},
                compute_seconds=2.5,
                computed_at=datetime.now(timezone.utc),
            ),
        ]
    )
    test_session.commit()

    def override_get_session():
        yield test_session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/freshness/payload-volume")
    def payload_volume_endpoint(db: Session = Depends(get_session)):
        return get_freshness_payload_volumes(db)

    response = TestClient(test_app).get("/api/freshness/payload-volume")
    assert response.status_code == 200
    result = response.json()
    assert len(result["surfaces"]) == 3
    empty_surface = next(
        surface for surface in result["surfaces"] if surface["surface"] == "empty"
    )
    assert empty_surface["payload_bytes"] == 2
    catalog_surface = next(
        surface for surface in result["surfaces"] if surface["surface"] == "catalog"
    )
    assert catalog_surface["payload_keys"] == sorted(catalog_surface["payload_keys"])
    print("PASS")