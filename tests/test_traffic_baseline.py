"""Launch-plan Phase 0: traffic counter classifies, buckets and stays bounded."""
import json

import pytest

from app import traffic as T


@pytest.mark.parametrize("ua,want", [
    ("", "empty"), (None, "empty"),
    ("Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/120 Safari/537.36", "human"),
    ("Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)", "search"),
    ("Mozilla/5.0 AppleWebKit/537.36 (compatible; GPTBot/1.2)", "ai"),
    ("ClaudeBot/1.0", "ai"),
    ("python-requests/2.31", "bot"), ("curl/8.4.0", "bot"),
    ("Mozilla/5.0 zgrab/0.x", "bot"), ("SomethingOdd/1.0", "bot"),
])
def test_classify(ua, want):
    assert T.classify(ua) == want


def test_bucket_is_bounded():
    assert T.bucket("/") == "/"
    assert T.bucket("/api/servers") == "/api"
    assert T.bucket("/wp-admin/setup.php") == "other"
    assert T.bucket("/.env") == "other"


def test_referrer_ignores_internal():
    assert T.referrer_host("https://ai-assaymark.ai/app", "ai-assaymark.ai") is None
    assert T.referrer_host("https://news.ycombinator.com/item?id=1", "ai-assaymark.ai") == "news.ycombinator.com"
    assert T.referrer_host(None, "x") is None


def test_counter_records_and_flushes_without_ips():
    sunk = []
    c = T.TrafficCounter(flush_every=0.0, sink=sunk.append)
    c.record(path="/", status=200, user_agent="Mozilla/5.0 Chrome", referer="https://glama.ai/x",
             host="ai-assaymark.ai")
    c.record(path="/.env", status=404, user_agent="zgrab", referer=None, host="1.2.3.4")
    assert c.record_funnel("notice_ack") is True
    assert c.record_funnel("drop table") is False
    snap = c.snapshot()
    assert snap["by"] == {"human|/|2xx": 1, "bot|other|4xx": 1}
    assert snap["ref"] == {"glama.ai": 1}
    assert snap["host"] == {"ai-assaymark.ai": 1, "other": 1}
    assert snap["funnel"] == {"notice_ack": 1}
    assert "1.2.3.4" not in repr(snap)


def test_referrer_hosts_capped():
    c = T.TrafficCounter(flush_every=1e9, sink=lambda s: None)
    for i in range(T.MAX_REF_HOSTS + 20):
        c.record(path="/", status=200, user_agent="Mozilla/5.0", referer=f"https://r{i}.example/",
                 host="ai-assaymark.ai")
    assert len(c.snapshot()["ref"]) == T.MAX_REF_HOSTS


def test_report_sums_workers():
    from tools.traffic_report import summarise
    rows = [("traffic:2026-12-06:a:1", {"day": "2026-12-06", "by": {"human|/|2xx": 2, "bot|other|4xx": 5},
                                        "funnel": {"landing_view": 2}}),
            ("traffic:2026-12-06:b:2", {"day": "2026-12-06", "by": {"human|/|2xx": 1}})]
    r = summarise(rows)["2026-12-06"]
    assert r["human_pages_2xx"] == 3
    assert r["by_class"] == {"human": 3, "bot": 5}
    assert r["funnel"] == {"landing_view": 2}


def test_app_funnel_route_and_middleware():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    before = dict(T.COUNTER.snapshot()["funnel"])
    ua = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
    bots_before = dict(T.COUNTER.snapshot()["funnel_bot"])
    r = c.post("/api/funnel", json={"event": "landing_view"}, headers=ua)
    assert r.status_code == 204
    r = c.post("/api/funnel", json={"event": "nope"}, headers=ua)
    assert r.status_code == 204
    r = c.post("/api/funnel", json={"event": "landing_view"})      # the test client names itself
    assert r.status_code == 204
    after = T.COUNTER.snapshot()["funnel"]
    assert after.get("landing_view", 0) == before.get("landing_view", 0) + 1
    assert "nope" not in after
    assert (T.COUNTER.snapshot()["funnel_bot"].get("landing_view", 0)
            == bots_before.get("landing_view", 0) + 1)


