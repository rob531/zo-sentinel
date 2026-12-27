"""Launch-plan Phase 1 public pages: defamation-safety rules hold."""
from datetime import datetime, timezone, timedelta

import pytest

from app import public_pages as P


def _view(**kw):
    v = {"server_id": "abc123", "name": "demo/server", "url": "https://github.com/demo/server",
         "source": "github", "description": "Reads your files.", "status": "scored",
         "tier": "MEDIUM", "evidence": 0.71, "axes": {"overall_risk": "MEDIUM",
         "maintainer_trust": "UNKNOWN_AUTHOR", "auth_strength": "UNKNOWN"},
         "scored_at": datetime.now(timezone.utc), "model_version": "v5", "trusted_cap": False,
         "held_back": False}
    v.update(kw)
    return v


def test_disclaimer_and_dispute_on_every_page():
    for v in (_view(), _view(tier="CRITICAL"), _view(held_back=True), _view(status="unassessed", tier=None)):
        h = P.render_page(v)
        assert "automated heuristic estimations" in h and "not statements of fact" in h
        assert "/dispute#server_id=abc123" in h
        assert 'id="ack"' in h  # one-time acknowledgement


def test_high_and_critical_are_noindex_and_low_medium_indexable():
    assert 'content="noindex' not in P.render_page(_view(tier="LOW"))
    assert 'content="noindex' not in P.render_page(_view(tier="MEDIUM"))
    for t in ("HIGH", "CRITICAL"):
        assert 'content="noindex' in P.render_page(_view(tier=t))
    assert 'content="noindex' in P.render_page(_view(status="unassessed", tier=None))


def test_payments_pool_held_back_without_tier():
    assert P.held_back("x402-weather", "pay per call", None)
    assert P.held_back("shop", "Agentic commerce checkout", None)
    assert not P.held_back("filesystem", "read files", None)
    h = P.render_page(_view(held_back=True, tier="HIGH"))
    assert "Under recalibration" in h and "HIGH" not in h and 'content="noindex' in h


def test_no_verdict_labels_or_banned_words():
    h = P.render_page(_view(tier="CRITICAL")).lower()
    for w in ("known_threat", "untrusted", "malicious ", " unsafe", "certified", "guaranteed"):
        assert w not in h.replace("does not mean it is malicious", "")


def test_neutral_label_phrasing():
    h = P.render_page(_view())
    assert "No public track record found" in h and "UNKNOWN_AUTHOR" not in h


def test_stale_marked():
    old = datetime.now(timezone.utc) - timedelta(days=200)
    assert "may be out of date" in P.render_page(_view(scored_at=old))


def test_escaping():
    h = P.render_page(_view(name="<script>alert(1)</script>", description="<img src=x onerror=1>"))
    assert "<script>alert(1)" not in h and "<img src=x" not in h


def test_badge_only_shows_tier_when_indexable():
    assert "MEDIUM" in P.render_badge(_view())
    for v in (_view(tier="HIGH"), _view(tier="CRITICAL"), _view(held_back=True), None):
        b = P.render_badge(v)
        assert "view assessment" in b and "HIGH" not in b and "CRITICAL" not in b
    assert "automated heuristic estimations" in P.render_badge(_view())


def test_rate_limiter():
    rl = P._RateLimiter(limit=3, window=60)
    assert [rl.allow("a") for _ in range(4)] == [True, True, True, False]
    assert rl.allow("b")


def test_routes_mounted():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    r = c.get("/robots.txt")
    assert r.status_code == 200 and "Sitemap:" in r.text and "Disallow: /api/" in r.text
    r = c.get("/llms.txt")
    assert r.status_code == 200 and "automated heuristic estimations" in r.text
    r = c.get("/sitemap.xml")
    assert r.status_code == 200 and "/sitemaps/0.xml" in r.text
    assert c.get("/sitemaps/zz.xml").status_code == 404
    assert c.get("/s/bad id!").status_code == 404


