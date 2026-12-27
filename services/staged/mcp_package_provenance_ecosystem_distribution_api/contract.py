"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs a self‑test against the real data layer (overridden to an in‑memory
SQLite database) to ensure the service boots, mounts, serves 200 and returns a
schema‑valid body.

Run:
    python -m services.staged.mcp_package_provenance_ecosystem_distribution_api.contract
"""
from __future__ import annotations

import sys
from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpPackageProvenance

from .router import router


def run() -> bool:
    # ------------------------------------------------------------------ #
    # Set up an in‑memory SQLite DB that mimics the real Postgres schema. #
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # --------------------------------------------------------------- #
    # Seed three rows spanning two ecosystems (python & npm).        #
    # One row has an attestation, another only a repo_url, the third  #
    # has neither.                                                    #
    # --------------------------------------------------------------- #
    sess = TestingSession()
    now = datetime.utcnow()
    sess.add(
        McpPackageProvenance(
            server_id="srv1",
            ecosystem="python",
            package="pkg_one",
            package_version="1.0",
            attestation="attest‑one",
            repo_url=None,
            checked_at=now,
        )
    )
    sess.add(
        McpPackageProvenance(
            server_id="srv2",
            ecosystem="python",
            package="pkg_two",
            package_version="2.0",
            attestation=None,
            repo_url="https://example.com/repo_two",
            checked_at=now,
        )
    )
    sess.add(
        McpPackageProvenance(
            server_id="srv3",
            ecosystem="npm",
            package="pkg_three",
            package_version="3.0",
            attestation=None,
            repo_url=None,
            checked_at=now,
        )
    )
    sess.commit()
    sess.close()

    # --------------------------------------------------------------- #
    # Dependency override that yields a fresh session per request.    #
    # --------------------------------------------------------------- #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # --------------------------------------------------------------- #
    # Build a minimal FastAPI app, mount the router and inject the DB. #
    # --------------------------------------------------------------- #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/provenance/ecosystem-coverage")
    assert response.status_code == 200, response.text
    body = response.json()

    # -------------------------- #
    # Basic shape assertions.   #
    # -------------------------- #
    assert body["total"] == 3, body
    ecosystems = body["ecosystems"]
    assert isinstance(ecosystems, list), body
    assert len(ecosystems) == 2, body

    # Find the Python ecosystem entry.
    py_entry = next((e for e in ecosystems if e["ecosystem"] == "python"), None)
    assert py_entry is not None, body
    assert py_entry["with_attestation"] == 1, py_entry
    assert py_entry["latest_checked"] is not None, py_entry

    # Ensure the timestamp is ISO‑8601 formatted (basic sanity check).
    try:
        datetime.fromisoformat(py_entry["latest_checked"].replace("Z", "+00:00"))
    except Exception as exc:  # noqa: BLE001
        raise AssertionError(f"latest_checked not ISO‑8601: {py_entry['latest_checked']}") from exc

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)