"""Public /privacy and /terms pages, and the /mcp tool rules the Claude plugin
(rob531/assaymark-claude-plugin) relies on."""
from app import mcp_endpoint as M


def test_tools_meet_directory_annotation_rules():
    names = {t["name"] for t in M.TOOLS}
    assert names == {"search_servers", "get_assessment"}  # the plugin's skill names these
    for tool in M.TOOLS:
        assert len(tool["name"]) <= 64
        assert tool.get("title"), tool["name"]
        assert tool["annotations"].get("readOnlyHint") is True, tool["name"]


def test_mcp_instructions_do_not_command_the_model():
    r = M.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    text = r["result"]["instructions"]
    assert "Never" not in text and "Use search_servers then" not in text


def test_privacy_page_renders():
    from app import privacy_page
    html = privacy_page.render()
    assert "<h1>Privacy notice</h1>" in html
    assert "<script" not in html


def test_terms_page_renders_with_disclaimer_and_links():
    from app import terms_page
    from app.public_pages import DISCLAIMER, _esc
    html = terms_page.render()
    assert "<h1>Terms of use</h1>" in html
    assert _esc(DISCLAIMER) in html
    assert 'href="/privacy"' in html and 'href="/dispute"' in html
    assert "<script" not in html