def test_sitemap_lists_static_pages():
    # The home page and /dispute were in no sitemap; only /s/<id> shards were listed.
    idx = P.sitemap_index().body.decode()
    assert "/sitemaps/pages.xml" in idx and "/sitemaps/0.xml" in idx
    body = P.sitemap_pages().body.decode()
    o = P._origin()
    assert f"<loc>{o}/</loc>" in body and f"<loc>{o}/dispute</loc>" in body
    assert "/docs" not in body  # Swagger UI is API tooling, not a page to index


def test_sitemap_pages_route_wins_over_shard_route():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from app.main import app
    r = TestClient(app).get("/sitemaps/pages.xml")
    assert r.status_code == 200 and "<urlset" in r.text and "/dispute</loc>" in r.text


def test_sitemap_lists_roadmap_and_scan_not_thin_lookup_forms():
    # /roadmap (product roadmap) and /scan (paste-your-mcp.json tool) are public content
    # pages that were in no sitemap. Lookup forms with no content of their own stay out.
    body = P.sitemap_pages().body.decode()
    o = P._origin()
    assert f"<loc>{o}/roadmap</loc>" in body and f"<loc>{o}/scan</loc>" in body
    for thin in ("/threat-intel", "/ask", "/perspectives"):
        assert f"<loc>{o}{thin}</loc>" not in body


def test_every_listed_static_page_is_served_indexable_html():
    # A sitemap entry must be a real page: 200, HTML, no redirect, no noindex.
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    assert P.STATIC_PAGES, "degenerate: an empty page list proves nothing"
    disallow = [ln.split(":", 1)[1].strip() for ln in c.get("/robots.txt").text.splitlines()
                if ln.lower().startswith("disallow:") and ln.split(":", 1)[1].strip()]
    assert disallow, "degenerate: robots.txt read returned no Disallow rules"
    for p in P.STATIC_PAGES:
        assert not any(p.startswith(d) for d in disallow), f"{p} is robots-disallowed"
        r = c.get(p, follow_redirects=False)
        assert r.status_code == 200, p
        assert "text/html" in r.headers.get("content-type", ""), p
        assert "noindex" not in r.text.lower() and "noindex" not in r.headers.get("x-robots-tag", "").lower(), p


def _rfc9309_allowed(body, target):
    # RFC 9309 2.2.2: the longest matching path prefix wins; on a tie, allow wins.
    best = (-1, True)
    for ln in body.splitlines():
        k, _, v = ln.partition(":")
        k, v = k.strip().lower(), v.strip()
        if k in ("allow", "disallow") and v and target.startswith(v):
            cand = (len(v), k == "allow")
            if cand[0] > best[0] or (cand[0] == best[0] and cand[1]):
                best = cand
    return best[1]


def test_robots_rules_hold_under_longest_and_first_match_parsers():
    # r11-74: each /s/<id> page linked /dispute?server_id=<id>, a crawlable duplicate of
    # the form (its canonical is bare /dispute): 170k of 444k requests on 2026-12-22.
    # The leading "Allow: /" also voided every Disallow for first-match parsers.
    import urllib.robotparser
    body = P.robots().body.decode()
    assert "disallow:" in body.lower(), "degenerate: robots.txt returned no Disallow rules"
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(body.splitlines())
    o = P._origin()
    blocked = ("/dispute?server_id=61f9b957cf64a3d2009a14dbe8ca5280", "/api/x", "/admin",
               "/app", "/webhooks/clerk")
    crawlable = ("/dispute", "/s/61f9b957cf64a3d2009a14dbe8ca5280", "/", "/scan", "/disclaimer")
    for agent in ("GPTBot", "ClaudeBot", "Googlebot", "*"):
        for p in blocked:
            assert not _rfc9309_allowed(body, p), ("rfc9309", agent, p)
            assert not rp.can_fetch(agent, o + p), ("first-match", agent, p)
        for p in crawlable:
            assert _rfc9309_allowed(body, p), ("rfc9309", agent, p)
            assert rp.can_fetch(agent, o + p), ("first-match", agent, p)


