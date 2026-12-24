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
                advisory_id="adv-1",
                server_id="server-a",
                match_basis="package_name",
                match_value="example-package",
                match_confidence=0.95,
            ),
            VulnLink(
                advisory_id="adv-2",
                server_id="server-a",
                match_basis="package_name",
                match_value="example-package",
                match_confidence=0.7,
            ),
            VulnLink(
                advisory_id="adv-3",
                server_id="server-b",
                match_basis="cpe",
                match_value="cpe:/a:example:server",
                match_confidence=0.4,
            ),
            VulnLink(
                advisory_id="adv-4",
                server_id="server-c",
                match_basis="ecosystem",
                match_value="npm",
                match_confidence=0.95,
            ),
        ]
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
    response = client.get("/api/vuln/links/match-basis")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total"] == 4, body
    assert len(body["by_match_basis"]) == 3, body

    package_name = next(
        item for item in body["by_match_basis"] if item["match_basis"] == "package_name"
    )
    assert package_name["count"] == 2, body

    assert sum(item["count"] for item in body["confidence_buckets"]) == 4, body
    assert body["top_servers"][0]["server_id"] == "server-a", body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)