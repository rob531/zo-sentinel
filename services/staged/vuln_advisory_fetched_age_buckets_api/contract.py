from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone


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

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add(
        VulnAdvisory(
            id="vuln-1",
            feed="test-feed",
            source_url="https://example.test/vuln-1",
            severity="HIGH",
            ecosystem="npm",
            package="example-package",
            published_at=now - timedelta(days=2),
            fetched_at=now - timedelta(hours=1),
        )
    )
    session.add(
        VulnAdvisory(
            id="vuln-2",
            feed="test-feed",
            source_url="https://example.test/vuln-2",
            severity="MEDIUM",
            ecosystem="pypi",
            package="another-package",
            published_at=now - timedelta(days=10),
            fetched_at=now - timedelta(days=3),
        )
    )
    session.add(
        VulnAdvisory(
            id="vuln-3",
            feed="test-feed",
            source_url="https://example.test/vuln-3",
            severity="LOW",
            ecosystem="go",
            package="third-package",
            published_at=now - timedelta(days=50),
            fetched_at=now - timedelta(days=45),
        )
    )
    session.commit()
    session.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/vuln-advisories/fetched-age-buckets")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 3, body
    assert body["buckets"][-1]["bucket"] == "30d+", body
    assert body["buckets"][-1]["count"] == 1, body
    assert body["stale_fetched"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)