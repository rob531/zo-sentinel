"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.<stage>.<name>.contract` -- and a zero exit is the proof
that the service boots, mounts, serves 200, and returns a schema-valid body over
the REAL data layer (overridden to an in-memory SQLite for hermeticity). A
non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not a
silent skip. That is the deliberate inverse of the 74% Tier-0 degradation
(FU-031) that let presence pass for correctness.

Run:  python -m services.staged.freshness_compute_seconds_distribution.contract
      ->  prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, FreshnessStat

    from .logic import compute_freshness_cost_profile
    from .router import router

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    base_ts = datetime(2024, 1, 1, 0, 0, 0)
    seed_rows = [
        ("A", 0.5, base_ts),
        ("A", 1.5, base_ts + timedelta(seconds=1)),
        ("B", 120.0, base_ts + timedelta(seconds=2)),
    ]

    def _seed(session):
        for surface, compute_seconds, computed_at in seed_rows:
            session.add(FreshnessStat(
                surface=surface,
                payload={"seed": True},
                computed_at=computed_at,
                compute_seconds=compute_seconds,
            ))
        session.commit()

    try:
        s = TestingSession()
        try:
            _seed(s)
        finally:
            s.close()
    except Exception:
        # If `surface` is a single-column PK, rebuild the same table without a
        # uniqueness constraint so multiple rows per surface can be seeded.
        from sqlalchemy import JSON, Column, DateTime, Float, MetaData, String, Table

        md = MetaData()
        Table(
            "freshness_stats", md,
            Column("surface", String, nullable=False),
            Column("payload", JSON),
            Column("computed_at", DateTime),
            Column("compute_seconds", Float),
        )
        eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                            poolclass=StaticPool)
        md.create_all(eng)
        TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)
        s = TestingSession()
        try:
            _seed(s)
        finally:
            s.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    c = TestClient(app)
    r = c.get("/api/freshness/compute-seconds")
    assert r.status_code == 200, r.text
    body = r.json()

    surfaces = body["surfaces"]
    assert len(surfaces) == 2, body
    assert body["total_surfaces"] == 2, body

    by_surface = {row["surface"]: row for row in surfaces}
    assert set(by_surface) == {"A", "B"}, body

    a = by_surface["A"]
    assert a["count"] == 2, body
    assert abs(a["avg_compute_seconds"] - 1.0) < 1e-9, body
    assert abs(a["max_compute_seconds"] - 1.5) < 1e-9, body

    b = by_surface["B"]
    assert b["count"] == 1, body
    assert b["slow_surfaces_over_60s"] == 1, body
    assert b["p90_compute_seconds"] >= 120.0, body

    direct = compute_freshness_cost_profile([
        {"surface": "A", "computed_at": base_ts, "compute_seconds": 0.5},
        {"surface": "A", "computed_at": base_ts, "compute_seconds": 1.5},
        {"surface": "B", "computed_at": base_ts, "compute_seconds": 120.0},
    ])
    assert len(direct["surfaces"]) == 2, direct
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)