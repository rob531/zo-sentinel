"""Tests for AssayMark SEO quick wins (SEO-ASSAYMARK-QUICKWINS-2026-12-14)."""
from __future__ import annotations

import datetime as dt
import json
import re

from fastapi.testclient import TestClient

from app.main import app
from app.public_pages import render_page


def _extract_json_ld(html: str) -> list[dict]:
    blocks = re.findall(
        r'<script\s+type="application/ld\+json">(.*?)</script>',
        html,
        flags=re.DOTALL | re.IGNORECASE,
    )
    return [json.loads(b) for b in blocks]


def test_landing_seo_meta_canonical_and_json_ld():
    client = TestClient(app)
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.text

    og_desc = re.search(r'<meta\s+property="og:description"\s+content="([^"]+)"', html)
    assert og_desc is not None
    expected_desc = og_desc.group(1)

    meta_desc = re.search(r'<meta\s+name="description"\s+content="([^"]+)"', html)
    assert meta_desc is not None, "missing <meta name='description'> on landing page"
    assert meta_desc.group(1) == expected_desc

    assert '<link rel="canonical" href="https://ai-assaymark.ai/">' in html

    lds = _extract_json_ld(html)
    assert len(lds) == 1, f"expected 1 JSON-LD block on landing, got {len(lds)}"
    graph = lds[0].get("@graph", [])
    by_type = {node.get("@type"): node for node in graph}

    org = by_type["Organization"]
    assert org["name"] == "AssayMark"
    assert org["url"] == "https://ai-assaymark.ai/"
    assert org["logo"] == "https://ai-assaymark.ai/favicon.svg"
    same_as = org["sameAs"]
    assert any("ai.ai-assaymark/assaymark" in u for u in same_as)
    assert "https://glama.ai/mcp/connectors/ai.ai-assaymark/assaymark" in same_as
    assert "https://huggingface.co/spaces/robincraib/assaymark-lookup" in same_as

    ws = by_type["WebSite"]
    assert ws["url"] == "https://ai-assaymark.ai/"
    assert ws["name"] == "AssayMark"

    wa = by_type["WebApplication"]
    assert wa["applicationCategory"] == "SecurityApplication"
    assert wa["operatingSystem"] == "Web"
    assert str(wa["offers"]["price"]) == "0"
    assert wa["offers"]["priceCurrency"] == "USD"
    assert wa["description"] == expected_desc

    raw_ld = json.dumps(lds[0])
    assert "aggregateRating" not in raw_ld
    assert '"Review"' not in raw_ld


def test_server_page_breadcrumb_json_ld_and_script_escape():
    evil_name = "Evil </script><script>alert(1)</script> MCP"
    view = {
        "server_id": "srv-evil-1",
        "name": evil_name,
        "source": "github",
        "url": "https://github.com/example/mcp",
        "description": "Test server",
        "status": "scored",
        "tier": "LOW",
        "evidence": 0.9,
        "axes": {},
        "scored_at": dt.datetime(2026, 12, 10, tzinfo=dt.timezone.utc),
        "model_version": "v6c_x402_hybrid",
        "trusted_cap": False,
        "held_back": False,
        "also_listed": [],
    }
    html = render_page(view)
    lds = _extract_json_ld(html)
    assert len(lds) == 1, "expected 1 JSON-LD @graph block on /s/<id>"
    graph = lds[0].get("@graph", [])
    by_type = {node.get("@type"): node for node in graph}
    assert {"Organization", "WebSite", "WebPage", "BreadcrumbList"} <= set(by_type)
    bc = by_type["BreadcrumbList"]
    items = bc["itemListElement"]
    assert len(items) == 2
    assert items[0]["name"] == "Home"
    assert items[0]["item"] == "https://ai-assaymark.ai/"
    assert items[1]["name"] == evil_name
    assert items[1]["item"] == "https://ai-assaymark.ai/s/srv-evil-1"

    # Must not allow raw </script> inside the JSON-LD script body
    script_body = re.search(
        r'<script\s+type="application/ld\+json">(.*?)</script>',
        html,
        flags=re.DOTALL,
    ).group(1)
    assert "</script>" not in script_body.lower()
    assert "aggregateRating" not in script_body
    assert '"Review"' not in script_body


