"""An agent that starts from the domain alone is told where the machine interfaces are.

Why: on 2026-12-23 a model that began at the home page never found /llms.txt, the MCP endpoint
or the public search, because no page mentioned them."""
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PAGES = ("app/static/landing.html", "scan_view.html", "ask_search_view.html")


@pytest.mark.parametrize("page", PAGES)
def test_page_points_agents_at_llms_txt_the_mcp_endpoint_and_the_search(page):
    html = (ROOT / page).read_text(encoding="utf-8")
    m = re.search(r'<p [^>]*id="for-agents"[^>]*>(.*?)</p>', html, re.S)
    assert m, page
    line = m.group(1)
    for href in ('href="/llms.txt"', 'href="/mcp"', 'href="/servers/search?q='):
        assert href in line, (page, href)
    assert "search_servers" in line and "get_assessment" in line and "no sign-in" in line
    assert "display:none" not in m.group(0) and 'class="hide"' not in m.group(0)     # visible text, not hidden
    assert '<link rel="alternate" type="text/plain" href="/llms.txt"' in html.split("</head>")[0]


def test_the_routes_the_line_names_exist():
    from app import mcp_endpoint, public_pages
    import server_registry_search_api as search
    paths = {r.path for mod in (mcp_endpoint, public_pages, search) for r in mod.router.routes}
    assert {"/mcp", "/llms.txt", "/servers/search", "/s/{server_id:path}"} <= paths
    tools = {t["name"] for t in mcp_endpoint.TOOLS}
    assert {"search_servers", "get_assessment"} <= tools


def test_not_found_page_points_agents_at_llms_txt():
    src = (ROOT / "app/main.py").read_text(encoding="utf-8")
    assert 'Agents and scripts: start at <a href="/llms.txt">/llms.txt</a>' in src
