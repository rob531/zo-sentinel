"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate)."""
from __future__ import annotations

import sys
from datetime import datetime


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, VulnAdvisory

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(
        VulnAdvisory(
            id=1,
            feed="F",
            summary="One hour advisory",
            severity="HIGH",
            ecosystem="PyPI",
            package="one-hour",
            published_at=datetime(2025, 1, 1, 0, 0, 0),
            fetched_at=datetime(2025, 1, 1, 1, 0, 0),
            content_hash="one-hour-hash",
            source_url="https://example.invalid/one-hour",
        )
    )
    s.add(
        VulnAdvisory(
            id=2,
            feed="F",
            summary="One hundred hour advisory",
            severity="HIGH",
            ecosystem="PyPI",
            package="one-hundred-hours",
            published_at=datetime(2025, 1, 1, 0, 0, 0),
            fetched_at=datetime(2025, 1, 5, 4, 0, 0),
            content_hash="one-hundred-hours-hash",
            source_url="https://example.invalid/one-hundred-hours",
        )
    )
    s.add(
        VulnAdvisory(
            id=3,
            feed="F",
            summary="Unpublished advisory",
            severity="HIGH",
            ecosystem="PyPI",
            package="unpublished",
            published_at=None,
            fetched_at=datetime(2025, 1, 2, 0, 0, 0),
            content_hash="unpublished-hash",
            source_url="https://example.invalid/unpublished",
        )
    )
    s.add(
        VulnAdvisory(
            id=4,
            feed="G",
            summary="Other feed advisory",
            severity="LOW",
            ecosystem="npm",
            package="other-feed",
            published_at=datetime(2025, 1, 1, 0, 0, 0),
            fetched_at=datetime(2025, 1, 1, 1, 0, 0),
            content_hash="other-feed-hash",
            source_url="https://example.invalid/other-feed",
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

    c = TestClient(app)
    r = c.get("/api/analysis/advisory-fetched-publish-lag?feed=F")
    assert r.status_code == 200, r.text
    body = r.json()

    feeds = body["feeds"]
    f_rows = [row for row in feeds if row["feed"] == "F"]
    assert f_rows, body
    assert sum(row["advisories"] for row in f_rows) == 3, body
    assert sum(row["stale_count"] for row in f_rows) == 1, body
    assert sum(row["unpublished_count"] for row in f_rows) == 1, body
    assert isinstance(f_rows[0]["median_lag_seconds"], (int, float)), body
    assert not isinstance(f_rows[0]["median_lag_seconds"], bool), body
    assert body["totals"]["stale_count"] == 1, body
    assert body["totals"]["unpublished_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)