"""/s/<id>/ with a trailing slash redirects to /s/<id> instead of a 404.

Measured live 2026-12-22 04:2xZ: /roadmap/, /scan/, /dispute/, /disclaimer/ and
/perspectives/ all 307 to their slashless form, but /s/00039940ab2fd31b/ answered
404 while /s/00039940ab2fd31b is a 200 page. Ids may contain "/", so the fallback
runs only after the exact id found nothing, and only to a page that resolves.
v2 closes Argon's QA-20261222T042430Z-26860 catches: dot-segment escape, a
canonical-ending-in-"/" loop, 301-then-404 on unknown ids, a publicly cached
reflected query, and the test holes it listed.
"""
import pytest
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient

from app import public_pages as P

PAGES = {"abc123", "x/y", "ends/", "canon1", "..", "."}
# id -> (canonical, settled); anything absent resolves to itself, settled.
CANON = {"alias1": ("canon1", True), "alias2": ("canon1", False), "loop_id": ("loop_id/", True)}


@pytest.fixture
def lookups():
    return []


@pytest.fixture
def client(monkeypatch, lookups):
    import app.identity as I

    class _DB:
        bind = None

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def view(db, sid):
        lookups.append(sid)
        return {"server_id": sid} if sid in PAGES else None

    monkeypatch.setattr(P, "_session", lambda: _DB())
    monkeypatch.setattr(P, "_limited", lambda request: None)
    monkeypatch.setattr(P, "load_public_view", view)
    monkeypatch.setattr(P, "render_page", lambda v: "PAGE:" + v["server_id"])
    monkeypatch.setattr(I, "canonical_info", lambda db, sid: CANON.get(sid, (sid, True)))
    monkeypatch.setattr(I, "also_listed", lambda db, sid: [])
    a = FastAPI()
    a.include_router(P.router)
    return TestClient(a)


def test_trailing_slash_redirects_to_slashless_page(client):
    r = client.get("/s/abc123/", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/s/abc123"
    assert r.headers["cache-control"] == "public, max-age=600"
    assert client.get("/s/abc123/").text == "PAGE:abc123"


def test_query_kept_but_never_publicly_cached(client):
    r = client.get("/s/abc123///?ref=x", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/s/abc123?ref=x"
    assert r.headers["cache-control"] == "no-store"


def test_slash_in_id_is_percent_encoded_same_origin_and_lands(client):
    r = client.get("/s/x/y/", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/s/x%2Fy"
    assert client.get("/s/x/y/").text == "PAGE:x/y"
    for p in ("/s//evil.com/", "/s/https://evil.com/"):
        loc = client.get(p, follow_redirects=False).headers.get("location", "/s/")
        assert loc.startswith("/s/") and not loc.startswith("//")


def test_real_id_ending_in_slash_keeps_its_own_page(client):
    r = client.get("/s/ends/", follow_redirects=False)
    assert r.status_code == 200 and r.text == "PAGE:ends/"


def test_unknown_id_is_a_direct_404_not_301_then_404(client):
    assert client.get("/s/nope/", follow_redirects=False).status_code == 404
    assert client.get("/s/nope", follow_redirects=False).status_code == 404
    assert client.get("/s///", follow_redirects=False).status_code == 404


def test_dot_segments_never_escape_s(client):
    for p in ("/s/%2e%2e/", "/s/%2e/", "/s/a/%2e%2e/"):
        assert client.get(p, follow_redirects=False).status_code == 404, p


def test_dot_segments_refused_at_the_helper(monkeypatch):
    # The HTTP client may normalise %2e%2e before routing, so pin the guard
    # directly: ".." and "." have pages in PAGES, yet no redirect is offered.
    monkeypatch.setattr(P, "load_public_view", lambda db, sid: {"server_id": sid})
    same = lambda db, sid: (sid, True)  # noqa: E731
    for sid in ("../", "./", "a/../", "../a/"):
        assert P._slashless_target(None, sid, same) is None, sid
    assert P._slashless_target(None, "x/", lambda db, sid: ("..", True)) is None
    assert P._slashless_target(None, "abc/", same) == ("abc", True)


def test_canonical_ending_in_slash_cannot_loop(client):
    # loop_id's canonical is "loop_id/", which has no page: one hop, then a 404.
    r = client.get("/s/loop_id", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/s/loop_id%2F"
    assert client.get("/s/loop_id%2F", follow_redirects=False).status_code == 404


def test_alias_with_slash_is_one_hop_with_its_settled_status(client):
    r = client.get("/s/alias1/", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/s/canon1"
    r = client.get("/s/alias2/?utm=1", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/s/canon1?utm=1"
    assert r.headers["cache-control"] == "no-store"


def test_rate_limit_applies_before_the_redirect(client, monkeypatch):
    monkeypatch.setattr(P, "_limited", lambda request: PlainTextResponse("slow", status_code=429))
    assert client.get("/s/abc123/", follow_redirects=False).status_code == 429


def test_exact_page_does_one_lookup(client, lookups):
    assert client.get("/s/abc123", follow_redirects=False).text == "PAGE:abc123"
    assert lookups == ["abc123"]