def test_badge_embeds_are_counted_by_site_and_by_badge():
    c = T.TrafficCounter(flush_every=1e9, sink=lambda s: None)
    ua = "Mozilla/5.0 Chrome"
    c.record(path="/badge/abc.svg", status=200, user_agent=ua, referer="https://blog.example/post", host="ai-assaymark.ai")
    c.record(path="/badge/abc.svg", status=200, user_agent="github-camo (1a2b3c)", referer=None, host="ai-assaymark.ai")
    c.record(path="/badge/own.svg", status=200, user_agent=ua, referer="https://ai-assaymark.ai/s/own", host="ai-assaymark.ai")
    c.record(path="/badge/direct.svg", status=200, user_agent=ua, referer=None, host="ai-assaymark.ai")
    c.record(path="/badge/limited.svg", status=429, user_agent=ua, referer="https://x.example/", host="ai-assaymark.ai")
    c.record(path="/s/abc", status=200, user_agent=ua, referer="https://y.example/", host="ai-assaymark.ai")
    snap = c.snapshot()
    assert snap["embed"] == {"blog.example": 1, "github-camo": 1}
    assert snap["badge_ids"] == ["abc"]


def test_badge_ids_and_mcp_names_are_bounded_and_cleaned():
    c = T.TrafficCounter(flush_every=1e9, sink=lambda s: None)
    for i in range(T.MAX_BADGE_IDS + 30):
        c.record(path=f"/badge/s{i}.svg", status=200, user_agent="github-camo", referer=None, host="ai-assaymark.ai")
    assert len(c.snapshot()["badge_ids"]) == T.MAX_BADGE_IDS
    assert c.record_mcp("client", "claude-ai") and c.record_mcp("client", "claude-ai")
    assert c.record_mcp("client", "<script>alert(1)</script>" + "x" * 90)
    assert c.record_mcp("client", None) and c.record_mcp("tool", "get_assessment")
    assert c.record_mcp("nope", "x") is False
    m = c.snapshot()["mcp"]
    assert m["client|claude-ai"] == 2 and m["client|unnamed"] == 1 and m["tool|get_assessment"] == 1
    assert all(len(k) <= 47 and "<" not in k for k in m)
    for i in range(T.MAX_MCP_KEYS + 10):
        c.record_mcp("client", f"c{i}")
    m = c.snapshot()["mcp"]
    assert sum(k.startswith("client|") for k in m) <= T.MAX_MCP_KEYS + 1 and m["client|other"] >= 10


def test_outside_client_names_cannot_crowd_out_our_own_counters():
    """r11-263: clientInfo names are the caller's; filling the cap with them must not push the
    first src|/tool|/own| key of the day into "<kind>|other" (src|other is dropped by usage_summary)."""
    c = T.TrafficCounter(flush_every=1e9, sink=lambda s: None)
    for i in range(T.MAX_MCP_KEYS + 25):
        c.record_mcp("client", f"prober-{i}")
    c.record_mcp("tool", "search_servers"); c.record_mcp("src", "client"); c.record_mcp("own", "get_assessment")
    m = c.snapshot()["mcp"]
    assert m["src|client"] == 1 and m["tool|search_servers"] == 1 and m["own|get_assessment"] == 1
    assert not any(k in m for k in ("src|other", "tool|other", "own|other"))
    s = T.usage_summary([{"day": "2026-12-26", "mcp": m}])
    assert s["mcp_tool_calls"] == 1 and s["mcp_tool_calls_by_source"]["client"] == 1
    assert s["mcp_client_kinds"] == T.MAX_MCP_KEYS            # the cap itself still holds
    for i in range(T.MAX_MCP_KEYS + 5):                        # and every kind stays bounded
        c.record_mcp("tool", f"t{i}")
    assert sum(k.startswith("tool|") for k in c.snapshot()["mcp"]) <= T.MAX_MCP_KEYS + 1


