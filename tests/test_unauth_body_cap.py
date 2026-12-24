"""Unauthenticated body-parsing routes refuse an oversized body before parsing it (r11-82).

POST /mcp read `await request.body()` uncapped, and /auth/register|login|refresh and
/auth/oauth/{provider}/callback take pydantic bodies the framework parses whole.
One large unauthenticated POST could OOM a <1 GB worker (the r11-79 /api/funnel
defect on five more routes). The observable pole: a body one byte over the cap is
answered 413 and never reaches the handler (origin/main parses it and answers
200 / 422), while a body at the cap still reaches the handler unchanged.
"""
import json

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

import app.main as _m  # noqa: E402

c = TestClient(_m.app)
# getattr: so origin/main (no constants) fails on BEHAVIOUR, not on import.
_CAPS = getattr(_m, "_BODY_CAPS", {"/mcp": 65536, "/auth/register": 16384,
                                    "/auth/login": 16384, "/auth/refresh": 16384})
_OAUTH_CAP = 16384
JSON = {"content-type": "application/json"}


def _mcp_body(size: int) -> bytes:
    """A valid JSON-RPC message of exactly `size` bytes (padding in an extra field)."""
    head = b'{"jsonrpc":"2.0","id":1,"method":"zz/nope","pad":"'
    tail = b'"}'
    return head + b"x" * (size - len(head) - len(tail)) + tail


def _auth_body(size: int) -> bytes:
    """Valid JSON that fails model validation (no DB is reached) of exactly `size` bytes."""
    head = b'{"pad":"'
    tail = b'"}'
    return head + b"x" * (size - len(head) - len(tail)) + tail


def _chunks(body: bytes, n: int = 4096):
    for i in range(0, len(body), n):
        yield body[i:i + n]


# --- /mcp ----------------------------------------------------------------------

def test_mcp_small_request_reaches_handler():
    r = c.post("/mcp", content=_mcp_body(200), headers=JSON)
    assert r.status_code == 200
    assert r.json()["error"]["code"] == -32601  # the handler ran and answered


def test_mcp_body_at_cap_reaches_handler():
    cap = _CAPS["/mcp"]
    r = c.post("/mcp", content=_mcp_body(cap), headers=JSON)
    assert r.status_code == 200
    assert r.json()["error"]["code"] == -32601


def test_mcp_body_over_cap_is_refused_unparsed():
    cap = _CAPS["/mcp"]
    r = c.post("/mcp", content=_mcp_body(cap + 1), headers=JSON)
    assert r.status_code == 413
    assert r.json() == {"detail": "request body too large"}


def test_mcp_large_body_is_refused():
    r = c.post("/mcp", content=_mcp_body(2_000_000), headers=JSON)
    assert r.status_code == 413


def test_mcp_chunked_over_cap_without_content_length_is_refused():
    cap = _CAPS["/mcp"]
    r = c.post("/mcp", content=_chunks(_mcp_body(4 * cap)), headers=JSON)
    assert r.status_code == 413


def test_mcp_chunked_within_cap_reaches_handler():
    r = c.post("/mcp", content=_chunks(_mcp_body(20000), 1000), headers=JSON)
    assert r.status_code == 200
    assert r.json()["error"]["code"] == -32601


def test_mcp_garbage_content_length_is_refused():
    r = c.post("/mcp", content=b"{}", headers={**JSON, "content-length": "abc"})
    assert r.status_code in (400, 413)


# --- /auth/* --------------------------------------------------------------------

@pytest.mark.parametrize("path", ["/auth/register", "/auth/login", "/auth/refresh"])
def test_auth_small_body_reaches_validation(path):
    r = c.post(path, content=_auth_body(100), headers=JSON)
    assert r.status_code == 422  # parsed and validated by the route


@pytest.mark.parametrize("path", ["/auth/register", "/auth/login", "/auth/refresh"])
def test_auth_body_at_cap_reaches_validation(path):
    r = c.post(path, content=_auth_body(_CAPS[path]), headers=JSON)
    assert r.status_code == 422


@pytest.mark.parametrize("path", ["/auth/register", "/auth/login", "/auth/refresh"])
def test_auth_body_over_cap_is_refused_unparsed(path):
    r = c.post(path, content=_auth_body(_CAPS[path] + 1), headers=JSON)
    assert r.status_code == 413


