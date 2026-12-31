"""Authenticated write routes refuse an oversized body before parsing it (r11-84).

FastAPI reads and parses a pydantic body before it runs the route's
dependencies, so get_principal / require_admin routes parsed an unauthenticated
body of any size and only then answered 401 (/api/scan: a 10 MB body was read
whole to answer 401). The observable pole: an unauthenticated body one byte over
the default cap is answered 413 (origin/main parses it and answers 401/422),
while a body at the cap still reaches the route and its auth answer unchanged.
"""
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

import app.main as _m  # noqa: E402

c = TestClient(_m.app)
# getattr: so origin/main (no constant) fails on BEHAVIOUR, not on import.
CAP = getattr(_m, "_BODY_CAP_DEFAULT", 1048576)
JSON = {"content-type": "application/json"}

# Mounted write routes whose body is a pydantic model and which run auth as a
# dependency (census r11-84 over app.routes).
AUTHED = [
    ("POST", "/api/scan"),
    ("POST", "/api/ask"),
    ("POST", "/api/decide/shadow"),
    ("POST", "/api/disputes"),
    ("POST", "/api/submit"),
    ("POST", "/api/watchlist"),
    ("POST", "/api/perspectives"),
    ("PUT", "/api/perspectives/1"),
    ("POST", "/api/admin/api-keys"),
    ("POST", "/api/admin/users"),
    ("POST", "/api/admin/disputes/1"),
]


def _body(size: int) -> bytes:
    head = b'{"pad":"'
    tail = b'"}'
    return head + b"x" * (size - len(head) - len(tail)) + tail


def _chunks(body: bytes, n: int = 65536):
    for i in range(0, len(body), n):
        yield body[i:i + n]


@pytest.mark.parametrize("method,path", AUTHED)
def test_over_default_cap_is_refused_unparsed(method, path):
    r = c.request(method, path, content=_body(CAP + 1), headers=JSON)
    assert r.status_code == 413
    assert r.json() == {"detail": "request body too large"}


@pytest.mark.parametrize("method,path", AUTHED)
def test_at_default_cap_reaches_the_route(method, path):
    small = c.request(method, path, content=_body(100), headers=JSON)
    at_cap = c.request(method, path, content=_body(CAP), headers=JSON)
    assert small.status_code != 413
    # The route answers a body at the cap exactly as it answers a small one.
    assert at_cap.status_code == small.status_code


def test_chunked_over_default_cap_is_refused():
    r = c.post("/api/scan", content=_chunks(_body(4 * CAP)), headers=JSON)
    assert r.status_code == 413


def test_large_scan_body_no_longer_read_whole_for_a_401():
    r = c.post("/api/scan", content=_body(10_000_000), headers=JSON)
    assert r.status_code == 413


def test_realistic_scan_config_is_not_refused():
    # 50 entries (MAX_ENTRIES) with long args stays far under the cap.
    entries = ",".join(
        f'"srv{i}":{{"command":"npx","args":["-y","@scope/server-{i}","--opt","{"v" * 400}"]}}'
        for i in range(50))
    cfg = '{"mcpServers":{' + entries + '}}'
    import json
    body = json.dumps({"config": cfg}).encode()
    assert len(body) < CAP // 20
    assert c.post("/api/scan", content=body, headers=JSON).status_code != 413


# --- unchanged --------------------------------------------------------------------

def test_funnel_beacon_keeps_its_204_contract_over_default_cap():
    r = c.post("/api/funnel", content=b'{"event":"x","pad":"' + b"x" * (2 * CAP) + b'"}',
               headers=JSON)
    assert r.status_code == 204


def test_csp_report_keeps_its_204_contract_over_default_cap():
    r = c.post("/api/csp-report", content=_body(2 * CAP),
               headers={"content-type": "application/csp-report"})
    assert r.status_code == 204


def test_get_is_untouched():
    assert c.get("/api/watchlist").status_code != 413


def test_explicit_rows_still_win_over_default():
    assert _m._body_cap_for("/mcp") == 65536
    assert _m._body_cap_for("/auth/login") == CAP                    # retired route: default cap
    assert _m._body_cap_for("/auth/oauth/github/callback") == CAP
    assert _m._body_cap_for("/webhooks/clerk") == 1048576
    assert _m._body_cap_for("/api/scan") == CAP
    assert _m._body_cap_for("/api/funnel") is None
