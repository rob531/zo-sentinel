"""Acceptance self-test for the registry trust-score buckets API."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    try:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="trust-bucket-low",
                    name="Trust Bucket Low",
                    trust_score=5.0,
                    verdict="SAFE",
                    confidence=0.9,
                    risk_tier="LOW",
                ),
                McpServerRegistry(
                    server_id="trust-bucket-medium",
                    name="Trust Bucket Medium",
                    trust_score=45.0,
                    verdict="SAFE",
                    confidence=0.8,
                    risk_tier="MEDIUM",
                ),
                McpServerRegistry(
                    server_id="trust-bucket-high",
                    name="Trust Bucket High",
                    trust_score=85.0,
                    verdict="SAFE",
                    confidence=0.7,
                    risk_tier="HIGH",
                ),
                McpServerRegistry(
                    server_id="trust-bucket-unscored",
                    name="Trust Bucket Unscored",
                    trust_score=None,
                    verdict="UNKNOWN",
                    confidence=0.0,
                    risk_tier="UNKNOWN",
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/registry/trust-score-buckets")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_servers"] == 4, body
    assert body["unscored"] == 1, body

    buckets = body["buckets"]
    assert isinstance(buckets, list), body

    def bucket_count(*names: str) -> int:
        for entry in buckets:
            if entry["bucket"] in names:
                return entry["count"]
        raise AssertionError(
            "missing bucket %r in %r" % (names, buckets)
        )

    assert bucket_count("null", "unscored", "never scored") == 1, body
    assert bucket_count("0-20") == 1, body
    assert bucket_count("40-60") == 1, body
    assert bucket_count("80-100") == 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)