@pytest.mark.parametrize("path", ["/auth/register", "/auth/login", "/auth/refresh"])
def test_auth_chunked_over_cap_is_refused(path):
    r = c.post(path, content=_chunks(_auth_body(4 * _CAPS[path])), headers=JSON)
    assert r.status_code == 413


def test_oauth_callback_over_cap_is_refused():
    r = c.post("/auth/oauth/github/callback", content=_auth_body(_OAUTH_CAP + 1), headers=JSON)
    assert r.status_code == 413


def test_oauth_callback_small_body_reaches_validation():
    r = c.post("/auth/oauth/github/callback", content=_auth_body(100), headers=JSON)
    assert r.status_code == 422


def test_declared_length_over_cap_is_refused_before_reading():
    """ASGI level: a Content-Length over the cap is answered 413 and receive() is never called."""
    import asyncio

    mw_cls = getattr(_m, "BodyCapMiddleware", None)
    assert mw_cls is not None, "no BodyCapMiddleware on this build"

    async def inner(scope, receive, send):  # must not run
        raise AssertionError("app reached")

    async def receive():
        raise AssertionError("body was read")

    sent = []

    async def send(msg):
        sent.append(msg)

    scope = {"type": "http", "method": "POST", "path": "/mcp",
             "headers": [(b"content-length", str(_CAPS["/mcp"] + 1).encode())]}
    asyncio.run(mw_cls(inner)(scope, receive, send))
    assert sent[0]["status"] == 413


def _run_mw(scope, messages):
    import asyncio

    mw_cls = getattr(_m, "BodyCapMiddleware", None)
    assert mw_cls is not None, "no BodyCapMiddleware on this build"
    reached, sent, it = [], [], iter(messages)

    async def inner(scope, receive, send):
        reached.append(await receive())
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    async def receive():
        return next(it)

    async def send(msg):
        sent.append(msg)

    asyncio.run(mw_cls(inner)(scope, receive, send))
    return reached, sent


def test_root_path_mount_is_still_capped():
    cap = _CAPS["/mcp"]
    scope = {"type": "http", "method": "POST", "path": "/v1/mcp", "root_path": "/v1", "headers": []}
    reached, sent = _run_mw(scope, [{"type": "http.request", "body": b"x" * (cap + 1), "more_body": False}])
    assert not reached and sent[0]["status"] == 413


def test_negative_content_length_is_refused():
    scope = {"type": "http", "method": "POST", "path": "/mcp", "headers": [(b"content-length", b"-10")]}
    reached, sent = _run_mw(scope, [])
    assert not reached and sent[0]["status"] == 413


def test_disconnect_mid_body_still_answers():
    """An outer BaseHTTPMiddleware raises 'No response returned.' if nothing is sent."""
    scope = {"type": "http", "method": "POST", "path": "/mcp", "headers": []}
    reached, sent = _run_mw(scope, [{"type": "http.request", "body": b"{", "more_body": True},
                                    {"type": "http.disconnect"}])
    assert not reached and sent and sent[0]["type"] == "http.response.start"


def test_within_cap_body_is_replayed_unchanged():
    body = b'{"jsonrpc":"2.0","id":1,"method":"ping"}'
    scope = {"type": "http", "method": "POST", "path": "/mcp", "headers": []}
    reached, sent = _run_mw(scope, [{"type": "http.request", "body": body[:10], "more_body": True},
                                    {"type": "http.request", "body": body[10:], "more_body": False}])
    assert reached == [{"type": "http.request", "body": body, "more_body": False}]
    assert sent[0]["status"] == 200


# --- untouched paths --------------------------------------------------------------

def test_funnel_keeps_its_own_cap_semantics():
    # /api/funnel is not in the middleware table: oversized stays 204 (handler-side cap).
    r = c.post("/api/funnel", content=b'{"event":"x","pad":"' + b"x" * 100000 + b'"}',
               headers=JSON)
    assert r.status_code == 204


def test_get_on_capped_path_untouched():
    assert c.get("/mcp").status_code != 413


def test_unknown_path_under_default_cap_is_not_refused():
    # Since r11-84 an unlisted path gets the 1 MiB default; 200 KB stays under it.
    r = c.post("/api/zz-not-a-route", content=b"x" * 200000, headers=JSON)
    assert r.status_code != 413
