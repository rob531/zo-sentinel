"""POST /api/reach reads tool names word by word and honours destructiveHint."""
import itertools

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models as M
from app.db import get_session
from services.active.agent_reach_map_api.router import router


@pytest.fixture()
def env(monkeypatch):
    """(client, add): the service router on its own app and an empty in-memory database."""
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    M.Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    ids = itertools.count(1)

    def session():
        with Session() as s:
            yield s

    def add(*rows):
        with Session() as s:
            for row in rows:
                col = row.__table__.columns.get("id")
                if col is not None and row.id is None and "CHAR" not in str(col.type):
                    row.id = next(ids)
            s.add_all(rows)
            s.commit()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = session
    return TestClient(app), add


def _reach(env, *tools):
    client, add = env
    add(*[M.McpToolListSnapshot(server_id="s", read_date="2026-12-20", tool_name=n, annotations=a,
                                source="mcpsec_t") for n, a in tools])
    r = client.post("/api/reach", json={"server_ids": ["s"]})
    assert r.status_code == 200, r.text
    s = r.json()["servers"][0]
    return {k: s[k] for k in ("send", "pay", "delete")}


@pytest.mark.parametrize("name,kind", [
    ("sendEmail", "send"), ("SendEmail", "send"), ("bulkSendSMS", "send"), ("send_email", "send"),
    ("makePayment", "pay"), ("create_payment", "pay"), ("payInvoice", "pay"), ("pay-invoice", "pay"),
    ("deleteFile", "delete"), ("fs.delete", "delete"), ("HTTPDelete", "delete"),
])
def test_names_are_read_word_by_word(env, name, kind):
    expected = {"send": [], "pay": [], "delete": [], kind: [name]}
    assert _reach(env, (name, None)) == expected


def test_destructive_hint_marks_delete(env):
    out = _reach(env, ("drop_table", {"destructiveHint": True}), ("wipe", {"destructiveHint": "true"}))
    assert out["delete"] == ["drop_table", "wipe"]


def test_ordinary_tools_stay_unflagged(env):
    out = _reach(env, ("payload_info", None), ("sender_id", None), ("getPayload", None),
                 ("list_payments", None), ("getPaymentStatus", None), ("undeleted", None),
                 ("save", {"destructiveHint": False}), ("save2", {"destructiveHint": None}),
                 # destructiveHint only has meaning for a tool that is not read-only
                 ("look", {"readOnlyHint": True, "destructiveHint": True}))
    assert out == {"send": [], "pay": [], "delete": []}