def test_server_page_dispute_link_is_nofollow():
    for v in (_view(), _view(tier="CRITICAL"), _view(held_back=True)):
        h = P.render_page(v)
        assert '<a href="/dispute#server_id=abc123" rel="nofollow">' in h


def test_sql_held_back_pattern_matches_python():
    # The SQL pattern must name every alternative the Python one does.
    for word in ("x402", "ap2", "agent payments", "universal commerce protocol", "ucp",
                 "agentic (commerce", "agent (commerce"):
        assert word in P._HELD_BACK_SQL


def test_sitemap_shard_503_until_built(monkeypatch):
    monkeypatch.setattr(P, "_SITEMAP", {"at": 0.0, "shards": None, "busy": True})
    assert P.sitemap_shard("a").status_code == 503
    import time as _t
    monkeypatch.setattr(P, "_SITEMAP", {"at": _t.monotonic(), "shards": {s: [] for s in P.SHARDS}, "busy": False})
    P._SITEMAP["shards"]["a"] = ["abc"]
    r = P.sitemap_shard("a")
    assert r.status_code == 200 and b"/s/abc" in r.body


def test_fu1651_hybrid_rows_released_with_disclosure():
    h = P.render_page(_view(held_back=False, hybrid=True, tier="HIGH", model_version="v6c_x402_hybrid"))
    assert "hybrid model-plus-review scoring" in h and "Under recalibration" not in h
    assert "automated heuristic estimations" in h  # disclaimer kept word for word
    assert 'content="noindex' in h  # HIGH stays noindex
    assert "v6c_x402_hybrid" in P.HYBRID_MODEL_VERSIONS
    # a payments match that is NOT on the hybrid stays held back
    h2 = P.render_page(_view(held_back=True, tier="HIGH"))
    assert "Under recalibration" in h2 and "hybrid model-plus-review" not in h2


# --- WAG-WATCH (FU-1653): grant-readiness counts on llms.txt + server pages -----------------
_WAG_OK = {"as_of": "2026-12-09", "n_remote": 4955, "as_meta": 1714,
           "wag_profile": 0, "id_jag": 43, "jwt_bearer": 97, "token_exchange": 90}


def test_wag_snapshot_file_is_sound():
    # The committed snapshot loads and carries a positive AS-metadata denominator.
    P._wag_readiness.cache_clear()
    d = P._wag_readiness()
    assert d is not None and d["as_meta"] > 0 and d["n_remote"] > 0 and d["as_of"]


def test_wag_shown_when_present(monkeypatch):  # Pole A: a sound snapshot renders the counts
    monkeypatch.setattr(P, "_wag_readiness", lambda: dict(_WAG_OK))
    block = P.wag_readiness_llms_block()
    assert "Agent-authorization grant readiness" in block and "as_of 2026-12-09" in block
    # WAG=0 is carried WITH its AS-metadata denominator, never as a bare "0 adopters".
    assert "profile: 0" in block and "metadata: 1714" in block and "id-jag): 43" in block
    line = P.wag_readiness_line()
    assert "grant readiness" in line and "1714" in line and "/llms.txt" in line
    body = P.llms_txt().body.decode()
    assert "Agent-authorization grant readiness" in body and "automated heuristic estimations" in body
    assert P.wag_readiness_line() in P.render_page(_view())


def test_wag_hidden_when_degenerate(monkeypatch):  # Pole B: no snapshot -> nothing, no crash
    monkeypatch.setattr(P, "_wag_readiness", lambda: None)
    assert P.wag_readiness_llms_block() == "" and P.wag_readiness_line() == ""
    body = P.llms_txt().body.decode()
    assert body and "automated heuristic estimations" in body  # llms.txt still renders
    assert "grant readiness" not in body
    h = P.render_page(_view())  # server page still renders, disclaimer intact, no line
    assert "automated heuristic estimations" in h and "grant readiness" not in h


