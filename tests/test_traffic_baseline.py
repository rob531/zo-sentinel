"""Launch-plan Phase 0: traffic counter classifies, buckets and stays bounded."""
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
    r = c.post("/api/funnel", json={"event": "landing_view"})
    assert r.status_code == 204
    r = c.post("/api/funnel", json={"event": "nope"})
    assert r.status_code == 204
    after = T.COUNTER.snapshot()["funnel"]
    assert after.get("landing_view", 0) == before.get("landing_view", 0) + 1
    assert "nope" not in after
