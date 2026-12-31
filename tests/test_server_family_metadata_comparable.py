"""GET /api/families/{id}: metadata is called equal only where both addresses have detailed rows for a tool."""
import itertools

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpToolListSnapshot
from services.active.server_family_api.router import router

_ids = itertools.count(1)


@pytest.fixture
def differences():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = lambda: db
    client = TestClient(app)

    def run(*rows):
        db.add_all(rows)
        db.commit()
        r = client.get("/api/families/t1")
        assert r.status_code == 200, r.text
        (address,) = r.json()["addresses"]
        assert address["server_id"] == "o1"
        return address["differences"]

    yield run
    db.close()
    engine.dispose()


def snap(sid, source="mcpsec_x", tool="alpha", day="2026-12-20", **kw):
    return McpToolListSnapshot(id=next(_ids), server_id=sid, read_date=day, tool_name=tool, source=source, **kw)


def test_names_only_target_is_not_comparable(differences):
    d = differences(snap("t1", "a2ui_x"), snap("o1", description="Reads a file"))
    assert d["status"] == "not_comparable" and d["reason"], d


def test_names_only_other_address_is_not_comparable(differences):
    d = differences(snap("t1", description="Reads a file"), snap("o1", "a2ui_x"))
    assert d["status"] == "not_comparable" and d["reason"], d


def test_no_shared_detailed_tool_is_not_comparable(differences):
    d = differences(snap("t1", "a2ui_x"), snap("t1", tool="old", day="2026-12-01", description="Old tool"),
                    snap("o1", description="Reads a file"))
    assert d["status"] == "not_comparable" and d["reason"], d


def test_identical_detailed_addresses_have_no_recorded_differences(differences):
    d = differences(snap("t1", description="Reads a file"), snap("o1", description="Reads a file"))
    assert d == {"status": "no_recorded_differences", "tools": [], "truncated": False}


def test_a_detailed_difference_is_shown(differences):
    d = differences(snap("t1", description="Reads a file"), snap("o1", description="Writes a file"))
    assert d["status"] == "differences" and d["tools"][0]["tool_name"] == "alpha", d
