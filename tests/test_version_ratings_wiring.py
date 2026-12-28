"""Per-version ratings through the real page, the real JSON route and the real MCP tool.

Each test drives the wiring itself (render_page, call_tool, the route), on and off, so taking the
wiring out fails a test here."""
from contextlib import contextmanager
from datetime import datetime, timezone

import pytest

import version_ratings as VR

from app import identity
from app import mcp_endpoint as M
from app import public_pages as P
from app import version_ratings_store as S

RECORD = {
    "current": "1.2.0", "registry_removed": False, "registry": "npm", "package": "demo-mcp",
    "ecosystem": "npm", "checked": "2026-12-24",
    "versions": [
        {"version": "1.2.0", "published": "2026-11-01", "installable": True, "standing": "no_report",
         "reason": None, "advisories": []},
        {"version": "1.1.9", "published": "2026-10-01", "installable": False,
         "standing": "reported_compromised", "reason": None,
         "advisories": [{"id": "MAL-2026-0001", "kind": "malicious", "published": "2026-10-02"}]},
    ],
}
MARK = "Reported as compromised in a public advisory"


def view(**kw):
    v = {"server_id": "abc123", "name": "demo-mcp", "url": "https://www.npmjs.com/package/demo-mcp",
         "source": "npm", "description": "Reads your files.", "status": "scored", "tier": "MEDIUM",
         "evidence": 0.71, "axes": {"overall_risk": "MEDIUM", "maintainer_trust": "UNKNOWN_AUTHOR"},
         "scored_at": datetime.now(timezone.utc), "model_version": "v5", "trusted_cap": False,
         "held_back": False}
    v.update(kw)
    return v


def ours(text: str) -> str:
    """The text without the site's fixed notice, which is kept word for word."""
    return text.replace(P.DISCLAIMER, "").lower()


@pytest.fixture
def record(monkeypatch):
    monkeypatch.setattr(S, "for_url", lambda url: (
        {**RECORD, "versions": [dict(e) for e in RECORD["versions"]]}
        if url == "https://www.npmjs.com/package/demo-mcp" and VR.enabled() else None))


@pytest.fixture
def db(monkeypatch):
    """A stand-in for the database: counts sessions, serves one listing and one alias of it."""
    opened = []

    @contextmanager
    def session():
        opened.append(1)
        yield None

    monkeypatch.setattr(P, "_session", session)
    monkeypatch.setattr(P, "_arm_timeout", lambda db, ms: None)
    monkeypatch.setattr(identity, "canonical_info", lambda db, sid: ("abc123" if sid == "alias9" else sid, True))
    monkeypatch.setattr(identity, "canonical_of", lambda db, sid: "abc123" if sid == "alias9" else sid)
    monkeypatch.setattr(P, "load_public_view", lambda db, sid: view() if sid == "abc123" else None)
    return opened


def test_real_page_shows_the_section_only_when_switched_on(monkeypatch, record):
    monkeypatch.delenv("VERSION_RATINGS", raising=False)
    off = P.render_page(view())
    assert MARK not in off and "/versions/abc123" not in off
    monkeypatch.setenv("VERSION_RATINGS", "1")
    on = P.render_page(view())
    assert MARK in on and 'href="/versions/abc123"' in on and "MAL-2026-0001" in on
    assert "That is not a finding that it is safe." in on
    assert "malicious" not in ours(on).replace("is malicious", "")      # the page's own fixed wording aside
    assert MARK not in P.render_page(view(url="https://github.com/demo/server"))


def test_real_tool_answers_for_a_version_only_when_switched_on(monkeypatch, record, db):
    monkeypatch.delenv("VERSION_RATINGS", raising=False)
    off = M.call_tool("get_assessment", {"server_id": "abc123", "version": "1.1.9"})
    assert "version_assessment" not in off["structuredContent"]
    assert "For the version asked about" not in off["content"][0]["text"]
    monkeypatch.setenv("VERSION_RATINGS", "1")
    plain = M.call_tool("get_assessment", {"server_id": "abc123"})
    assert "version_assessment" not in plain["structuredContent"]
    on = M.call_tool("get_assessment", {"server_id": "alias9", "version": "1.1.9"})     # an alias id
    va = on["structuredContent"]["version_assessment"]
    assert va["answer"] == "rated" and va["tier"] == "CRITICAL" and va["listing_tier"] == "MEDIUM"
    text = on["content"][0]["text"]
    assert "For the version asked about: " in text and "MAL-2026-0001" in text and "malicious" not in ours(text)
    assert text.startswith("demo-mcp") or "MEDIUM" in text              # the listing's own rating still leads
    bad = M.call_tool("get_assessment", {"server_id": "abc123", "version": "<script>alert(1)</script>"})
    assert bad["structuredContent"]["version_assessment"]["answer"] == "not_a_version"
    assert "<script>" not in bad["content"][0]["text"]


def test_json_route_off_is_a_plain_404_and_reads_no_database(monkeypatch, record, db):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from app.main import app
    c = TestClient(app)
    monkeypatch.delenv("VERSION_RATINGS", raising=False)
    r = c.get("/versions/abc123")
    unknown = c.get("/no-such-path-here")
    assert r.status_code == 404 and r.json() == unknown.json() and r.headers["cache-control"] == "no-store"
    assert db == []


def test_json_route_on(monkeypatch, record, db):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from app.main import app
    c = TestClient(app)
    monkeypatch.setenv("VERSION_RATINGS", "1")
    r = c.get("/versions/abc123")
    body = r.json()
    assert r.status_code == 200 and body["package"] == "demo-mcp" and body["server_id"] == "abc123"
    assert body["disclaimer"] == P.DISCLAIMER and "malicious" not in ours(r.text)
    assert [v["tier"] for v in body["versions"] if v["version"] == "1.1.9"] == ["CRITICAL"]
    assert c.get("/versions/alias9").json()["server_id"] == "abc123"     # one server, one record
    one = c.get("/versions/abc123", params={"version": "1.1.9"}).json()
    assert one["answer"] == "rated" and one["tier"] == "CRITICAL"
    assert c.get("/versions/abc123", params={"version": "<script>"}).json()["answer"] == "not_a_version"
    assert c.get("/versions/nope99").status_code == 404


def test_published_tool_list_offers_the_argument_while_the_deployed_switch_is_on():
    # The argument is in the TOOLS literal exactly when fly.toml switches the feature on.
    from pathlib import Path
    fly = (Path(__file__).resolve().parents[1] / "fly.toml").read_text(encoding="utf-8")
    on = any(ln.split("#", 1)[0].replace(" ", "") == 'VERSION_RATINGS="1"' for ln in fly.splitlines())
    tool = next(t for t in M.TOOLS if t["name"] == "get_assessment")
    assert ("version" in tool["inputSchema"]["properties"]) is on
    assert tool["inputSchema"]["required"] == ["server_id"]
