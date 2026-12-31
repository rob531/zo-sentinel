"""logic.py -- data/computation layer for freshness_stats_surface_lag_api.

Provides a pure function that queries the real FreshnessStat table via a
SQLAlchemy Session and returns aggregated surface lag statistics.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import FreshnessStat


def get_freshness_stats_surface_lag(db: Session) -> Dict[str, Any]:
    """Return surface lag statistics aggregated from the FreshnessStat table.

    The result shape matches the contract expected by the router:

    {
        "generated_at": "<ISO8601 UTC timestamp>",
        "surfaces": [
            {
                "surface": "<surface name>",
                "last_computed_at": "<ISO8601 UTC timestamp>",
                "age_seconds": <float>,
                "mean_compute_seconds": <float>,
                "max_compute_seconds": <float>,
                "payload_count": <int>,
            },
            ...
        ],
    }
    """
    # Aggregate per surface
    stmt = (
        select(
            FreshnessStat.surface,
            func.max(FreshnessStat.computed_at).label("last_computed_at"),
            func.avg(FreshnessStat.compute_seconds).label("mean_compute_seconds"),
            func.max(FreshnessStat.compute_seconds).label("max_compute_seconds"),
            func.count().label("payload_count"),
        )
        .group_by(FreshnessStat.surface)
    )
    rows = db.execute(stmt).all()

    # Determine the newest computed_at across all surfaces for age calculation
    global_latest: datetime | None = None
    for _, last_computed_at, *_ in rows:
        if global_latest is None or (last_computed_at and last_computed_at > global_latest):
            global_latest = last_computed_at

    surfaces: List[Dict[str, Any]] = []
    for (
        surface,
        last_computed_at,
        mean_compute_seconds,
        max_compute_seconds,
        payload_count,
    ) in rows:
        # Safety: if for any reason global_latest is None, age_seconds is 0
        age_seconds = (
            (global_latest - last_computed_at).total_seconds()
            if global_latest and last_computed_at
            else 0.0
        )
        surfaces.append(
            {
                "surface": surface,
                "last_computed_at": (
                    last_computed_at.replace(tzinfo=timezone.utc).isoformat()
                    if last_computed_at
                    else None
                ),
                "age_seconds": age_seconds,
                "mean_compute_seconds": float(mean_compute_seconds)
                if mean_compute_seconds is not None
                else None,
                "max_compute_seconds": float(max_compute_seconds)
                if max_compute_seconds is not None
                else None,
                "payload_count": int(payload_count),
            }
        )

    return {
        "generated_at": datetime.utcnow().replace(tzinfo=timezone.utc).isoformat(),
        "surfaces": surfaces,
    }


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this file directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # In‑memory SQLite for the self‑test
    engine = create_engine("sqlite:///:memory:", echo=False, future=True)
    SessionLocal = sessionmaker(bind=engine, future=True)

    # Create tables for the FreshnessStat model
    FreshnessStat.__table__.metadata.create_all(engine)

    # Seed data
    now = datetime.utcnow().replace(tzinfo=timezone.utc)
    seed_data = [
        {
            "surface": "surface_a",
            "payload": {"info": "a"},
            "computed_at": now,
            "compute_seconds": 1.5,
        },
        {
            "surface": "surface_b",
            "payload": {"info": "b"},
            "computed_at": now.replace(minute=now.minute - 5),
            "compute_seconds": 2.0,
        },
        {
            "surface": "surface_c",
            "payload": {"info": "c"},
            "computed_at": now.replace(minute=now.minute - 10),
            "compute_seconds": 3.5,
        },
    ]

    with SessionLocal() as db:
        for row in seed_data:
            db.add(
                FreshnessStat(
                    surface=row["surface"],
                    payload=row["payload"],
                    computed_at=row["computed_at"],
                    compute_seconds=row["compute_seconds"],
                )
            )
        db.commit()

        result = get_freshness_stats_surface_lag(db)

    # ---- Assertions ------------------------------------------------------- #
    assert result["generated_at"], "generated_at missing"
    surfaces = result["surfaces"]
    assert isinstance(surfaces, list), "surfaces not a list"
    assert len(surfaces) == 3, f"expected 3 surfaces, got {len(surfaces)}"

    # Verify age_seconds is non‑negative for a known surface
    age_a = next(s["age_seconds"] for s in surfaces if s["surface"] == "surface_a")
    assert age_a >= 0, "age_seconds for surface_a is negative"

    # Verify mean_compute_seconds matches seeded value for surface_b
    mean_b = next(
        s["mean_compute_seconds"] for s in surfaces if s["surface"] == "surface_b"
    )
    assert abs(mean_b - 2.0) < 1e-6, f"mean_compute_seconds mismatch: {mean_b}"

    print("PASS")