"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run:  python -m services.staged.tool_snapshot_annotation_density_api.contract
"""
from __future__ import annotations

import json
import sys
from datetime import datetime


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpToolListSnapshot

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    rows = [
        McpToolListSnapshot(
            id=1,
            server_id="server-a",
            read_date=now,
            tool_name="alpha",
            title="Alpha",
            description="A sufficiently descriptive alpha tool",
            param_names=json.dumps(["alpha"]),
            annotations=json.dumps({"readOnly": True}),
            tool_sha256="sha-alpha",
            source="test",
            observed_at=now,
        ),
        McpToolListSnapshot(
            id=2,
            server_id="server-a",
            read_date=now,
            tool_name="beta",
            title="Beta",
            description="A sufficiently descriptive beta tool",
            param_names=json.dumps(["beta"]),
            annotations=json.dumps({"readOnly": True}),
            tool_sha256="sha-beta",
            source="test",
            observed_at=now,
        ),
        McpToolListSnapshot(
            id=3,
            server_id="server-a",
            read_date=now,
            tool_name="gamma",
            title="Gamma",
            description="A sufficiently descriptive gamma tool",
            param_names=json.dumps(["gamma"]),
            annotations=json.dumps({"readOnly": True}),
            tool_sha256="sha-gamma",
            source="test",
            observed_at=now,
        ),
        McpToolListSnapshot(
            id=4,
            server_id="server-b",
            read_date=now,
            tool_name="delta",
            title="Delta",
            description="An unannotated delta tool",
            param_names=json.dumps(["delta"]),
            annotations=None,
            tool_sha256="sha-delta",
            source="test",
            observed_at=now,
        ),
    ]

    session = TestingSession()
    try:
        session.add_all(rows)
        session.commit()
    finally:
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
    response = client.get("/api/tools/annotation-density")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["totals"]["servers"] == 2, body
    assert body["totals"]["tools"] == 4, body
    assert body["totals"]["annotated_tools"] == 3, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)