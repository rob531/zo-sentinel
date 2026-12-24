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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    seeded_rows = 4
    session = TestingSession()
    session.add_all(
        [
            McpServerRegistry(
                server_id="crosstab-safe-low",
                verdict="SAFE",
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="crosstab-malicious-high",
                verdict="MALICIOUS",
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="crosstab-null-verdict",
                verdict=None,
                risk_tier="MEDIUM",
            ),
            McpServerRegistry(
                server_id="crosstab-null-tier",
                verdict="SUSPICIOUS",
                risk_tier=None,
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
    response = client.get("/api/registry/verdict-tier-crosstab")
    assert response.status_code == 200, response.text

    body = response.json()
    assert set(body) == {"total", "agreements", "disagreements", "cells"}, body
    assert isinstance(body["total"], int), body
    assert isinstance(body["agreements"], int), body
    assert isinstance(body["disagreements"], int), body
    assert isinstance(body["cells"], list), body
    assert body["total"] == seeded_rows, body
    assert body["agreements"] + body["disagreements"] == body["total"], body

    for cell in body["cells"]:
        assert set(cell) == {"verdict", "risk_tier", "count"}, cell
        assert cell["verdict"] is None or isinstance(cell["verdict"], str), cell
        assert cell["risk_tier"] is None or isinstance(cell["risk_tier"], str), cell
        assert isinstance(cell["count"], int), cell

    assert sum(cell["count"] for cell in body["cells"]) == body["total"], body

    cell_pairs = {
        (cell["verdict"], cell["risk_tier"])
        for cell in body["cells"]
        if cell["count"] > 0
    }
    assert ("UNKNOWN", "MEDIUM") in cell_pairs, body
    assert ("SUSPICIOUS", "UNKNOWN") in cell_pairs, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)