def test_server_page_social_card_meta():
    """The /s/<id> product page must advertise a full social unfurl card
    (og:type/description/image + twitter:*), matching the landing page, and the
    card must stay injection-safe when the server name carries markup."""
    evil_name = 'Evil"><script>alert(1)</script> MCP'
    view = {
        "server_id": "srv-card-1",
        "name": evil_name,
        "source": "github",
        "url": "https://github.com/example/mcp",
        "description": "Test server",
        "status": "scored",
        "tier": "LOW",
        "evidence": 0.9,
        "axes": {},
        "scored_at": dt.datetime(2026, 12, 10, tzinfo=dt.timezone.utc),
        "model_version": "v3.4",
        "trusted_cap": False,
        "held_back": False,
        "also_listed": [],
    }
    html = render_page(view)
    img = "https://ai-assaymark.ai/static/media/mcprisky_200k_robot_still.png"
    assert '<meta property="og:type" content="website">' in html
    assert '<meta property="og:description" content="' in html
    assert f'<meta property="og:image" content="{img}">' in html
    assert '<meta property="og:image:width" content="1280">' in html
    assert '<meta property="og:image:height" content="720">' in html
    assert '<meta name="twitter:card" content="summary_large_image">' in html
    assert '<meta name="twitter:title" content="' in html
    assert '<meta name="twitter:description" content="' in html
    assert f'<meta name="twitter:image" content="{img}">' in html
    # the markup in the name is escaped, so it cannot break out of any attribute
    assert "<script>alert(1)" not in html


def test_social_card_image_alt_on_landing_and_server_page():
    """The shared brand card image must carry a text alternative (og:image:alt +
    twitter:image:alt) on BOTH the landing page and the /s/<id> product page, so
    screen readers and card validators have a description of the image. The alt is
    static brand text, never derived from the (untrusted) server name."""
    client = TestClient(app)
    landing = client.get("/").text
    assert re.search(r'<meta\s+property="og:image:alt"\s+content="([^"]+)"', landing), \
        "landing page missing og:image:alt"
    assert re.search(r'<meta\s+name="twitter:image:alt"\s+content="([^"]+)"', landing), \
        "landing page missing twitter:image:alt"

    evil_name = 'Evil"><script>alert(1)</script> MCP'
    view = {
        "server_id": "srv-alt-1",
        "name": evil_name,
        "source": "github",
        "url": "https://github.com/example/mcp",
        "description": "Test server",
        "status": "scored",
        "tier": "LOW",
        "evidence": 0.9,
        "axes": {},
        "scored_at": dt.datetime(2026, 12, 10, tzinfo=dt.timezone.utc),
        "model_version": "v3.4",
        "trusted_cap": False,
        "held_back": False,
        "also_listed": [],
    }
    html = render_page(view)
    og_alt = re.search(r'<meta\s+property="og:image:alt"\s+content="([^"]+)"', html)
    tw_alt = re.search(r'<meta\s+name="twitter:image:alt"\s+content="([^"]+)"', html)
    assert og_alt is not None, "/s/ page missing og:image:alt"
    assert tw_alt is not None, "/s/ page missing twitter:image:alt"
    # anti-vanity: the alt is a non-empty, brand description (not an empty tag)
    assert "AssayMark" in og_alt.group(1) and len(og_alt.group(1)) > 10
    assert og_alt.group(1) == tw_alt.group(1)
    # trust boundary: the alt is static brand text, never the untrusted server name
    assert "Evil" not in og_alt.group(1)
    assert "<script>alert(1)" not in html


def test_favicon_ico_redirect():
    client = TestClient(app)
    resp = client.get("/favicon.ico", follow_redirects=False)
    assert resp.status_code == 301
    assert resp.headers["location"] == "/favicon.svg"


def test_security_txt():
    client = TestClient(app)
    before = dt.datetime.now(dt.timezone.utc)
    resp = client.get("/.well-known/security.txt")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/plain")
    body = resp.text
    assert "Contact: mailto:hello@ai-assaymark.ai" in body
    assert "Canonical: https://ai-assaymark.ai/.well-known/security.txt" in body
    assert "Preferred-Languages: en" in body
    assert "Policy: https://ai-assaymark.ai/dispute" in body

    m = re.search(r"^Expires:\s*(.+)$", body, flags=re.MULTILINE)
    assert m is not None
    expires = dt.datetime.fromisoformat(m.group(1).strip().replace("Z", "+00:00"))
    delta_days = (expires - before).total_seconds() / 86400.0
    assert 360.0 <= delta_days <= 366.0
