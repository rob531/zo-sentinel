"""Compute freshness compute-second distributions from the real application store."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


BANDS = (
    ("[0,1)", 0.0, 1.0),
    ("[1,5)", 1.0, 5.0),
    ("[5,30)", 5.0, 30.0),
    ("[30,120)", 30.0, 120.0),
    ("[120,inf)", 120.0, float("inf")),
)


def compute_seconds_bands(db: Session) -> Dict[str, Any]:
    """Return band counts, distinct surface count, and the ten slowest surfaces."""
    rows = db.execute(
        select(FreshnessStat.surface, FreshnessStat.compute_seconds)
    ).all()

    counts = {label: 0 for label, _, _ in BANDS}
    surfaces = set()
    slowest: List[Dict[str, Any]] = []

    for surface, compute_seconds in rows:
        surfaces.add(surface)
        seconds = float(compute_seconds)

        for label, lower, upper in BANDS:
            if lower <= seconds < upper:
                counts[label] += 1
                break

        slowest.append({"surface": surface, "compute_seconds": seconds})

    slowest.sort(key=lambda item: (-item["compute_seconds"], item["surface"]))

    return {
        "bands": [
            {"band": label, "count": counts[label]}
            for label, _, _ in BANDS
        ],
        "surfaces": len(surfaces),
        "slowest": slowest[:10],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def get_compute_seconds_bands(db: Session) -> Dict[str, Any]:
    """Compatibility entry point for routers using the descriptive function name."""
    return compute_seconds_bands(db)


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
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    seeded = (
        ("alpha", 0.5),
        ("bravo", 1.0),
        ("charlie", 4.99),
        ("delta", 5.0),
        ("echo", 30.0),
        ("foxtrot", 120.0),
    )

    with TestingSession() as session:
        for surface, compute_seconds in seeded:
            session.add(
                FreshnessStat(
                    surface=surface,
                    payload={"surface": surface},
                    compute_seconds=compute_seconds,
                )
            )
        session.commit()

    that_app = FastAPI()

    @that_app.get("/api/freshness/compute-seconds-bands")
    def compute_seconds_bands_endpoint(db: Session = Depends(get_session)):
        return compute_seconds_bands(db)

    def override_get_session():
        with TestingSession() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/freshness/compute-seconds-bands")
    assert response.status_code == 200
    body = response.json()
    assert [item["count"] for item in body["bands"]] == [1, 2, 1, 1, 1]
    assert body["surfaces"] == 6
    assert body["slowest"][0] == {"surface": "foxtrot", "compute_seconds": 120.0}
    print("PASS")