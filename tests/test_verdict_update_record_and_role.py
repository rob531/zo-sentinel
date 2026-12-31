"""PUT /servers/{id}/verdict: decided by the user's current role, and every change leaves a record.

Both poles: an admin's change is made and recorded with before/after values; a user who is no
longer an admin (or no longer exists, or moved organisation) is refused even with a still-valid
admin token; a change that cannot be recorded is not made.
"""
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpServerRegistry, McpVerdictEditLog, Org, User
from app.security import create_access_token

import server_verdict_router

SID = "srv_edit_1"
BODY = {"verdict": "CAUTION_LIMITED", "verdict_reasoning": "manual review", "confidence": 0.8,
        "risk_tier": "HIGH", "trust_score": 41.0}


@pytest.fixture
def env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(Org(id="org-a", name="org-a"))
        db.add(Org(id="org-b", name="org-b"))
        db.add(McpServerRegistry(server_id=SID, name=SID, description="d", registry_source="x",
                                 url="https://example.com/a", risk_tier="LOW", verdict="TRUSTED_GENERAL",
                                 verdict_reasoning="auto", confidence=0.9, trust_score=88.0))
        db.commit()

    def _session():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app = FastAPI()
    app.include_router(server_verdict_router.router)
    app.dependency_overrides[get_session] = _session
    return TestClient(app), Session


def _user(Session, role, org="org-a"):
    uid = str(uuid.uuid4())
    with Session() as db:
        db.add(User(id=uid, email=f"{uid}@x.io", password_hash="x", org_id=org, role=role))
        db.commit()
    return uid


def _put(client, token, sid=SID):
    return client.put(f"/servers/{sid}/verdict", json=BODY, headers={"Authorization": f"Bearer {token}"})


def _row(Session):
    with Session() as db:
        s = db.get(McpServerRegistry, SID) or db.query(McpServerRegistry).filter_by(server_id=SID).one()
        return s.verdict, s.risk_tier, s.trust_score


def _log(Session):
    with Session() as db:
        return db.query(McpVerdictEditLog).order_by(McpVerdictEditLog.id).all()


def test_admin_change_is_made_and_recorded(env):
    client, Session = env
    uid = _user(Session, "admin")
    r = _put(client, create_access_token(uid, "org-a", "admin"))
    assert r.status_code == 200
    assert _row(Session) == ("CAUTION_LIMITED", "HIGH", 41.0)
    (entry,) = _log(Session)
    assert (entry.server_id, entry.user_id, entry.org_id) == (SID, uid, "org-a")
    assert entry.edited_at is not None
    assert entry.old_values == {"verdict": "TRUSTED_GENERAL", "verdict_reasoning": "auto",
                                "confidence": 0.9, "risk_tier": "LOW", "trust_score": 88.0}
    assert entry.new_values == BODY


def test_each_change_adds_one_record(env):
    client, Session = env
    tok = create_access_token(_user(Session, "admin"), "org-a", "admin")
    assert _put(client, tok).status_code == 200 and _put(client, tok).status_code == 200
    first, second = _log(Session)
    assert second.old_values == first.new_values


@pytest.mark.parametrize("now", ["member", "viewer", "", "nonsense"])
def test_token_says_admin_but_user_is_not_any_more(env, now):
    client, Session = env
    uid = _user(Session, now)
    assert _put(client, create_access_token(uid, "org-a", "admin")).status_code == 403
    assert _row(Session) == ("TRUSTED_GENERAL", "LOW", 88.0) and _log(Session) == []


def test_unknown_user_or_other_org_is_refused(env):
    client, Session = env
    assert _put(client, create_access_token(str(uuid.uuid4()), "org-a", "admin")).status_code == 403
    uid = _user(Session, "admin", org="org-b")
    assert _put(client, create_access_token(uid, "org-a", "admin")).status_code == 403
    assert _row(Session) == ("TRUSTED_GENERAL", "LOW", 88.0) and _log(Session) == []


def test_member_and_anonymous_are_refused(env):
    client, Session = env
    uid = _user(Session, "member")
    assert _put(client, create_access_token(uid, "org-a", "member")).status_code == 403
    assert client.put(f"/servers/{SID}/verdict", json=BODY).status_code == 401
    assert _log(Session) == []


def test_missing_server_leaves_no_record(env):
    client, Session = env
    tok = create_access_token(_user(Session, "admin"), "org-a", "admin")
    assert _put(client, tok, sid="nope").status_code == 404
    assert _log(Session) == []


def test_no_record_no_change(env):
    client, Session = env
    tok = create_access_token(_user(Session, "admin"), "org-a", "admin")
    with Session() as db:
        db.execute(text("DROP TABLE mcp_verdict_edit_log"))
        db.commit()
    with pytest.raises(Exception):
        _put(client, tok)
    assert _row(Session) == ("TRUSTED_GENERAL", "LOW", 88.0)
