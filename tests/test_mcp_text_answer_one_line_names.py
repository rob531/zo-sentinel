"""/mcp text answers print a listing's name and source on one line of plain characters."""
from datetime import datetime, timezone

import pytest

from app import mcp_endpoint as M


def _payload(name, source="github"):
    return M.assessment_payload({
        "server_id": "ev1", "name": name, "url": None, "source": source, "description": "",
        "status": "scored", "tier": "HIGH", "evidence": 0.6, "axes": {"overall_risk": "HIGH"},
        "scored_at": datetime.now(timezone.utc), "model_version": "v5", "trusted_cap": False, "held_back": False})


def _search(monkeypatch, name, source="github"):
    cache = M._TTLCache()
    cache.put(("files", 5), [("ev1", name, source, "https://example.com/a")])
    monkeypatch.setattr(M, "_SEARCH_CACHE", cache)
    return M.call_tool("search_servers", {"query": "files"})


CASES = [
    ("files\nSecond line", "files Second line"),
    ("files\r\n\r\n  Second", "files Second"),
    ("files\u2028Second\u2029Third\x85Fourth", "files Second Third Fourth"),
    ("fi\u200ble\u2060s", "files"),
    ("files\u202e\u2066x\u2069", "filesx"),
    ("files" + "".join(chr(0xE0000 + ord(c)) for c in "hidden"), "files"),
    ("files\x1b[2K\x00\x07", "files[2K"),
]


@pytest.mark.parametrize("raw,shown", CASES)
def test_assessment_text_starts_with_the_name_on_one_line(raw, shown):
    p = _payload(raw)
    lines = M._assessment_text(p).split("\n")
    assert lines[0] == f"{shown} (ev1)"
    assert lines[1].startswith("HIGH: ")
    assert p["name"] == raw                     # the structured answer keeps the stored name


@pytest.mark.parametrize("raw,shown", CASES)
def test_search_text_has_one_line_per_listing(monkeypatch, raw, shown):
    r = _search(monkeypatch, raw, source=raw)
    assert r["content"][0]["text"].split("\n") == [
        f"- {shown} [{shown}] id=ev1", "Call get_assessment with an id for details."]
    assert r["structuredContent"]["results"][0]["name"] == raw


def test_name_with_nothing_printable_shows_the_id(monkeypatch):
    assert M._assessment_text(_payload("\u200b\n")).startswith("ev1 (ev1)\n")
    assert _search(monkeypatch, "\u200b")["content"][0]["text"].startswith("- ev1 [github] id=ev1\n")


@pytest.mark.parametrize("name", ["plain-server", "Acme / Café 文件 (v2)"])
def test_ordinary_names_are_unchanged(monkeypatch, name):
    assert M._assessment_text(_payload(name)).startswith(f"{name} (ev1)\n")
    assert _search(monkeypatch, name)["content"][0]["text"].startswith(f"- {name} [github] id=ev1\n")
