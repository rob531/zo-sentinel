"""r11-29: config-scan identity and org search match %, _ and \\ literally.

/api/scan promises DETERMINISTIC identity ("never fuzzy; an entry we can't
identify is reported as UNKNOWN, not guessed at"), but its exact-name fallback
bound the caller's config key as a LIKE pattern: a key "%" matched the first
registry row and "my_srv" matched "my-srv", so an unknown server was reported
with another server's verdict. The candidate prefilter had the same hole: an
"_" in a repo name widened the bounded candidate set with non-matches until the
true server fell outside the limit and a known server read UNKNOWN.
org_entity_search_api /servers and /users bound q the same way (r11-28 STILL_OPEN).
"""
import os

os.environ.setdefault("APP_JWT_SECRET", "test-secret-at-least-32-bytes-long-xx")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "sqlite://")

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


def _srv(db, sid, name, url=None):
    db.add(McpServerRegistry(server_id=sid, name=name, url=url,
                             risk_tier="LOW", verdict="LOW"))


# --- /api/scan exact-name fallback --------------------------------------------

@pytest.mark.parametrize("key", ["%", "_", "%%", "my_srv", "MY_SRV", "my%"])
def test_wildcard_config_key_is_unknown_not_another_server(db, key):
    _srv(db, "s-dash", "my-srv")
    _srv(db, "s-other", "zeta")
    db.commit()
    assert scan._resolve_registry_server(db, key, None) is None


def test_backslash_key_matches_only_itself(db):
    _srv(db, "s-a", "ab")
    _srv(db, "s-bs", "a\\b")
    db.commit()
    row = scan._resolve_registry_server(db, "a\\b", None)
    assert row is not None and row.server_id == "s-bs"
    assert scan._resolve_registry_server(db, "a\\", None) is None


@pytest.mark.parametrize("key", ["my_srv", "My_Srv", "50%off"])
def test_literal_name_still_matches_case_insensitively(db, key):
    _srv(db, "s-dash", "my-srv")
    _srv(db, "s-under", "my_srv")
    _srv(db, "s-pct", "50%OFF")
    _srv(db, "s-50", "50xoff")
    db.commit()
    row = scan._resolve_registry_server(db, key, None)
    want = "s-pct" if key == "50%off" else "s-under"
    assert row is not None and row.server_id == want


@pytest.mark.parametrize("key", ["", "   "])
def test_blank_key_is_unknown(db, key):
    _srv(db, "s-blank", "")
    _srv(db, "s-sp", "   ")
    db.commit()
    assert scan._resolve_registry_server(db, key, None) is None


# --- /api/scan candidate prefilter crowd-out ------------------------------------

def test_underscore_repo_is_not_crowded_out_of_the_candidate_limit(db):
    hint = "https://github.com/acme/my_tool"
    assert any("_" in t for t in scan._candidate_like_tokens(hint, {scan.repo_key(hint)}))
    for i in range(scan._SCAN_CANDIDATE_LIMIT + 10):  # each matches %acme/my_tool% unescaped
        _srv(db, f"noise-{i:04d}", f"myxtool-{i}", f"https://github.com/acme/myxtool-{i}")
    _srv(db, "s-true", "acme tool", hint)
    db.commit()
    row = scan._resolve_registry_server(db, "acme-tool-entry", hint)
    assert row is not None and row.server_id == "s-true"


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


def test_org_user_search_is_literal_and_org_scoped(db):
    for email, org_id in [("a_b@x.io", ORG), ("axb@x.io", ORG), ("a_b@y.io", str(uuid.uuid4()))]:
        db.add(User(id=str(uuid.uuid4()), email=email, password_hash="x", org_id=org_id,
                    role="member", created_at=datetime(2026, 12, 22)))
    db.commit()
    got = {u.email for u in _users(db, "a_b").users}
    assert got == {"a_b@x.io"}
