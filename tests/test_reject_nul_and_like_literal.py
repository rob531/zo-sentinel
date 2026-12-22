"""r11-28: a NUL byte in the URL is a 400, not a 500; search matches %, _ and \\ literally.

Prod 2026-12-22: /servers/search?q=%00 (and ?registry_source / ?risk_tier) and
/entity/%00 answered HTTP 500, because psycopg refuses U+0000 with a ValueError
that nothing maps. q=_ returned names with no underscore and q=50% returned any
name containing "50", because the search bound the caller's text as a LIKE pattern.
"""
import os

os.environ.setdefault("APP_JWT_SECRET", "test-secret-at-least-32-bytes-long-xx")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest

pytest.importorskip("fastapi")
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import server_registry_search_api as sapi  # noqa: E402
from app.db import get_session  # noqa: E402
from app.models import Base, McpServerRegistry  # noqa: E402


# --- NUL guard ---------------------------------------------------------------

class _PgLikeSession:
    """Stands in for a psycopg session: binding a NUL raises ValueError (not a DBAPI error)."""

    def query(self, *a, **k):
        raise ValueError("A string literal cannot contain NUL (0x00) characters.")


def _router_app(with_guard: bool):
    from app.main import RejectNulMiddleware

    app = FastAPI()
    app.include_router(sapi.router)
    app.dependency_overrides[get_session] = lambda: _PgLikeSession()
    if with_guard:
        app.add_middleware(RejectNulMiddleware)
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("param", ["q", "name", "registry_source", "risk_tier"])
def test_nul_reaching_postgres_was_a_500_and_is_now_a_400(param):
    url = f"/servers/search?{param}=a%00b"
    assert _router_app(with_guard=False).get(url).status_code == 500  # Pole B: the prod bug
    r = _router_app(with_guard=True).get(url)  # Pole A
    assert r.status_code == 400
    assert r.json() == {"detail": "the URL must not contain a NUL (%00) byte"}


@pytest.fixture(scope="module")
def full():
    from app.main import app

    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("url", [
    "/servers/search?q=%00", "/servers/search?registry_source=%00",
    "/servers/search?risk_tier=%00", "/entity/%00", "/s/abc%00", "/health?x=%00",
    "/servers/search?q=%2500x%00",  # a literal "%00" text plus a real NUL
])
def test_full_app_refuses_a_nul_anywhere_in_path_or_query(full, url):
    r = full.get(url, follow_redirects=False)
    assert r.status_code == 400, (url, r.status_code, r.text)
    assert "abc" not in r.text  # nothing from the request is echoed


def test_head_with_nul_is_refused_too(full):
    r = full.head("/servers/search?q=%00")
    assert r.status_code == 400 and r.content == b""


def test_the_400_carries_cors_headers(full):
    # Innermost placement: CORS wraps the guard, so a cross-origin caller can read the 400.
    r = full.get("/servers/search?q=%00", headers={"origin": "https://ai-assaymark.ai"})
    assert r.status_code == 400
    assert r.headers.get("access-control-allow-origin")


def test_head_branch_sends_no_body_when_reached_directly():
    import asyncio
    from app.main import RejectNulMiddleware

    sent = []

    async def send(m):
        sent.append(m)

    async def inner(scope, receive, send):  # must not be reached
        raise AssertionError("route ran")

    scope = {"type": "http", "method": "HEAD", "path": "/x", "raw_path": b"/x",
             "query_string": b"q=%00", "headers": []}
    asyncio.run(RejectNulMiddleware(inner)(scope, None, send))
    assert sent[0]["status"] == 400 and sent[1]["body"] == b""


def test_percent_encoded_nul_in_raw_path_only_is_refused():
    import asyncio
    from app.main import RejectNulMiddleware

    sent = []

    async def send(m):
        sent.append(m)

    async def inner(scope, receive, send):
        raise AssertionError("route ran")

    scope = {"type": "http", "method": "GET", "path": "/entity/", "raw_path": b"/entity/%00",
             "query_string": b"", "headers": []}
    asyncio.run(RejectNulMiddleware(inner)(scope, None, send))
    assert sent[0]["status"] == 400


def test_text_that_merely_looks_like_nul_is_served(full):
    # "%2500" decodes to the 3 characters "%00", not a NUL byte.
    assert full.get("/health?x=%2500").status_code == 200
    assert full.get("/health").status_code == 200


def test_bodies_are_not_inspected(full):
    # A NUL inside a POST body is the route's business (webhooks are signed bodies).
    r = full.post("/api/funnel", json={"event": "a\u0000b"})
    assert r.status_code == 204


# --- LIKE literal ------------------------------------------------------------

@pytest.fixture()
def search():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    with TS() as s:
        s.add_all([
            McpServerRegistry(server_id="plain", name="weather tools"),
            McpServerRegistry(server_id="under", name="my_server"),
            McpServerRegistry(server_id="fifty", name="50 shades"),
            McpServerRegistry(server_id="pct", name="save 50% now"),
            McpServerRegistry(server_id="slash", name="C:\\tools mcp"),
        ])
        s.commit()

    def session():
        with TS() as s:
            yield s

    app = FastAPI()
    app.include_router(sapi.router)
    app.dependency_overrides[get_session] = session
    return TestClient(app, raise_server_exceptions=False)


def _ids(r):
    assert r.status_code == 200, r.text
    return {x["server_id"] for x in r.json()["results"]}


@pytest.mark.parametrize("q,want", [
    ("_", {"under"}),            # was: every row
    ("50%", {"pct"}),            # was: fifty + pct
    ("%", {"pct"}),              # was: every row
    ("\\", {"slash"}),           # a trailing backslash is text, not an escape
    ("c:\\t", {"slash"}),        # ILIKE stays case-insensitive
    ("y_s", {"under"}),
    ("weather", {"plain"}),      # ordinary text is unchanged
])
def test_search_matches_the_typed_text_literally(search, q, want):
    assert _ids(search.get("/servers/search", params={"q": q, "limit": 100})) == want


def test_like_literal_escapes_the_escape_first():
    assert sapi._like_literal("a\\%_b") == "a\\\\\\%\\_b"