def test_usage_summary_counts_distinct_across_workers_and_days():
    rows = [{"day": "2026-12-23", "embed": {"a.example": 3, "github-camo": 1}, "badge_ids": ["x", "y"],
             "mcp": {"client|claude-ai": 2, "client|unnamed": 5, "tool|search_servers": 4}},
            json.dumps({"day": "2026-12-24", "embed": {"a.example": 1}, "badge_ids": ["y", "z"],
                        "mcp": {"client|cursor": 1, "tool|get_assessment": 1}}),
            {"day": "2026-12-24", "by": {"human|/|2xx": 1}}]          # a row from before counting began
    assert T.usage_summary(rows) == {"days_with_data": 2, "badge_embedding_sites": 2, "badges_embedded": 3,
                                     "mcp_client_kinds": 2, "mcp_sessions": 8, "mcp_tool_calls": 5,
                                     "mcp_tool_calls_by_source": {"browser": 0, "client": 0, "space": 0},
                                     "own_job_tool_calls": 0}
    assert T.usage_summary([])["badges_embedded"] == 0


def test_mcp_handshake_and_tool_calls_are_counted(monkeypatch):
    pytest.importorskip("fastapi")
    from app import mcp_endpoint as M
    c = T.TrafficCounter(flush_every=1e9, sink=lambda s: None)
    monkeypatch.setattr(T, "COUNTER", c)
    monkeypatch.setattr(M, "call_tool", lambda name, args: {"content": []})
    M.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": "x", "clientInfo": {"name": "cursor", "version": "1"}}})
    M.handle({"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"clientInfo": "bad"}})
    M.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "search_servers", "arguments": {}}})
    M.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "no_such_tool", "arguments": {}}})
    assert c.snapshot()["mcp"] == {"client|cursor": 1, "client|unnamed": 1, "tool|search_servers": 1,
                                   "src|client": 1}


