"""r11-09: redirects built from the request URL keep https behind Fly's TLS-terminating proxy."""
import asyncio

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app.main import ForwardedProtoUpgradeMiddleware, app  # noqa: E402

c = TestClient(app)  # TestClient speaks plain http, like Fly's proxy -> machine hop
HTTPS = {"x-forwarded-proto": "https"}


@pytest.mark.parametrize("path,target", [("/scan/", "/scan"), ("/dispute/", "/dispute"),
                                         ("/badge", "/badge/")])  # /badge = the measured prod case
def test_slash_redirect_behind_tls_proxy_stays_https(path, target):  # Pole A
    r = c.get(path, headers=HTTPS, follow_redirects=False)
    assert r.status_code in (307, 308)
    assert r.headers["location"] == f"https://testserver{target}"

def test_head_slash_redirect_also_stays_https():  # sits outside HeadRequestMiddleware
    r = c.head("/scan/", headers=HTTPS, follow_redirects=False)
    assert r.status_code in (307, 308) and r.headers["location"] == "https://testserver/scan"


@pytest.mark.parametrize("headers", [{}, {"x-forwarded-proto": ""}, {"x-forwarded-proto": "http"},
                                     {"x-forwarded-proto": "httpsx"}, {"x-forwarded-proto": "ftp"}])
def test_no_or_other_proto_leaves_scheme_unchanged(headers):  # degenerate input -> no inference
    r = c.get("/scan/", headers=headers, follow_redirects=False)
    assert r.headers["location"] == "http://testserver/scan"


def test_first_token_wins_and_is_case_insensitive():
    r = c.get("/scan/", headers={"x-forwarded-proto": " HTTPS , http"}, follow_redirects=False)
    assert r.headers["location"] == "https://testserver/scan"
    r = c.get("/scan/", headers={"x-forwarded-proto": "http, https"}, follow_redirects=False)
    assert r.headers["location"] == "http://testserver/scan"


def test_never_downgrades_and_never_touches_client():
    seen = {}

    async def inner(scope, receive, send):
        seen.update(scheme=scope.get("scheme"), client=scope.get("client"))

    mw = ForwardedProtoUpgradeMiddleware(inner)
    base = {"type": "http", "client": ("10.0.0.1", 1),
            "headers": [(b"x-forwarded-proto", b"http"), (b"x-forwarded-for", b"6.6.6.6")]}
    asyncio.run(mw(dict(base, scheme="https"), None, None))
    assert seen == {"scheme": "https", "client": ("10.0.0.1", 1)}  # never downgrades
    asyncio.run(mw(dict(base, scheme="ws", headers=[(b"x-forwarded-proto", b"https")]), None, None))
    assert seen == {"scheme": "wss", "client": ("10.0.0.1", 1)}
    seen.clear()
    asyncio.run(mw({"type": "lifespan"}, None, None))  # non-http scopes pass through untouched
    assert seen == {"scheme": None, "client": None}
