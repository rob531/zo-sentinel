"""r11-29: config-scan identity and org search match %, _ and \\ literally.

/api/scan promises DETERMINISTIC identity ("never fuzzy; an entry we can't
identify is reported as UNKNOWN, not guessed at"). The config key is a private
label and never names the server (tests/test_scan_entry_identity.py). The
candidate prefilter binds caller text in a LIKE pattern: unescaped, an "_" in a
repo name widened the bounded candidate set with non-matches until the true
server fell outside the limit and a known server read UNKNOWN.
org_entity_search_api /servers and /users bound q the same way (r11-28 STILL_OPEN).
"""
import os

os.environ.setdefault("APP_JWT_SECRET", "test-secret-at-least-32-bytes-long-xx")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "sqlite://")

import json
import uuid
from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import config_scan_api as scan
import org_entity_search_api as org
from app.models import Base, McpServerRegistry, User

ORG = "11111111-1111-4111-8111-111111111111"


@pytest.fixture()
def db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    yield s
    s.close()


def _srv(db, sid, name, url=None, description=None):
    db.add(McpServerRegistry(server_id=sid, name=name, url=url, description=description,
                             risk_tier="LOW", verdict="LOW"))


# --- /api/scan config key -------------------------------------------------------

@pytest.mark.parametrize("key", ["%", "_", "%%", "my_srv", "MY_SRV", "my-srv", "my%", "a\\b", "", "   "])
def test_config_key_never_names_a_server(db, key):
    for sid, name in [("s-dash", "my-srv"), ("s-under", "my_srv"), ("s-bs", "a\\b"),
                      ("s-blank", ""), ("s-sp", "   ")]:
        _srv(db, sid, name)
    db.commit()
    for entry in ({}, {"command": "node", "args": ["./x.js"]}):
        out = scan.scan_config(db, json.dumps({"mcpServers": {key: entry}}))
        assert out["results"][0]["status"] == "unknown"


# --- /api/scan candidate prefilter crowd-out ------------------------------------

def test_underscore_repo_is_not_crowded_out_of_the_candidate_limit(db):
    hint = "https://github.com/acme/my_tool"
    for i in range(scan._SCAN_CANDIDATE_LIMIT + 10):  # each matches %acme/my_tool% unescaped
        _srv(db, f"noise-{i:04d}", f"myxtool-{i}", f"https://github.com/acme/myxtool-{i}")
    _srv(db, "s-true", "acme tool", hint)
    db.commit()
    row = scan._resolve_registry_server(db, hint)
    assert row is not None and row.server_id == "s-true"


def test_underscore_token_in_names_alone_does_not_crowd_out(db):
    # Same crowd-out through the name column only: noise urls never match the token.
    hint = "https://github.com/acme/my_tool"
    for i in range(scan._SCAN_CANDIDATE_LIMIT + 10):
        _srv(db, f"noise-{i:04d}", f"acme/myxtool-{i}", f"https://gitlab.com/x/n{i}")
    _srv(db, "s-true", "acme tool", hint)
    db.commit()
    row = scan._resolve_registry_server(db, hint)
    assert row is not None and row.server_id == "s-true"


@pytest.mark.parametrize("cfg", ['{"mcpServers": {"a\\u0000b": {"command": "x"}}}',
                                 '{"mcpServers": {"a": {"url": "https://h/\\u0000"}}}',
                                 '{"mcpServers": {"a": {"command": "npx", "args": ["@s/p\\u0000"]}}}'])
def test_nul_in_config_body_is_a_400_before_the_db(cfg):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        scan.extract_servers(cfg)
    assert e.value.status_code == 400


def test_scan_config_end_to_end_reports_wildcard_entry_unknown(db):
    _srv(db, "s-dash", "my-srv")
    db.commit()
    out = scan.scan_config(db, '{"mcpServers": {"my_srv": {"command": "x"}, "%": {"command": "y"}}}')
    assert out["summary"]["identified"] == 0
    assert out["summary"]["unknown"] == 2


# --- org_entity_search_api ----------------------------------------------------

def _servers(db, q):
    return org.search_servers(q=q, risk_tier=None, source=None, limit=50, offset=0,
                              db=db, principal=SimpleNamespace(org_id=ORG))


def _users(db, q):
    return org.search_users(q=q, role=None, limit=50, offset=0,
                            db=db, principal=SimpleNamespace(org_id=ORG))


@pytest.mark.parametrize("q,want", [("_", {"s-u"}), ("%", {"s-p"}), ("a_c", {"s-u"}),
                                    ("A%C", {"s-p"}), ("\\", {"s-bs"}), ("ac", set())])
def test_org_server_search_is_literal(db, q, want):
    _srv(db, "s-x", "abc")
    _srv(db, "s-u", "a_c")
    _srv(db, "s-p", "a%c")
    _srv(db, "s-bs", "a\\c")
    db.commit()
    got = {s.server_id for s in _servers(db, q).servers}
    assert got == want


@pytest.mark.parametrize("col", ["url", "description"])
@pytest.mark.parametrize("q,want", [("q_z", {"s-hit"}), ("q%z", set())])
def test_org_server_search_url_and_description_are_literal(db, col, q, want):
    _srv(db, "s-miss", "n1", **{col: "qxz"})
    _srv(db, "s-hit", "n2", **{col: "q_z"})
    db.commit()
    assert {s.server_id for s in _servers(db, q).servers} == want


# --- verdict_breakdown_api GET /api/servers -------------------------------------

@pytest.mark.parametrize("col", ["name", "url", "server_id"])
@pytest.mark.parametrize("q,want", [("q_z", {"hit"}), ("%", set()), ("q\\z", set())])
def test_public_servers_search_is_literal(db, col, q, want):
    import verdict_breakdown_api as vapi
    for sid, val in {"miss": "qxz", "hit": "q_z"}.items():
        kw = {"server_id": sid, "name": f"nm-{sid}", "url": f"https://h/{sid}"}
        kw[col] = f"{val}-{sid}" if col == "server_id" else val
        db.add(McpServerRegistry(risk_tier="LOW", verdict="LOW", **kw))
    db.commit()
    out = vapi.search_servers(q=q, risk="", source="", limit=30, offset=0, db=db,
                              principal=vapi.Principal(user_id="admin-1", role="admin"))
    got = {h["server_id"].rsplit("-", 1)[-1] for h in out["servers"]}
    assert got == want


def test_org_user_search_is_literal_and_org_scoped(db):
    for email, org_id in [("a_b@x.io", ORG), ("axb@x.io", ORG), ("a_b@y.io", str(uuid.uuid4()))]:
        db.add(User(id=str(uuid.uuid4()), email=email, password_hash="x", org_id=org_id,
                    role="member", created_at=datetime(2026, 12, 22)))
    db.commit()
    got = {u.email for u in _users(db, "a_b").users}
    assert got == {"a_b@x.io"}
