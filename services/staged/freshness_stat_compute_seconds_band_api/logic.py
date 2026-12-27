"""logic.py -- freshness compute-seconds band computation.

Reads the real freshness_stats table through the application SQLAlchemy session.
"""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


_BAND_NAMES = ("under_1s", "1_5s", "5_30s", "over_30s", "missing")


def _band_for_seconds(compute_seconds: Any) -> str:
    if compute_seconds is None:
        return "missing"
    if compute_seconds < 1:
        return "under_1s"
    if compute_seconds < 5:
        return "1_5s"
    if compute_seconds < 30:
        return "5_30s"
    return "over_30s"


def compute_seconds_band(db: Session) -> Dict[str, Any]:
    """Return compute-second bands and the twenty surfaces with the highest values."""
    rows = list(db.execute(select(FreshnessStat)).scalars().all())

    counts = {band: 0 for band in _BAND_NAMES}
    for row in rows:
        counts[_band_for_seconds(row.compute_seconds)] += 1

    ordered_rows = sorted(
        rows,
        key=lambda row: (
            row.compute_seconds is None,
            -(row.compute_seconds if row.compute_seconds is not None else 0),
            row.surface,
        ),
    )

    by_surface: List[Dict[str, Any]] = [
        {
            "surface": row.surface,
            "compute_seconds": row.compute_seconds,
        }
        for row in ordered_rows[:20]
    ]

    return {
        "total": len(rows),
        "bands": [{"band": band, "count": counts[band]} for band in _BAND_NAMES],
        "by_surface": by_surface,
    }


# Alias retained for callers using the descriptive service-name form.
get_compute_seconds_band = compute_seconds_band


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
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as session:
        session.add_all(
            [
                FreshnessStat(surface="surface-a", payload="{}", compute_seconds=0.2),
                FreshnessStat(surface="surface-b", payload="{}", compute_seconds=2.0),
                FreshnessStat(surface="surface-c", payload="{}", compute_seconds=10.0),
                FreshnessStat(surface="surface-d", payload="{}", compute_seconds=60.0),
                FreshnessStat(surface="surface-e", payload="{}", compute_seconds=None),
            ]
        )
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/freshness/compute-seconds-band")
    def endpoint(db: Session = Depends(get_session)):
        return compute_seconds_band(db)

    response = TestClient(test_app).get("/api/freshness/compute-seconds-band")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 5
    assert next(item["count"] for item in body["bands"] if item["band"] == "missing") == 1
    assert len(body["by_surface"]) == 5
    print("PASS")


if __name__ == "__main__":
    _self_test()