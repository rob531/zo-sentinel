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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    testing_session = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            VulnLink(
                advisory_id="ADV-1",
                server_id="srv-1",
                match_basis="exact",
                match_value="pkg-1",
                match_confidence=0.95,
            ),
            VulnLink(
                advisory_id="ADV-2",
                server_id="srv-2",
                match_basis="exact",
                match_value="pkg-2",
                match_confidence=0.85,
            ),
            VulnLink(
                advisory_id="ADV-3",
                server_id="srv-3",
                match_basis="heuristic",
                match_value="pkg-3",
                match_confidence=0.60,
            ),
            VulnLink(
                advisory_id="ADV-4",
                server_id="srv-4",
                match_basis="heuristic",
                match_value="pkg-4",
                match_confidence=0.40,
            ),
            VulnLink(
                advisory_id="ADV-5",
                server_id="srv-5",
                match_basis="unknown",
                match_value="pkg-5",
                match_confidence=0.30,
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/vuln/links/match-basis-ratio")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_links"] == 5, body

    bands = {band["band"]: band["count"] for band in body["confidence_bands"]}
    assert bands.get("high") == 2, body
    assert body["low_confidence_links"] == 2, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)