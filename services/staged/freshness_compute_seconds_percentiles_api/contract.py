from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, FreshnessStat

    from .logic import summarise_compute_seconds
    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    seeded_values = [1.0, 2.0, 3.0, 10.0]
    s = TestingSession()
    for index, value in enumerate(seeded_values, start=1):
        s.add(
            FreshnessStat(
                surface=f"seeded-surface-{index}",
                compute_seconds=value,
                payload={},
            )
        )
    s.commit()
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

    rows = [
        {
            "surface": "seeded-surface",
            "compute_seconds": value,
            "computed_at": "2025-01-01T00:00:00",
        }
        for value in seeded_values
    ]
    summary = summarise_compute_seconds(rows)
    assert summary["surfaces"] == 1, summary
    assert summary["total_rows"] == 4, summary
    assert summary["by_surface"][0]["p50"] == 2.0, summary
    assert summary["by_surface"][0]["p90"] == 10.0, summary
    assert summary["by_surface"][0]["max"] == 10.0, summary
    assert summary["slowest_surface"] == "seeded-surface", summary
    assert summary["slowest_p50"] == 2.0, summary

    client = TestClient(app)
    response = client.get("/api/freshness/compute-seconds")
    assert response.status_code == 200, response.text
    body = response.json()
    assert isinstance(body["surfaces"], int), body
    assert isinstance(body["total_rows"], int), body
    assert isinstance(body["by_surface"], list), body
    assert isinstance(body["slowest_surface"], str), body
    assert isinstance(body["slowest_p50"], float), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)