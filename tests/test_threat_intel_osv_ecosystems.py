"""OSV ecosystem names -- the lookups that could never succeed.

OSV_ECOSYSTEMS held 'CocoaPods', which is not an OSV ecosystem. Every query for
it came back HTTP 400 "invalid ecosystem": one wasted request per server per
hourly cycle (30,625 in the log on 2026-12-25) and no Swift coverage at all.
OSV files those advisories under 'SwiftURL', keyed by repository path.
"""

import contextlib
import io
import os
import types

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(REPO, "threat_intel_ingestor.py")

# From https://osv-vulnerabilities.storage.googleapis.com/ecosystems.txt (2026-12-25).
OSV_KNOWN = {
    "AlmaLinux", "Alpaquita", "Alpine", "Android", "Bitnami", "CRAN", "Chainguard",
    "Debian", "GHC", "GIT", "GitHub Actions", "Go", "Hackage", "Hex", "Julia", "Linux",
    "Mageia", "Maven", "NuGet", "OSS-Fuzz", "Packagist", "Pub", "PyPI", "Red Hat",
    "Rocky Linux", "RubyGems", "SUSE", "SwiftURL", "Ubuntu", "VSCode", "Wolfi",
    "crates.io", "npm", "opam", "openEuler", "openSUSE",
}


class _Resp:
    def __init__(self, status, payload=None, text=""):
        self.status_code = status
        self._payload = payload or {}
        self.text = text

    def json(self):
        return self._payload


def _load():
    mod = types.ModuleType("tii_ecosystems")
    mod.__file__ = SRC
    real = os.makedirs
    os.makedirs = lambda *a, **k: None
    try:
        exec(compile(io.open(SRC, encoding="utf-8").read(), SRC, "exec"), mod.__dict__)
    finally:
        os.makedirs = real
    mod.log = lambda *a, **k: None
    return mod


def test_every_configured_ecosystem_is_an_osv_name():
    mod = _load()
    configured = set(mod.OSV_ECOSYSTEMS) | set(mod.OSV_REPO_ECOSYSTEMS)
    assert configured <= OSV_KNOWN, configured - OSV_KNOWN
    assert "CocoaPods" not in configured
    assert set(mod.OSV_ECOSYSTEM_ALIASES.values()) <= OSV_KNOWN


def test_aliases_map_to_osv_spelling():
    mod = _load()
    assert mod.osv_ecosystem("CocoaPods") == "SwiftURL"
    assert mod.osv_ecosystem(" pypi ") == "PyPI"
    assert mod.osv_ecosystem("cargo") == "crates.io"
    assert mod.osv_ecosystem("npm") == "npm"
    assert mod.osv_ecosystem("SomethingNew") == "SomethingNew"


def test_github_repo_path():
    mod = _load()
    assert mod.github_repo_path("https://github.com/vapor/vapor.git") == "github.com/vapor/vapor"
    assert mod.github_repo_path("https://github.com/a-b/c.d/tree/main") == "github.com/a-b/c.d"
    assert mod.github_repo_path("https://www.npmjs.com/package/left-pad") is None
    assert mod.github_repo_path(None) is None


def test_rejected_ecosystem_is_asked_once():
    mod = _load()
    calls = []

    def post(url, json=None, timeout=None):
        calls.append(json["package"]["ecosystem"])
        if json["package"]["ecosystem"] == "Bogus":
            return _Resp(400, text='{"code":3,"message":"invalid ecosystem"}')
        return _Resp(200, {"vulns": [{"id": "X"}]})

    mod.requests = types.SimpleNamespace(post=post)
    assert mod.query_osv("Bogus", "a") == []
    assert mod.query_osv("Bogus", "b") == []
    assert calls == ["Bogus"]
    assert mod.query_osv("npm", "a") == [{"id": "X"}]
    # The old name is translated before the request, so it is never rejected.
    assert mod.query_osv("CocoaPods", "github.com/o/r") == [{"id": "X"}]
    assert calls[-1] == "SwiftURL"


def test_github_server_is_looked_up_by_repo_path_in_swifturl():
    mod = _load()
    table, asked = [], []
    mod.get_mcp_servers_for_osv_scan = lambda: [
        {"server_id": "s1", "name": "n", "url": "https://github.com/acme/mcp-swift"}]
    vuln = {"id": "GHSA-aaaa-bbbb-cccc", "summary": "mcp server package RCE", "severity": []}

    def query_osv(eco, pkg):
        asked.append((eco, pkg))
        return [vuln] if eco == "SwiftURL" else []

    mod.query_osv = query_osv
    mod.ws_query = lambda sql: {"rows": [{"1": 1}] if any(
        r["threat_type"] in sql for r in table) else []}
    mod.ws_write = lambda t, row: table.append(row) or {"ok": True}
    mod.process_osv_vulns()
    mod.process_osv_vulns()
    assert ("SwiftURL", "github.com/acme/mcp-swift") in asked
    assert ("npm", "mcp-swift") in asked
    assert not any(eco == "CocoaPods" for eco, _ in asked)
    assert len(table) == 1 and table[0]["source"] == "osv"
