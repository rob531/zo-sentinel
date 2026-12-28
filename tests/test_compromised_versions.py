"""Compromised-versions line: off by default, exact match only, never part of the rating."""
import json
from datetime import datetime, timezone

import pytest

from app import compromised_versions as C
from app import public_pages as P
from tools.advisories import refresh_compromised_versions as R

URL = "https://www.npmjs.com/package/@postman/postman-mcp-server"


def _view(**kw):
    v = {"server_id": "abc123", "name": "@postman/postman-mcp-server", "url": URL, "source": "npm",
         "description": "Postman MCP server.", "status": "scored", "tier": "MEDIUM", "evidence": 0.71,
         "axes": {"overall_risk": "MEDIUM"}, "scored_at": datetime.now(timezone.utc),
         "model_version": "v5", "trusted_cap": False, "held_back": False}
    v.update(kw)
    return v


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("COMPROMISED_VERSIONS_NOTE", "1")
    C._packages.cache_clear()
    yield
    C._packages.cache_clear()


def test_off_by_default(monkeypatch):
    monkeypatch.delenv("COMPROMISED_VERSIONS_NOTE", raising=False)
    assert C.compromised_versions(URL) is None
    assert C.LABEL not in P.render_page(_view())


def test_line_names_versions_date_advisory_removal_and_current_version(on):
    h = P.render_page(_view())
    e = C.compromised_versions(URL)
    assert C.LABEL in h and "2.4.10, 2.4.11 and 2.4.12" in h and e["published"] in h
    assert f'href="https://osv.dev/vulnerability/{e["advisory"]}"' in h
    assert "removed from npm" in h and e["current_version"] in h and "not part of the rating" in h


def test_rating_is_untouched(on, monkeypatch):
    shown = P.render_page(_view())
    monkeypatch.setenv("COMPROMISED_VERSIONS_NOTE", "0")
    hidden = P.render_page(_view())
    start = shown.index("<p class=\"note\"><b>" + C.LABEL)
    end = shown.index("</p>", start) + len("</p>")
    assert shown[:start] + shown[end:] == hidden  # the line is the only difference
    assert 'content="noindex' not in shown


def test_exact_package_only(on):
    for url in ("https://github.com/postmanlabs/postman-mcp-server",          # a repository, not the package
                "https://www.npmjs.com/package/postman-mcp-server",            # lookalike without the scope
                "https://www.npmjs.com/package/@postman/postman-mcp-server-x",
                "https://www.npmjs.com/package/@postman/postman-mcp-server/v/2.4.11",
                "http://www.npmjs.com/package/@postman/postman-mcp-server",
                "https://www.npmjs.com.evil.example/package/@postman/postman-mcp-server",
                "https://www.npmjs.com/package/@postman/postman-mcp-server?x=1", None, "", "not a url"):
        assert C.compromised_versions(url) is None, url
    assert C.compromised_versions(URL + "/") is not None
    assert C.package_key("https://pypi.org/project/Some_Pkg/") == "pypi:some-pkg"


def test_committed_file_is_sound_and_has_no_package_without_a_clean_release():
    d = json.loads(C.DATA.read_text(encoding="utf-8"))
    assert d["packages"] and set(d["packages"]) <= set(d["reviewed"])
    for k, e in d["packages"].items():
        assert R.KEY.match(k) and C._sound(e), k


def test_unsound_entry_shows_nothing(on, tmp_path, monkeypatch):
    bad = {"checked": "2026-12-23", "packages": {"npm:@postman/postman-mcp-server": {
        "versions": ["2.4.12"], "advisory": "MAL-2025-190909", "published": "2025-11-24",
        "removed": True, "current_version": "2.4.12"}}}  # current release is a named one
    f = tmp_path / "c.json"
    f.write_text(json.dumps(bad), encoding="utf-8")
    monkeypatch.setattr(C, "DATA", f)
    C._packages.cache_clear()
    assert C.compromised_versions(URL) is None
    f.write_text("{not json", encoding="utf-8")
    C._packages.cache_clear()
    assert C.compromised_versions(URL) is None and C.LABEL not in P.render_page(_view())


def test_hostile_values_are_escaped_or_refused(on, tmp_path, monkeypatch):
    e = {"versions": ["1.0.0<script>"], "advisory": "MAL-1", "published": "2025-11-24", "removed": True,
         "current_version": "2.0.0"}
    f = tmp_path / "c.json"
    f.write_text(json.dumps({"checked": "<b>", "packages": {"npm:@postman/postman-mcp-server": e}}), encoding="utf-8")
    monkeypatch.setattr(C, "DATA", f)
    C._packages.cache_clear()
    assert C.compromised_versions(URL) is None
    e["versions"] = ["1.0.0"]
    f.write_text(json.dumps({"checked": "<b>", "packages": {"npm:@postman/postman-mcp-server": e}}), encoding="utf-8")
    C._packages.cache_clear()
    assert "checked <b>" not in P.render_page(_view()) and "checked &lt;b&gt;" in P.render_page(_view())


def test_refresh_rules():
    recs = [{"id": "MAL-2", "published": "2025-11-25", "versions": ["1.0.2"], "references": []},
            {"id": "MAL-1", "published": "2025-11-24", "versions": ["1.0.10", "1.0.9"], "references": []}]
    e, why = R.build_entry(recs, {"current": "1.1.0", "published": ["1.0.0", "1.1.0"]})
    assert why is None and e["versions"] == ["1.0.2", "1.0.9", "1.0.10"] and e["removed"] is True
    assert e["advisory"] == "MAL-1" and e["other_advisories"] == ["MAL-2"]
    assert R.build_entry(recs, {"current": "1.1.0", "published": ["1.0.9", "1.1.0"]})[0]["removed"] is False
    # Whole-package advisories name no exact versions; a package with no clean release never qualifies.
    assert R.build_entry([{"id": "MAL-3", "published": "2025-09-26", "versions": [], "references": []}],
                         {"current": "1.0.18", "published": ["1.0.18"]})[0] is None
    assert R.build_entry(recs, {"current": None, "published": []})[0] is None
    assert R.build_entry(recs, {"current": "1.0.9", "published": ["1.0.9"]})[0] is None
    # npm's placeholder left after a takedown is not a clean release.
    assert R.build_entry(recs, {"current": "0.0.1-security", "published": ["0.0.1-security"]})[0] is None


def test_label_does_not_claim_past_or_state_the_report_as_fact(on):
    assert "past" not in C.LABEL.lower() and "reported" in C.LABEL
    rolled_back = C.compromised_versions("https://www.npmjs.com/package/@antv/mcp-server-chart")
    assert rolled_back and "reported as compromised" in C.sentence(rolled_back)
    one = C.compromised_versions("https://www.npmjs.com/package/@browserbasehq/mcp")
    assert C.label(one) == C.LABEL_ONE and C.label(rolled_back) == C.LABEL
    assert "earlier" not in C.sentence(rolled_back) and "past" not in C.sentence(rolled_back).lower()


def test_refresh_normalises_pypi_names_like_the_page_matcher():
    assert R.norm_key("PyPI:Some_Pkg.Name") == "pypi:some-pkg-name" == C.package_key("https://pypi.org/project/Some_Pkg.Name/")
    assert R.norm_key("npm:@Scope/Pkg_Name") == "npm:@scope/pkg_name"  # npm names are not folded
