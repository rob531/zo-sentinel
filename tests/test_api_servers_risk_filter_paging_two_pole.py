"""/api/servers?risk=X fills its page and returns a next_offset cursor (r11-267).

The risk prefilter matches any overall_risk row of that label (old rows and other models too), then
the published-tier post-filter drops listings whose served tier is no longer X. A page of `limit`
prefiltered rows therefore came back short, and the /app Explore view disabled "next" whenever a
page held fewer than 25 rows. On prod (2026-12-26) every sampled risk=CRITICAL page was short
(21-28 of 30, 10/10 pages), so Explore showed about one page of the tier and hid the rest.

Pole A (fix): every page but the last is full, next_offset walks the whole tier with no repeats and
no gaps, then turns None, and so does the keyset cursor next_after (deep OFFSETs flip the prod
plan past the read budget); the unfiltered browse keeps limit-sized reads and a cursor; the SPA
pages on next_after. Pole B (origin/main): page 1 is short and there is no cursor -> RED.
"""
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry

import verdict_breakdown_api as V

MV = "v3.4_test"
T0 = datetime(2026, 12, 1)


@pytest.fixture
def client(monkeypatch):
    for k in ("SERVING_FULL_MODEL_ALLOWLIST", "IDENTITY_RESOLVE", "UNRATED_DISPLAY"):
        monkeypatch.delenv(k, raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    n = 0
    crit = []
    # 60 listings that were once CRITICAL. Every third one is still CRITICAL; the rest were
    # rescored LOW by a newer model, so the prefilter fetches them and the post-filter drops them.
    for i in range(60):
        sid = f"s{i:03d}"
        still = i % 3 == 0
        crit += [sid] if still else []
        db.add(McpServerRegistry(server_id=sid, name=f"server {sid}", registry_source="x",
                                 url="https://example.com/" + sid, scan_count=1))
        rows = [("CRITICAL", T0, "v3.0_test")] + (
            [] if still else [("LOW", T0 + timedelta(days=1), MV)])
        for label, at, mv in rows:
            for axis in ("overall_risk", "maintainer_trust"):
                n += 1
                db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=axis, label=label,
                                       label_index=3, p_top=0.9, model_version=mv, scored_at=at))
    db.commit()
    app = FastAPI()
    app.include_router(V.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[V.get_principal] = lambda: V.Principal(user_id="t", role="admin")
    c = TestClient(app)
    c.crit = crit
    return c


def test_risk_page_is_full_and_has_a_cursor(client):
    j = client.get("/api/servers?risk=CRITICAL&limit=5").json()
    assert j["count"] == 5, j
    assert all(h["published_overall_risk"] == "CRITICAL" for h in j["servers"])
    assert j["next_offset"] is not None


def test_cursor_walks_the_whole_tier_once(client):
    seen, off, pages = [], 0, 0
    while off is not None:
        j = client.get(f"/api/servers?risk=CRITICAL&limit=5&offset={off}").json()
        assert all(h["published_overall_risk"] == "CRITICAL" for h in j["servers"])
        if j["next_offset"] is not None:
            assert j["count"] == 5, j      # only the last page may be short
            assert j["next_offset"] > off
        seen += [h["server_id"] for h in j["servers"]]
        off = j["next_offset"]; pages += 1
        assert pages < 20
    assert seen == client.crit           # every still-CRITICAL listing, in order, once


def test_keyset_cursor_walks_the_whole_tier_once(client):
    seen, after, pages = [], "", 0
    while after is not None:
        j = client.get(f"/api/servers?risk=CRITICAL&limit=5&after={after}").json()
        if j["next_after"] is not None:
            assert j["count"] == 5, j
            assert after == "" or j["next_offset"] is None   # an `after` call: keyset only
        seen += [h["server_id"] for h in j["servers"]]
        after = j["next_after"]; pages += 1
        assert pages < 20
    assert seen == client.crit


def test_offset_and_keyset_cursors_agree(client):
    j = client.get("/api/servers?risk=CRITICAL&limit=5&offset=7").json()
    k = client.get(f"/api/servers?risk=CRITICAL&limit=5&offset={j['next_offset']}").json()
    m = client.get(f"/api/servers?risk=CRITICAL&limit=5&after={j['next_after']}").json()
    assert k["servers"] == m["servers"] and k["count"] == 5


def test_whole_tier_in_one_page_has_no_cursor(client):
    j = client.get("/api/servers?risk=CRITICAL&limit=100").json()
    assert j["count"] == len(client.crit) and j["next_offset"] is None and j["next_after"] is None


def test_chunk_cap_returns_a_short_page_that_still_resumes(client, monkeypatch):
    # limit=2 over a prefilter where 2 of every 3 rows are dropped: one chunk keeps <=1 hit.
    monkeypatch.setattr(V, "FILTERED_MAX_CHUNKS", 1)
    seen, after, pages = [], "", 0
    while after is not None:
        j = client.get(f"/api/servers?risk=CRITICAL&limit=2&after={after}").json()
        assert j["count"] <= 2
        seen += [h["server_id"] for h in j["servers"]]
        after = j["next_after"]; pages += 1
        assert pages < 60
    assert seen == client.crit           # short capped pages, still no gap and no repeat


def test_time_budget_stops_chunking_but_keeps_the_cursor(client, monkeypatch):
    monkeypatch.setattr(V, "FILTERED_BUDGET_S", -1.0)   # every chunk is over budget
    j = client.get("/api/servers?risk=CRITICAL&limit=5").json()
    assert j["count"] < 5 and j["next_after"] is not None


def test_after_past_the_end_and_public_after(client):
    j = client.get("/api/servers?risk=CRITICAL&limit=5&after=zzzz").json()
    assert j["count"] == 0 and j["next_after"] is None and j["next_offset"] is None


def test_unfiltered_browse_cursor(client):
    j = client.get("/api/servers?limit=25").json()
    assert j["count"] == 25 and j["next_offset"] == 25
    j = client.get("/api/servers?limit=25&offset=50").json()
    assert j["count"] == 10 and j["next_offset"] is None


def test_spa_pages_on_the_keyset_cursor():
    html = (Path(__file__).resolve().parents[1] / "app" / "static" / "app.html").read_text(encoding="utf-8")
    assert "d.next_after" in html and "after=${encodeURIComponent(exState.after)}" in html
    assert "E('next').disabled=d.servers.length<25" not in html
