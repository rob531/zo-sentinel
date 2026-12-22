"""/servers/search pages with a keyset cursor (r11-45).

Prod 2026-12-22, read-only: /servers/search?q=slack, &page=2 and &offset=50 all returned
the same 10 rows and count=10. Nothing past the first page could be reached. The
response now carries next_cursor, and ?after=<next_cursor> resumes strictly after the
last row read in the order (assessed first, then server_id).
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

# 7 assessed + 6 unassessed (None, blank, sentinel, unassessed), interleaved keys.
ROWS = [("k01", "HIGH"), ("k02", None), ("k03", "LOW"), ("k04", "unassessed"),
        ("k05", "MEDIUM"), ("k06", "pending"), ("k07", "CRITICAL"), ("k08", ""),
        ("k09", "HIGH"), ("k10", None), ("k11", "LOW"), ("k12", "unassessed"),
        ("k13", "HIGH")]
ASSESSED = [k for k, t in ROWS if t in ("HIGH", "LOW", "MEDIUM", "CRITICAL")]
UNASSESSED = [k for k, t in ROWS if k not in ASSESSED]
ORDER = ASSESSED + UNASSESSED


@pytest.fixture()
def client():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    with TS() as s:
        s.add_all([McpServerRegistry(server_id=i, name=f"pg {i}", registry_source="npm",
                                     risk_tier=t) for i, t in ROWS])
        s.add(McpServerRegistry(server_id="zz", name="other", registry_source="npm",
                                risk_tier="HIGH"))
        s.commit()

    def session():
        with TS() as s:
            yield s

    app = FastAPI()
    app.include_router(sapi.router)
    app.dependency_overrides[get_session] = session
    return TestClient(app)


def _walk(client, limit, **params):
    seen, pages, after = [], 0, None
    while True:
        p = dict(q="pg", limit=limit, **params)
        if after:
            p["after"] = after
        r = client.get("/servers/search", params=p)
        assert r.status_code == 200, r.text
        body = r.json()
        seen += [x["server_id"] for x in body["results"]]
        pages += 1
        after = body.get("next_cursor")
        assert pages < 50, "cursor never ended"
        if not after:
            return seen, pages


@pytest.mark.parametrize("limit", [1, 2, 3, 5, 7, 8, 12, 13, 100])
def test_walk_visits_every_match_once_in_order(client, limit):
    seen, pages = _walk(client, limit)
    assert seen == ORDER
    assert pages == max(1, -(-len(ORDER) // limit))


def test_first_page_unchanged_and_names_its_cursor(client):
    body = client.get("/servers/search", params={"q": "pg", "limit": 3}).json()
    assert [x["server_id"] for x in body["results"]] == ORDER[:3]
    assert body["count"] == 3
    assert sapi._parse_cursor(body["next_cursor"]) == ("a", ORDER[2])


def test_last_page_has_no_cursor(client):
    body = client.get("/servers/search", params={"q": "pg", "limit": 100}).json()
    assert body["count"] == len(ORDER) and body["next_cursor"] is None


def test_cursor_crosses_into_the_unassessed_read(client):
    n = len(ASSESSED)
    body = client.get("/servers/search", params={"q": "pg", "limit": n}).json()
    assert sapi._parse_cursor(body["next_cursor"]) == ("a", ASSESSED[-1])
    nxt = client.get("/servers/search", params={"q": "pg", "limit": 2,
                                                 "after": body["next_cursor"]}).json()
    assert [x["server_id"] for x in nxt["results"]] == UNASSESSED[:2]
    assert sapi._parse_cursor(nxt["next_cursor"]) == ("u", UNASSESSED[1])


def test_walk_with_tier_filter(client):
    seen, _ = _walk(client, 1, risk_tier="high")
    assert seen == ["k01", "k09", "k13"]


@pytest.mark.parametrize("bad", ["x:k01", "k01", "a:", ":k01", "a:k\x0001", "a:k01"])
def test_malformed_cursor_is_400_not_page_one(client, bad):
    r = client.get("/servers/search", params={"q": "pg", "after": bad})
    assert r.status_code == 400, r.text


def test_empty_cursor_is_first_page(client):
    r = client.get("/servers/search", params={"q": "pg", "limit": 2, "after": ""})
    assert [x["server_id"] for x in r.json()["results"]] == ORDER[:2]


def test_cursor_past_the_end_is_empty(client):
    body = client.get("/servers/search", params={"q": "pg",
                                                 "after": sapi._seal_cursor("u", "zzzz")}).json()
    assert body["results"] == [] and body["next_cursor"] is None


def test_cursor_is_opaque_and_tamper_evident(client):
    c = client.get("/servers/search", params={"q": "pg", "limit": 3}).json()["next_cursor"]
    assert ORDER[2] not in c and not c.startswith(("a:", "u:"))
    flipped = c[:-6] + ("A" if c[-6] != "A" else "B") + c[-5:]
    r = client.get("/servers/search", params={"q": "pg", "after": flipped})
    assert r.status_code == 400, r.text


def test_cursor_sealed_under_another_secret_is_rejected(client, monkeypatch):
    c = client.get("/servers/search", params={"q": "pg", "limit": 3}).json()["next_cursor"]
    monkeypatch.setattr(sapi.settings, "JWT_SECRET", "another-secret-at-least-32-bytes-long")
    r = client.get("/servers/search", params={"q": "pg", "after": c})
    assert r.status_code == 400, r.text
