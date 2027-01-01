"""GET /api/asks/{id}: the handshake is the newest reading, and ids containing '/' resolve."""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models as M
from app.db import get_session
from services.active.data_ask_sheet_api import router as asks


@pytest.fixture
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    M.Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    for sid in ("a", "org/tool"):
        db.add(M.McpServerRegistry(server_id=sid, name=sid, description="d", registry_source="x",
                                   url="https://example.com/x"))
        db.add(M.McpToolListSnapshot(server_id=sid, read_date="2026-12-20", tool_name="t",
                                     source="mcpsec_x"))
        db.add(M.McpHandshakeReading(server_id=sid, read_date="2026-12-20", init_status=200,
                                     tools_status=200))
        db.add(M.McpHandshakeReading(server_id=sid, read_date="2026-12-28", init_status=200,
                                     tools_status=401))
    db.commit()
    app = FastAPI()
    app.include_router(asks.router)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


def test_newest_handshake_wins_over_older_tool_date(client):
    h = client.get("/api/asks/a").json()["handshake"]
    assert h["read_date"] == "2026-12-28"
    assert h["tools_status"] == 401
    assert h["what_still_works"] == "sign-in was required for the tool listing"


def test_dated_question_caps_handshake(client):
    h = client.get("/api/asks/a?read_date=2026-12-21").json()["handshake"]
    assert h["read_date"] == "2026-12-20" and h["tools_status"] == 200


def test_id_with_slash_resolves(client):
    r = client.get("/api/asks/org/tool")
    assert r.status_code == 200
    assert r.json()["server_id"] == "org/tool"
    assert r.json()["handshake"]["tools_status"] == 401