def test_wag_loader_rejects_zero_denominator(tmp_path, monkeypatch):  # Control-a at the loader
    import json as _json
    bad = tmp_path / "wag.json"
    bad.write_text(_json.dumps({**_WAG_OK, "as_meta": 0}), encoding="utf-8")
    monkeypatch.setattr(P, "_WAG_JSON", bad)
    P._wag_readiness.cache_clear()
    assert P._wag_readiness() is None  # a zero denominator is degenerate, not "0 adopters"
    missing = tmp_path / "nope.json"
    monkeypatch.setattr(P, "_WAG_JSON", missing)
    P._wag_readiness.cache_clear()
    assert P._wag_readiness() is None  # a missing file is degenerate too
    P._wag_readiness.cache_clear()  # restore cache for other tests


# --- WAG snapshot refresh (r10-58): the producer that regenerates the committed snapshot -----
import refresh_wag_readiness as WR


def _hist_row(as_of, week, as_meta, id_jag):
    return {"as_of": as_of, "iso_week": week, "n_remote": 4955,
            "totals": {"n": 4955, "reachable": 4235, "as_meta": as_meta, "wag_profile": 0,
                       "id_jag": id_jag, "jwt_bearer": 99, "token_exchange": 92}}


def test_wag_refresh_picks_newest_row_regardless_of_order():  # Pole A
    older = _hist_row("2026-12-09T18:20:52+00:00", "2026-W50", as_meta=1714, id_jag=43)
    newer = _hist_row("2026-12-14T02:47:59+00:00", "2026-W51", as_meta=1711, id_jag=45)
    snap = WR.snapshot_from_row(max([newer, older], key=lambda r: r["as_of"]))
    assert snap["as_of"] == "2026-12-14"  # date-only, matching the committed format
    assert snap["id_jag"] == 45 and snap["as_meta"] == 1711
    assert "refresh_wag_readiness.py" in snap["_source"] and "2026-W51" in snap["_source"]


def test_wag_refresh_refuses_zero_denominator():  # Pole B / Control-a: never a fabricated "0 adopters"
    import pytest
    with pytest.raises(WR.Degenerate):
        WR.snapshot_from_row(_hist_row("2026-12-21T00:00:00+00:00", "2026-W52", as_meta=0, id_jag=0))
    with pytest.raises(WR.Degenerate):  # a row with no totals object refuses, not crashes
        WR.snapshot_from_row({"as_of": "2026-12-21T00:00:00+00:00", "iso_week": "2026-W52"})


def test_wag_refresh_output_is_accepted_by_the_renderer(tmp_path, monkeypatch):
    # The regenerated snapshot the producer writes is exactly what the consumer loader accepts
    # and renders -- producer and consumer agree (the whole point of the snapshot contract).
    import json as _json
    hist = tmp_path / "wag_history.jsonl"
    hist.write_text(_json.dumps(_hist_row("2026-12-14T02:47:59+00:00", "2026-W51", 1711, 45)) + "\n",
                    encoding="utf-8")
    out = tmp_path / "wag_readiness.json"
    WR.refresh(hist, out, dry_run=False)
    monkeypatch.setattr(P, "_WAG_JSON", out)
    P._wag_readiness.cache_clear()
    d = P._wag_readiness()
    assert d is not None and d["as_of"] == "2026-12-14" and d["id_jag"] == 45 and d["as_meta"] == 1711
    assert "id-jag): 45" in P.wag_readiness_llms_block()
    P._wag_readiness.cache_clear()  # restore cache for other tests


# --- JSON-LD structured-data @graph on server pages (r10-21, A15) ---------------------
import json as _json
import re as _re

_LD = r'<script type="application/ld\+json">(.*?)</script>'


