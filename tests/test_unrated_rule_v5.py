"""Unrated rule version 5: the fault packets of 2026-12-31 (FB002, FB004, FE002, FK006, FL001-FL003)."""
import json

import code_signin
import rating_evidence as R
from app import axis_evidence as AE
from app import rating_view as RV

FULL = {"auth_strength": "STRONG", "capability_scope": "NARROW", "data_sensitivity": "PUBLIC",
        "exposure": "LOCAL", "maintainer_trust": "ESTABLISHED"}


def test_a_description_that_only_repeats_the_name_is_no_description():          # FL001
    for name, text in (("acme-notes", "Acme Notes."), ("owner/acme-notes", "acme notes"),
                       ("acme_notes", "  ACME-NOTES!  "), ("acme-notes", "")):
        assert not R.has_description(text, name), (name, text)
    assert R.has_description("Acme Notes keeps your notes in a local folder.", "acme-notes")
    assert R.has_description("owner", "owner/acme-notes")       # the owner alone is not the name


def test_a_description_in_another_script_is_a_description():
    for text in ("每日AI热点新闻聚合服务", "Сервер для работы с заметками", "노트 관리 서버", "ノート管理サーバー",
                 "เซิร์ฟเวอร์จัดการบันทึก", "AIHOT 每日热点"):
        assert R.has_description(text, "AIHOT"), text
    assert not R.has_description("ＡＩＨＯＴ。", "aihot")            # full-width letters are the same name
    assert not R.has_description("Straße", "STRASSE")


def test_a_security_tool_is_not_self_declared_malicious():                      # FL002
    for text in ("Detects malicious MCP servers before your agent connects.",
                 "Scans for MCP attacks and tool poisoning.",
                 "A firewall that blocks rogue MCP servers.",
                 "Protects against prompt injection attacks."):
        assert not R.self_declared_risk("guard", text), text
    for name, text in (("damn-vulnerable-mcp", ""), ("x", "An intentionally vulnerable server for training."),
                       ("malicious-mcp-server", "Example server."), ("x", "Tool poisoning demo."),
                       ("x", "Deliberately malicious: detects nothing, for a scanner's test suite.")):
        assert R.self_declared_risk(name, text), (name, text)


def test_a_websocket_or_schemeless_endpoint_is_a_running_endpoint():            # FL003
    assert R.kind_of(["wss://quotes.acme.dev/mcp"]) == R.UNCONFIRMED
    assert R.kind_of(["mcp.example.com/sse"]) == R.UNCONFIRMED
    assert R.kind_of(["github.com/acme/notes"]) == R.PACKAGE
    assert R.kind_of(["https://github.com/acme/notes"]) == R.PACKAGE
    assert R.kind_of([]) == R.PACKAGE
    assert AE.listing_urls("wss://quotes.acme.dev/mcp", None) == ["wss://quotes.acme.dev/mcp"]
    ev = RV.evidence_from("mcp_registry", "quotes", "wss://quotes.acme.dev/mcp", "Stock quotes.", None, FULL, None, None)
    assert ev["kind"] == R.UNCONFIRMED and "auth_strength" not in ev["not_applicable"]


def test_an_unclear_handshake_is_not_open_to_anyone():                          # FB004
    assert R.kind_of(["https://mcp.acme.dev/mcp"], "unclear", "OPEN") == R.UNCONFIRMED
    assert R.kind_of(["https://mcp.acme.dev/mcp"], None, "OPEN") == R.OPEN
    assert R.kind_of(["https://mcp.acme.dev/mcp"], "oauth", "OPEN") == R.GATED


def test_an_advisory_in_the_version_record_keeps_the_rating(monkeypatch):       # FB002
    from app import version_ratings_store as VS
    monkeypatch.setattr(VS, "load", lambda: {"checked": "2026-12-31", "packages": {
        "npm:acme-bad": {"versions": [{"version": "1.0.0", "advisories": [{"id": "MAL-2026-1"}]}]},
        "npm:acme-fine": {"versions": [{"version": "1.0.0", "advisories": []}]}}})
    assert RV.package_advisory("https://www.npmjs.com/package/acme-bad")
    assert RV.never_withheld("https://www.npmjs.com/package/acme-bad", "acme-bad", None)
    assert not RV.package_advisory("https://www.npmjs.com/package/acme-fine")
    assert not RV.package_advisory("https://www.npmjs.com/package/acme-unknown")
    assert not RV.package_advisory("https://github.com/acme/bad")
    assert not RV.package_advisory(None)


def test_access_control_applies_when_the_code_opens_a_listener(tmp_path, monkeypatch):   # FE002
    url = "https://github.com/acme/open-listener"
    before = RV.evidence_from("github", "open-listener", url, "Posts to social networks.", None, FULL, None, None)
    assert before["kind"] == R.PACKAGE and before["not_applicable"] == ["auth_strength"]
    f = tmp_path / "list.json"
    f.write_text(json.dumps({"schema": code_signin.SCHEMA, "repositories": {
        "Acme/Open-Listener": {"signin": "none", "listens": "0.0.0.0", "reviewed": "2027-01-01"},
        "acme/unreviewed": {"signin": "none"}, "acme/odd": {"signin": "maybe", "reviewed": "2027-01-01"}}}))
    monkeypatch.setattr(code_signin, "DATA", f)
    code_signin.reset()
    try:
        assert code_signin.observed("acme/unreviewed") is None and code_signin.observed("acme/odd") is None
        after = RV.evidence_from("github", "open-listener", url, "Posts to social networks.", None, FULL, None, None)
        assert after["not_applicable"] == [] and "auth_strength" in after["own_checks"]
        assert after["of"] == before["of"] + 1
    finally:
        monkeypatch.undo()
        code_signin.reset()


def test_the_shipped_list_is_sound():
    d = json.loads(code_signin.DATA.read_text(encoding="utf-8"))
    assert d["schema"] == code_signin.SCHEMA
    assert len(code_signin.load()) == len(d["repositories"])      # every shipped entry is reviewed and well formed
