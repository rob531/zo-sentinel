"""POST /webhooks/clerk refuses an oversized body before reading it whole (r11-83).

The handler calls `await request.body()` before verify_svix, so an unsigned POST
of any size was buffered whole into the worker only to fail its signature (401).
r11-82's BodyCapMiddleware capped /mcp and /auth/* but not this route. The
observable pole: a body one byte over the cap is answered 413 and never reaches
the handler (origin/main reads it and answers 401, or 200 if signed), while a
signed delivery AT the cap still reaches the handler and writes its user.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

import app.main as _m  # noqa: E402
from app import clerk_webhook as cw  # noqa: E402
from app.db import Base, get_session  # noqa: E402
from app.models import User  # noqa: E402
from app.settings import settings  # noqa: E402

SECRET = "whsec_" + base64.b64encode(b"clerk-test-signing-key-0123456789").decode()
# getattr: so origin/main (no entry) fails on BEHAVIOUR, not on a KeyError.
CAP = getattr(_m, "_BODY_CAPS", {}).get("/webhooks/clerk", 1048576)


@pytest.fixture
def db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path/'t.db'}",
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Sess = sessionmaker(bind=engine, expire_on_commit=False)

    def _override():
        s = Sess()
        try:
            yield s
        finally:
            s.close()

    _m.app.dependency_overrides[get_session] = _override
    monkeypatch.setattr(cw, "get_session", _override)
    yield Sess
    _m.app.dependency_overrides.clear()


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setattr(settings, "CLERK_WEBHOOK_SECRET", SECRET, raising=False)
    monkeypatch.setattr(settings, "CLERK_DEFAULT_ORG", "public", raising=False)
    return TestClient(_m.app)


def _event_body(size: int, clerk_id: str = "user_cap1") -> bytes:
    """A valid user.created event serialised to exactly `size` bytes."""
    ev = {"type": "user.created", "data": {
        "id": clerk_id, "primary_email_address_id": "e1",
        "email_addresses": [{"id": "e1", "email_address": f"{clerk_id}@example.com"}],
        "created_at": int(time.time() * 1000), "pad": ""}}
    base = len(json.dumps(ev).encode())
    assert size >= base
    ev["data"]["pad"] = "x" * (size - base)
    body = json.dumps(ev).encode()
    assert len(body) == size
    return body


def _sig_headers(body: bytes, msg_id: str = "msg_cap") -> dict:
    ts = str(int(time.time()))
    raw = SECRET.split("_", 1)[1]
    sig = base64.b64encode(hmac.new(
        base64.b64decode(raw), b"%s.%s.%s" % (msg_id.encode(), ts.encode(), body),
        hashlib.sha256).digest()).decode()
    return {"svix-id": msg_id, "svix-timestamp": ts, "svix-signature": f"v1,{sig}",
            "content-type": "application/json"}


def _users(db):
    with db() as s:
        return s.execute(select(User)).scalars().all()


def _chunks(body: bytes, n: int = 65536):
    for i in range(0, len(body), n):
        yield body[i:i + n]


def test_cap_entry_present_and_generous():
    assert getattr(_m, "_BODY_CAPS", {}).get("/webhooks/clerk") == 1048576


def test_typical_signed_delivery_still_lands(client, db):
    body = _event_body(2000)
    r = client.post("/webhooks/clerk", content=body, headers=_sig_headers(body))
    assert r.status_code == 200, r.text
    assert r.json()["action"] == "created"


def test_signed_delivery_at_cap_reaches_handler(client, db):
    body = _event_body(CAP)
    r = client.post("/webhooks/clerk", content=body, headers=_sig_headers(body))
    assert r.status_code == 200, r.text
    assert [u.clerk_id for u in _users(db)] == ["user_cap1"]


def test_signed_delivery_over_cap_is_refused_and_writes_nothing(client, db):
    body = _event_body(CAP + 1)
    r = client.post("/webhooks/clerk", content=body, headers=_sig_headers(body))
    assert r.status_code == 413
    assert r.json() == {"detail": "request body too large"}
    assert _users(db) == []


def test_unsigned_large_body_is_refused_before_verify(client, db):
    r = client.post("/webhooks/clerk", content=b"x" * (5 * CAP),
                    headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_chunked_over_cap_without_content_length_is_refused(client, db):
    r = client.post("/webhooks/clerk", content=_chunks(b"x" * (3 * CAP)),
                    headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_unsigned_small_body_still_401(client, db):
    """The cap does not mask the signature check: a small forged body is still 401."""
    r = client.post("/webhooks/clerk", content=b'{"type":"user.created"}',
                    headers={"content-type": "application/json"})
    assert r.status_code == 401


def test_unconfigured_secret_small_body_still_fails_closed(client, db, monkeypatch):
    monkeypatch.setattr(settings, "CLERK_WEBHOOK_SECRET", "", raising=False)
    r = client.post("/webhooks/clerk", content=b"{}",
                    headers={"content-type": "application/json"})
    assert r.status_code == 503