def _ld_block(h: str) -> str:
    m = _re.search(_LD, h, _re.S)
    assert m, "no ld+json block on the page"
    return m.group(1)


def test_server_page_jsonld_graph_entities():  # Pole A: the full brand @graph, wired by @id
    g = _json.loads(_ld_block(P.render_page(_view(tier="LOW"))))
    nodes = {n["@type"]: n for n in g["@graph"]}
    assert set(nodes) >= {"Organization", "WebSite", "WebPage", "BreadcrumbList"}
    org_id, site_id = nodes["Organization"]["@id"], nodes["WebSite"]["@id"]
    assert nodes["WebSite"]["publisher"]["@id"] == org_id          # site published by the org
    wp = nodes["WebPage"]
    assert wp["isPartOf"]["@id"] == site_id and wp["publisher"]["@id"] == org_id
    assert wp["url"].endswith("/s/abc123")
    assert wp["breadcrumb"]["@id"] == nodes["BreadcrumbList"]["@id"]
    assert nodes["Organization"]["name"] == P.brand()["name"]      # authored by AssayMark
    assert nodes["BreadcrumbList"]["itemListElement"][1]["name"] == "demo/server"


def test_server_page_jsonld_no_verdict_leak():  # trust boundary: no machine-readable tier
    for v in (_view(tier="CRITICAL"), _view(tier="HIGH"), _view(held_back=True, tier="CRITICAL")):
        block = _ld_block(P.render_page(v))
        assert "CRITICAL" not in block and "HIGH" not in block and '"evidence"' not in block
        _json.loads(block)  # still valid JSON


def test_server_page_jsonld_injection_safe():  # Pole B: a hostile name cannot break out
    h = P.render_page(_view(name='</script><script>alert(1)</script> & "q"'))
    block = _ld_block(h)
    assert "</script>" not in block and "<script>alert" not in block
    assert "\\u003c" in block  # the hostile < was unicode-escaped, not left raw
    g = _json.loads(block)  # parses despite the hostile name
    bl = [n for n in g["@graph"] if n["@type"] == "BreadcrumbList"][0]
    assert "<script>" in bl["itemListElement"][1]["name"]  # decodes to the literal, safely on the wire


# --- 2026-12-23: badge and dispute links drew crawlers; a per-network limit, off by default.
def test_badge_link_is_nofollow_and_badges_are_off_limits_to_crawlers():
    h = P.render_page(_view())
    assert '<a href="/badge/abc123.svg" rel="nofollow">' in h
    assert "/dispute?server_id=" not in h       # one form URL for a crawler, id in the fragment
    body = P.robots().body.decode()
    import urllib.robotparser
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(body.splitlines())
    o = P._origin()
    for agent in ("GPTBot", "ClaudeBot", "Googlebot", "*"):
        assert not _rfc9309_allowed(body, "/badge/abc123.svg")
        assert not rp.can_fetch(agent, o + "/badge/abc123.svg")
        assert rp.can_fetch(agent, o + "/s/abc123") and rp.can_fetch(agent, o + "/dispute")


class _Req:
    def __init__(self, ip, ua="Mozilla/5.0 (Windows NT 10.0) Chrome/120 Safari/537.36"):
        self.headers = {"fly-client-ip": ip, "user-agent": ua}
        self.client = None


def test_network_groups_neighbouring_addresses():
    assert P._network("203.0.113.7") == P._network("203.0.113.250") == "203.0.113.0/24"
    assert P._network("203.0.114.7") != P._network("203.0.113.7")
    assert P._network("2001:db8:1:2::1") == P._network("2001:db8:1:ffff::9")
    assert P._network("::ffff:203.0.113.7") == "203.0.113.0/24"
    assert P._network("not-an-address") == "?"