def test_usage_route_reads_counts_and_never_reports_a_failed_read_as_zero(monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app import public_pages as P
    app = FastAPI()
    app.include_router(P.router)
    c = TestClient(app)
    monkeypatch.setattr(P, "_USAGE", {"at": 0.0, "days": None, "value": None})
    monkeypatch.setattr(T, "read_usage", lambda days: {"days": days, "badges_embedded": 4})
    assert c.get("/usage/summary?days=500").json() == {"days": 90, "badges_embedded": 4}
    monkeypatch.setattr(P, "_USAGE", {"at": 0.0, "days": None, "value": None})

    def boom(days):
        raise RuntimeError("db down")
    monkeypatch.setattr(T, "read_usage", boom)
    assert c.get("/usage/summary").status_code == 503


def test_read_usage_reads_only_the_days_asked_for(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    import app.db as appdb
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    today = datetime.now(timezone.utc).date()
    old = today - timedelta(days=30)
    with eng.begin() as c:
        c.execute(text("CREATE TABLE app_stats (key TEXT PRIMARY KEY, value TEXT, updated_at TEXT)"))
        for key, val in ((f"traffic:{today}:w1", {"day": str(today), "badge_ids": ["a"], "embed": {"x.example": 1}}),
                         (f"traffic:{today}:w2", {"day": str(today), "badge_ids": ["b"], "mcp": {"tool|t": 2}}),
                         (f"traffic:{old}:w1", {"day": str(old), "badge_ids": ["old"]}),
                         ("dashboard:summary", {"badge_ids": ["not-traffic"]})):
            c.execute(text("INSERT INTO app_stats VALUES (:k, :v, '')"), {"k": key, "v": json.dumps(val)})
    monkeypatch.setattr(appdb, "SessionLocal", sessionmaker(bind=eng))
    got = T.read_usage(7)
    assert got["days"] == 7 and got["badges_embedded"] == 2 and got["mcp_tool_calls"] == 2
    assert T.read_usage(60)["badges_embedded"] == 3


# --- 2026-12-23: crawlers made nearly all badge requests; keep them out of the take-up counts.
_BROWSER = "Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/120 Safari/537.36"


def test_embed_counts_only_a_browser_or_github_proxy():
    assert T.embedder(_BROWSER, "example.org") == "example.org"
    assert T.embedder("github-camo (abc123)", None) == "github-camo"
    # a crawler that sends a referrer is not a page showing the badge
    assert T.embedder("Mozilla/5.0 AppleWebKit/537.36 (compatible; GPTBot/1.2)", "example.org") is None
    assert T.embedder("python-requests/2.31", "example.org") is None
    assert T.embedder(_BROWSER, None) is None

    c = T.TrafficCounter(flush_every=1e9, sink=lambda s: None)
    for ua in ("ClaudeBot/1.0", "curl/8.4.0", _BROWSER):
        c.record(path="/badge/abc.svg", status=200, user_agent=ua,
                 referer="https://example.org/readme", host="ai-assaymark.ai")
    snap = c.snapshot()
    assert snap["embed"] == {"example.org": 1} and snap["badge_ids"] == ["abc"]


def test_funnel_events_from_declared_automation_are_kept_apart():
    c = T.TrafficCounter(flush_every=1e9, sink=lambda s: None)
    assert c.record_funnel("server_page_view", _BROWSER)
    assert c.record_funnel("server_page_view", "Mozilla/5.0 HeadlessChrome/120")
    assert c.record_funnel("server_page_view", "")
    assert c.record_funnel("landing_view")            # callers that pass no user agent: unchanged
    snap = c.snapshot()
    assert snap["funnel"] == {"server_page_view": 1, "landing_view": 1}
    assert snap["funnel_bot"] == {"server_page_view": 2}


def test_usage_summary_keeps_own_jobs_out_of_tool_calls():
    c = T.TrafficCounter(flush_every=1e9, sink=lambda s: None)
    for _ in range(3):
        c.record_mcp("tool", "get_assessment"); c.record_mcp("src", "client")
    c.record_mcp("tool", "search_servers"); c.record_mcp("src", "space")
    for _ in range(200):
        c.record_mcp("own", "get_assessment")
    assert not c.record_mcp("src", "somewhere-else") and not c.record_mcp("nope", "x")
    u = T.usage_summary([c.snapshot()])
    assert u["mcp_tool_calls"] == 4 and u["own_job_tool_calls"] == 200
    assert u["mcp_tool_calls_by_source"] == {"browser": 0, "client": 3, "space": 1}
    assert T.is_own("registry-tier-drift-guard/1") and not T.is_own("python-urllib/3.11")
    assert T.is_own("agent-signal-watch/1") and T.is_own("zo-slo-watch/1")
    assert not T.is_own(_BROWSER) and not T.is_own(None) and not T.is_own("python-requests/2.32")


def test_notes_are_whitelisted():
    c = T.TrafficCounter(flush_every=1e9, sink=lambda s: None)
    assert c.record_note("netlimit_would") and not c.record_note("anything")
    assert c.snapshot()["note"] == {"netlimit_would": 1}


def test_a_restarted_worker_keeps_its_own_row(monkeypatch):
    # 2026-12-24: a release restarted the machine, the new workers got the same process ids,
    # and their rows replaced the morning's counts for the day.
    before = T._worker_id()
    monkeypatch.setattr(T, "_BOOT", format(int(T._BOOT, 16) + 3600, "x"))
    after = T._worker_id()
    assert before != after and before.rsplit(":", 1)[0] == after.rsplit(":", 1)[0]
    rows = [(f"traffic:2026-12-24:{w}", {"day": "2026-12-24", "by": {"human|/|2xx": n}})
            for w, n in ((before, 5), (after, 7))]
    import importlib.util, pathlib
    spec = importlib.util.spec_from_file_location(
        "traffic_report", pathlib.Path(__file__).resolve().parents[1] / "tools" / "traffic_report.py")
    rep = importlib.util.module_from_spec(spec); spec.loader.exec_module(rep)
    assert rep.summarise(rows)["2026-12-24"]["by_class"] == {"human": 12}
