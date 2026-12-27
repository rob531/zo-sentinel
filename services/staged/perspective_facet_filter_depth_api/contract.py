from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, Perspective

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        Perspective(
            id="perspective-null",
            name="Null filters",
            description="Perspective with null filters",
            facet_filters=None,
            created_by="contract-user",
        )
    )
    session.add(
        Perspective(
            id="perspective-empty",
            name="Empty filters",
            description="Perspective with empty filters",
            facet_filters={},
            created_by="contract-user",
        )
    )
    session.add(
        Perspective(
            id="perspective-two",
            name="Two facets",
            description="Perspective with two facets",
            facet_filters={"status": "open", "owners": ["owner-1"]},
            created_by="contract-user",
        )
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/perspectives/facet-filter-depth")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_perspectives"] == 3, body
    assert body["facets_total"] == 2, body

    buckets = {
        int(bucket["facet_count"]): int(bucket["perspectives"])
        for bucket in body["depth_buckets"]
    }
    assert buckets.get(0) == 2, body
    assert buckets.get(2) == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)