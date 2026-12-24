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
    from app.models import VulnLink

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnLink.metadata.create_all(engine)
    TestingSession = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    now = datetime.now()
    session = TestingSession()
    session.add_all(
        [
            VulnLink(
                id=1,
                advisory_id="ADV-1",
                server_id="server-1",
                match_basis="CVE",
                match_value="CVE-2025-0001",
                match_confidence=0.99,
                linked_at=now,
            ),
            VulnLink(
                id=2,
                advisory_id="ADV-2",
                server_id="server-2",
                match_basis="CVE",
                match_value="CVE-2025-0002",
                match_confidence=0.95,
                linked_at=now - timedelta(days=3),
            ),
            VulnLink(
                id=3,
                advisory_id="ADV-3",
                server_id="server-3",
                match_basis="package",
                match_value="example-package",
                match_confidence=0.90,
                linked_at=now - timedelta(days=45),
            ),
        ]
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
    response = client.get("/api/vuln-links/linked-age")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 3, body
    assert sum(int(band["count"]) for band in body["bands"]) == 3, body
    assert any(band["band"] == "30-90d" for band in body["bands"]), body

    breakdown = body.get("match_basis_breakdown")
    if breakdown is None:
        breakdown = body.get("match_basis")
    assert breakdown is not None, body
    assert "CVE" in breakdown, body
    assert "package" in breakdown, body
    assert breakdown["CVE"]["count"] == 2, body
    assert breakdown["package"]["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)