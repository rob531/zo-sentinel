"""?q= and ?registry_source= ignore surrounding whitespace, and the source ignores case (r11-56).

Prod 2026-12-23, read-only: /servers/search?q=slack&limit=100 returned 100 rows,
q="slack " 77 and q=" slack" 9; registry_source=github returned rows while "GitHub"
and " github" returned 200 with 0 rows. Every stored source is lowercase and no
stored name is padded, so folding the typed value loses nothing.
"""
import os

os.environ.setdefault("APP_JWT_SECRET", "test-secret-at-least-32-bytes-long-xx")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import server_registry_search_api as sapi
from app.db import get_session
from app.models import Base, McpServerRegistry

# Names chosen so a padded needle matches FEWER rows than the trimmed one:
# " slack" only matches "my slack", "slack " only matches "slack bot".
ROWS = [("a", "slack-mcp", "github"), ("b", "my slack", "github"),
        ("c", "slack bot", "npm"), ("d", "other", "glama"), ("e", "real estate mcp", "npm")]


@pytest.fixture()
def client():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    with TS() as s:
        s.add_all([McpServerRegistry(server_id=i, name=n, registry_source=src,
                                     risk_tier="HIGH") for i, n, src in ROWS])
        s.commit()

    def session():
        with TS() as s:
            yield s

    app = FastAPI()
    app.include_router(sapi.router)
    app.dependency_overrides[get_session] = session
    return TestClient(app)


def _ids(resp):
    assert resp.status_code == 200, resp.text
    return sorted(r["server_id"] for r in resp.json()["results"])


@pytest.mark.parametrize("typed", ["slack", " slack", "slack ", "  slack\t", "\nslack\n"])
@pytest.mark.parametrize("param", ["q", "name"])
def test_padded_name_matches_like_trimmed(client, param, typed):
    assert _ids(client.get("/servers/search", params={param: typed})) == ["a", "b", "c"]


def test_interior_space_still_a_phrase(client):
    assert _ids(client.get("/servers/search", params={"q": " real estate "})) == ["e"]


def test_blank_name_does_not_shadow_q(client):
    assert _ids(client.get("/servers/search", params={"name": "   ", "q": "slack"})) == ["a", "b", "c"]


def test_whitespace_only_q_is_no_filter(client):
    # Same as q= (empty): every row, not "names that contain a space".
    assert _ids(client.get("/servers/search", params={"q": "  "})) == ["a", "b", "c", "d", "e"]


@pytest.mark.parametrize("typed", ["github", "GitHub", "GITHUB", " github", "github\t"])
def test_registry_source_ignores_case_and_padding(client, typed):
    assert _ids(client.get("/servers/search", params={"registry_source": typed})) == ["a", "b"]


@pytest.mark.parametrize("typed", ["bogus", "git hub"])
def test_unknown_source_is_still_empty(client, typed):
    assert _ids(client.get("/servers/search", params={"registry_source": typed})) == []


def test_blank_source_is_no_filter(client):
    assert _ids(client.get("/servers/search", params={"registry_source": "  "})) == ["a", "b", "c", "d", "e"]


@pytest.mark.parametrize("typed", [" _ ", " % ", "\t%\t"])
def test_padded_wildcards_stay_literal(client, typed):
    # Trimmed before _like_literal: a padded % or _ still matches only itself (r11-28).
    assert _ids(client.get("/servers/search", params={"q": typed})) == []


def test_fold_units():
    assert sapi._folded_text(None) is None and sapi._folded_text("  ") is None
    assert sapi._folded_text(" a b ") == "a b"
    assert sapi._canonical_source(None) is None and sapi._canonical_source(" ") is None
    assert sapi._canonical_source(" NPM_Official ") == "npm_official"
    # Direct (non-HTTP) callers pass the Query default object, not a str.
    assert sapi._folded_text(object()) is None and sapi._canonical_source(object()) is None
