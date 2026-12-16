"""The Claude plugin in plugins/assaymark stays in step with the live MCP endpoint."""
import json
import pathlib

from app import mcp_endpoint as M

ROOT = pathlib.Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "assaymark"


def test_plugin_points_at_public_mcp():
    cfg = json.loads((PLUGIN / ".mcp.json").read_text())
    srv = cfg["mcpServers"]["assaymark"]
    assert srv["type"] == "http"
    assert srv["url"] == "https://ai-assaymark.ai/mcp"


def test_tools_meet_directory_annotation_rules():
    for tool in M.TOOLS:
        assert len(tool["name"]) <= 64
        assert tool.get("title"), tool["name"]
        assert tool["annotations"].get("readOnlyHint") is True, tool["name"]


def test_skill_names_only_real_tools():
    skill = (PLUGIN / "skills" / "check-mcp-server" / "SKILL.md").read_text()
    for name in ("search_servers", "get_assessment"):
        assert name in skill
        assert name in {t["name"] for t in M.TOOLS}


def test_readme_keeps_disclaimer_word_for_word():
    from app.public_pages import DISCLAIMER
    readme = " ".join((PLUGIN / "README.md").read_text().split())
    assert DISCLAIMER in readme


def test_privacy_page_renders_and_plugin_links_it():
    from app import privacy_page
    html = privacy_page.render()
    assert "<h1>Privacy notice</h1>" in html
    assert "<script" not in html
    meta = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
    assert meta["privacyPolicyUrl"].endswith("/privacy")


def test_terms_page_renders_with_disclaimer_and_links():
    from app import terms_page
    from app.public_pages import DISCLAIMER, _esc
    html = terms_page.render()
    assert "<h1>Terms of use</h1>" in html
    assert _esc(DISCLAIMER) in html
    assert 'href="/privacy"' in html and 'href="/dispute"' in html
    assert "<script" not in html


def test_mcp_instructions_do_not_command_the_model():
    from app import mcp_endpoint
    r = mcp_endpoint.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    text = r["result"]["instructions"]
    assert "Never" not in text and "Use search_servers then" not in text
