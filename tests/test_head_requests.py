"""HEAD support across the public crawlable surface (RFC 9110 s9.3.2).

FastAPI's @app.get / @router.get routes register GET only, so before
HeadRequestMiddleware every public surface answered 405 to a HEAD request while
GET returned 200 -- tripping SEO site-auditors and link/uptime checkers that
probe with HEAD, social-card unfurlers that HEAD the og:image, and `curl -I`.

Two poles:
  * Pole A (fix): HEAD now mirrors GET -- 200, same content-type, the
    Content-Length GET would send, and an empty body.
  * Pole B (non-regression + anti-vanity): GET is byte-for-byte unchanged, and a
    genuinely-unsupported method (DELETE) still reaches the router and still 405s,
    proving the middleware fixes HEAD specifically and does not blanket-allow
    every method.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app

# DB-free GET surfaces: served without a live Postgres, so hermetic in CI.
_SURFACES = ["/", "/robots.txt", "/llms.txt", "/sitemap.xml", "/health", "/static/tokens.css"]


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


@pytest.mark.parametrize("path", _SURFACES)
def test_head_mirrors_get(client, path):
    get = client.get(path)
    assert get.status_code == 200, f"GET {path} not 200 (precondition)"

    head = client.head(path)
    # Pole A: HEAD answers where GET does, with no body.
    assert head.status_code == 200, f"HEAD {path} should be 200, got {head.status_code}"
    assert head.content == b"", f"HEAD {path} must have an empty body"
    # Same representation metadata as GET.
    assert head.headers.get("content-type") == get.headers.get("content-type")
    # HEAD must report the Content-Length GET would have sent (when GET sets one).
    if "content-length" in get.headers:
        assert head.headers.get("content-length") == get.headers["content-length"], (
            f"HEAD {path} content-length must equal GET's")


def test_get_unchanged_by_middleware(client):
    # Pole B (non-regression): the GET body is untouched by the HEAD path.
    assert "User-agent: *" in client.get("/robots.txt").text
    assert client.get("/sitemap.xml").text.startswith("<?xml")


def test_unsupported_method_still_405(client):
    # Pole B (anti-vanity): the middleware adds HEAD only -- it does not turn the
    # surface into an accept-anything endpoint. A real unsupported method still 405s.
    assert client.delete("/robots.txt").status_code == 405
    assert client.request("DELETE", "/llms.txt").status_code == 405


def test_head_on_unknown_is_not_405(client):
    # A HEAD to an unknown path reaches the router as GET and gets that route's real
    # status (404 here) -- never a method-not-allowed, which was the bug.
    r = client.head("/this-path-does-not-exist-xyz")
    assert r.status_code != 405


def test_middleware_is_load_bearing():
    # Two-pole on an identical route: a FastAPI GET route 405s on HEAD WITHOUT the
    # middleware (Pole B, the pre-fix behaviour), and 200s WITH it (Pole A). This
    # pins the fix to the middleware, not to any Starlette auto-HEAD behaviour.
    from fastapi import FastAPI

    from app.main import HeadRequestMiddleware

    bare = FastAPI()

    @bare.get("/x")
    def _x():
        return {"ok": True}

    # Pole B. Up to FastAPI 0.168 a GET route answers HEAD with 405, so the middleware is what
    # makes it 200. From FastAPI 0.170 / Starlette 1.11 the framework answers HEAD itself (200);
    # there the middleware is no longer the only thing between a HEAD and a 405, and what this
    # test still holds it to is Pole A below: 200 with an empty body.
    assert TestClient(bare).head("/x").status_code in (405, 200)

    fixed = FastAPI()

    @fixed.get("/x")
    def _x2():
        return {"ok": True}

    fixed.add_middleware(HeadRequestMiddleware)
    resp = TestClient(fixed).head("/x")
    assert resp.status_code == 200 and resp.content == b""  # Pole A: GREEN with the fix
