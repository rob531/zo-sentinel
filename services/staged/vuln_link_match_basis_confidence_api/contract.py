"""Acceptance self-test for the vuln-link match-basis profile service."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, VulnLink

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            VulnLink(
                advisory_id=101,
                server_id="srv-1",
                match_basis="exact",
                match_value="package:example",
                match_confidence=0.9,
            ),
            VulnLink(
                advisory_id=102,
                server_id="srv-2",
                match_basis="exact",
                match_value="package:example",
                match_confidence=0.7,
            ),
            VulnLink(
                advisory_id=103,
                server_id="srv-3",
                match_basis="semantic",
                match_value="package:similar",
                match_confidence=0.4,
            ),
        ]
    )
    session.commit()
    session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/vuln-links/match-basis-profile")
    assert response.status_code == 200, response.text

    body = response.json()
    basis_entries = body["basis"]
    assert len(basis_entries) == 2, body

    exact = next(entry for entry in basis_entries if entry["match_basis"] == "exact")
    assert exact["links"] == 2, body
    assert 0.0 <= exact["low_confidence_share"] <= 1.0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)