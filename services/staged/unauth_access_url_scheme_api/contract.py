"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB,
seeds known data, hits the endpoint and validates the response shape.
"""

from __future__ import annotations

import sys
from typing import Generator

def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpUnauthAccess

    from .router import router

    # ------------------------------------------------------------------ #
    # In‑memory SQLite engine and schema creation
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed deterministic rows
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    sess.add_all(
        [
            McpUnauthAccess(
                server_id="srv1",
                source="src1",
                unauth_access=True,
                url="https://a.example",
            ),
            McpUnauthAccess(
                server_id="srv2",
                source="src2",
                unauth_access=True,
                url="http://b.example",
            ),
            McpUnauthAccess(
                server_id="srv3",
                source="src3",
                unauth_access=True,
                url="wss://c.example",
            ),
            McpUnauthAccess(
                server_id="srv4",
                source="src4",
                unauth_access=True,
                url="https://a.example",
            ),
            McpUnauthAccess(
                server_id="srv5",
                source="src5",
                unauth_access=True,
                url="https://d.example",
            ),
        ]
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override for the FastAPI app
    # ------------------------------------------------------------------ #
    def _override() -> Generator[TestingSession, None, None]:
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Execute the request and validate the contract
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    resp = client.get("/api/unauth-access/url-scheme")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # total rows
    assert body.get("total_rows") == 5, body

    # scheme aggregation
    schemes = {s["scheme"]: s for s in body.get("schemes", [])}
    assert schemes.get("https", {}).get("rows") == 3, body
    assert schemes.get("http", {}).get("rows") == 1, body

    # top hosts
    top_hosts = body.get("top_hosts", [])
    assert top_hosts, "top_hosts list is empty"
    first = top_hosts[0]
    assert first.get("host") == "a.example", body
    assert first.get("count") == 2, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)