def test_network_limit_is_off_by_default(monkeypatch):
    monkeypatch.delenv("PUBLIC_NET_LIMIT_PER_MIN", raising=False)
    monkeypatch.setattr(P, "NET_LIMITER", P._RateLimiter())
    assert all(P._net_limited(_Req(f"203.0.113.{i % 250}")) is None for i in range(500))
    assert not P.NET_LIMITER._hits               # off means it does not even count


def test_network_limit_observes_then_enforces_and_spares_search_engines(monkeypatch):
    from app import traffic as T
    notes = []
    monkeypatch.setattr(T.COUNTER, "record_note", lambda n: notes.append(n) or True)
    monkeypatch.setenv("PUBLIC_NET_LIMIT_PER_MIN", "5")
    monkeypatch.delenv("PUBLIC_NET_LIMIT_ENFORCE", raising=False)
    monkeypatch.setattr(P, "NET_LIMITER", P._RateLimiter())
    # observe: a spread-out scrape from one network is counted, never refused
    assert all(P._net_limited(_Req(f"203.0.113.{i}")) is None for i in range(20))
    assert notes == ["netlimit_would"] * 15
    # enforce: the same scrape is refused; another network and a search engine are not
    monkeypatch.setenv("PUBLIC_NET_LIMIT_ENFORCE", "1")
    r = P._net_limited(_Req("203.0.113.99"))
    assert r is not None and r.status_code == 429 and r.headers["retry-after"] == "60"
    assert notes[-1] == "netlimit_refused"
    assert P._net_limited(_Req("198.51.100.4")) is None
    google = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
    assert P._net_limited(_Req("203.0.113.99", google)) is None
    monkeypatch.setenv("PUBLIC_NET_LIMIT_PER_MIN", "junk")
    assert P._net_limited(_Req("203.0.113.99")) is None


def test_ownership_note_shows_only_when_marked_and_leaves_the_rest_alone():
    plain, marked = P.render_page(_view()), P.render_page(_view(ownership_unconfirmed=True))
    note = P._ownership_html({"ownership_unconfirmed": True})
    assert "Ownership not confirmed" not in plain and marked.count("Ownership not confirmed") == 1
    assert marked.replace(note, "") == plain


@pytest.mark.parametrize("meta,want", [
    ('{"ownership_status": "not_confirmed"}', True), ('{"ownership_status": "confirmed"}', False),
    ("{}", False), (None, False), ("", False), ("not json", False), ("[1]", False)])
def test_ownership_mark_is_read_from_metadata(meta, want):
    assert P._ownership_unconfirmed(meta) is want


def test_page_limit_is_off_by_default_then_observes_then_enforces(monkeypatch):
    from app import traffic as T
    notes = []
    monkeypatch.setattr(T.COUNTER, "record_note", lambda n: notes.append(n) or True)
    monkeypatch.setattr(P, "PAGE_LIMITER", P._RateLimiter())
    monkeypatch.delenv("PUBLIC_PAGE_LIMIT_PER_MIN", raising=False)
    monkeypatch.delenv("PUBLIC_PAGE_LIMIT_ENFORCE", raising=False)
    assert all(P._page_limited(_Req("203.0.113.7")) is None for _ in range(100))
    assert not P.PAGE_LIMITER._hits and notes == []
    monkeypatch.setenv("PUBLIC_PAGE_LIMIT_PER_MIN", "20")
    assert all(P._page_limited(_Req("203.0.113.7")) is None for _ in range(30))
    assert notes == ["pagelimit_would"] * 10
    assert P._page_limited(_Req("203.0.113.8")) is None and len(notes) == 10   # a neighbour is its own count
    monkeypatch.setenv("PUBLIC_PAGE_LIMIT_ENFORCE", "1")
    r = P._page_limited(_Req("203.0.113.7"))
    assert r is not None and r.status_code == 429 and notes[-1] == "pagelimit_refused"
    google = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
    assert P._page_limited(_Req("203.0.113.7", google)) is None
    assert T.TrafficCounter(flush_every=1e9, sink=lambda s: None).record_note("pagelimit_would")
