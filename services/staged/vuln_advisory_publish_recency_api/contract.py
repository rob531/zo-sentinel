"""Acceptance self-test for the vuln advisory publish recency API."""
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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    offsets = (1, 10, 45, 200, 400)
    session = TestingSession()
    try:
        for index, days_ago in enumerate(offsets, start=1):
            published_at = now - timedelta(days=days_ago)
            fetched_at = (
                published_at - timedelta(hours=1)
                if index == 1
                else published_at + timedelta(hours=1)
            )
            session.add(
                VulnAdvisory(
                    id=index,
                    feed=f"feed-{index}",
                    summary=f"Advisory {index}",
                    severity="HIGH" if index % 2 else "MEDIUM",
                    ecosystem="PyPI",
                    package=f"package-{index}",
                    affected_ranges=">=0",
                    aliases=f"CVE-TEST-{index}",
                    source_url=f"https://example.test/advisories/{index}",
                    published_at=published_at,
                    fetched_at=fetched_at,
                    identities=f"identity-{index}",
                    content_hash=f"hash-{index}",
                )
            )
        session.commit()
    finally:
        session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    route_paths = [getattr(route, "path", "") for route in router.routes]
    if any(path == "/api" or path.startswith("/api/") for path in route_paths):
        app.include_router(router)
    else:
        app.include_router(router, prefix="/api")
    app.dependency_overrides[get_session] = override_get_session

    response = TestClient(app).get(
        "/api/vuln/advisories/recency",
        params={"days": 500},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["days"] == 500, body

    buckets = {bucket["label"]: bucket["count"] for bucket in body["buckets"]}
    assert buckets["0-7"] == 1, body
    assert buckets["31-90"] == 1, body
    assert body["stale_fetch_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)