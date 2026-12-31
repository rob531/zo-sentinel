"""Fault packets FF008 and FF011: a package-page listing is that package, and a PyPI name is
compared the way PyPI compares it. Both behind VULN_LINK_PACKAGE_IDENTITY, off unless set."""
import pytest

import vuln_identity as V


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv(V.SWITCH, "1")


def test_off_nothing_changes(monkeypatch):
    monkeypatch.delenv(V.SWITCH, raising=False)
    assert V.server_identities("https://www.npmjs.com/package/p8-mcp", "p8-mcp") == set()
    assert V.pkg_key("PyPI", "p11_pkg.mcp") == "pkg:pypi/p11_pkg.mcp"
    assert V.canonical("pkg:pypi/p11_pkg.mcp") == "pkg:pypi/p11_pkg.mcp"


@pytest.mark.parametrize("url,key", [
    ("https://www.npmjs.com/package/p8-mcp", "pkg:npm/p8-mcp"),
    ("https://npmjs.com/package/@Scope/Name/", "pkg:npm/@scope/name"),
    ("https://www.npmjs.com/package/@scope/name/v/1.2.3", "pkg:npm/@scope/name"),
    ("https://www.npmjs.com/package/name?activeTab=versions", "pkg:npm/name"),
    ("https://pypi.org/project/p8py-mcp", "pkg:pypi/p8py-mcp"),
    ("https://pypi.org/project/P8py_Mcp.x/1.0.0/", "pkg:pypi/p8py-mcp-x"),
])
def test_a_registry_page_is_that_package(on, url, key):
    assert V.package_page_key(url) == key and key in V.server_identities(url, None)


@pytest.mark.parametrize("url", [
    "https://www.npmjs.com/~someone", "https://www.npmjs.com/search?q=mcp", "https://www.npmjs.com/package/",
    "https://www.npmjs.com/package/a/b/c", "https://example.com/npmjs.com/package/x",
    "https://evil.example/?u=https://www.npmjs.com/package/x", "https://pypi.org/user/someone/",
    "https://pypi.org/project/", "https://test.pypi.org/project/x", "https://pypi.org/project/a/1.0/extra/more",
    "https://github.com/o/r", "", None])
def test_anything_else_is_no_package(on, url):
    assert V.package_page_key(url) is None


def test_pypi_spelling_is_one_project_on_both_sides(on):
    assert V.pkg_key("PyPI", "p11_pkg.mcp") == V.pkg_key("pypi", "P11-pkg-mcp") == "pkg:pypi/p11-pkg-mcp"
    assert V.canonical("pkg:pypi/p11__pkg..mcp") == "pkg:pypi/p11-pkg-mcp"
    # npm names are not folded: there - _ . are different packages
    assert V.pkg_key("npm", "a_b") != V.pkg_key("npm", "a-b") and V.canonical("pkg:npm/a_b") == "pkg:npm/a_b"
    assert V.canonical("repo:github.com/o/a_b") == "repo:github.com/o/a_b"


def test_the_linker_links_both_cases_and_only_them(on):
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker
    from app.db import Base
    from app.models import McpServerRegistry, VulnAdvisory, VulnLink
    import vuln_registry_linker as L
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    s.add_all([
        McpServerRegistry(server_id="s8a", name="p8-mcp", url="https://www.npmjs.com/package/p8-mcp"),
        McpServerRegistry(server_id="s8b", name="p8py-mcp", url="https://pypi.org/project/p8py-mcp"),
        McpServerRegistry(server_id="s11", name="s11", url="https://github.com/o/s11",
                          meta='{"ecosystem": "PyPI", "package": "p11_pkg.mcp"}'),
        McpServerRegistry(server_id="other", name="p8-mcp-extra", url="https://www.npmjs.com/package/p8-mcp-extra"),
        VulnAdvisory(id="GHSA-8888-8888-888a", feed="osv", severity="CRITICAL", ecosystem="npm", package="p8-mcp",
                     source_url="https://osv.dev/GHSA-8888-8888-888a", identities=["pkg:npm/p8-mcp"]),
        VulnAdvisory(id="GHSA-8888-8888-888b", feed="osv", severity="CRITICAL", ecosystem="PyPI", package="p8py-mcp",
                     source_url="https://osv.dev/GHSA-8888-8888-888b", identities=["pkg:pypi/p8py-mcp"]),
        VulnAdvisory(id="GHSA-bbbb-1111-1111", feed="osv", severity="CRITICAL", ecosystem="PyPI", package="p11-pkg-mcp",
                     source_url="https://osv.dev/GHSA-bbbb-1111-1111", identities=["pkg:pypi/p11-pkg-mcp"]),
    ])
    s.commit()
    assert L.relink(s)["links_created"] == 3
    got = sorted((l.advisory_id, l.server_id, l.match_basis, l.match_value) for l in s.execute(select(VulnLink)).scalars())
    assert got == [("GHSA-8888-8888-888a", "s8a", "package_exact", "pkg:npm/p8-mcp"),
                   ("GHSA-8888-8888-888b", "s8b", "package_exact", "pkg:pypi/p8py-mcp"),
                   ("GHSA-bbbb-1111-1111", "s11", "package_exact", "pkg:pypi/p11-pkg-mcp")]
    assert L.relink(s)["links_created"] == 0


def test_the_dry_run_lists_only_what_the_switch_adds_and_leaves_the_switch_as_it_was(monkeypatch, tmp_path):
    import json, sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "evidence"))
    import vuln_link_dry_run as D
    monkeypatch.delenv(V.SWITCH, raising=False)
    servers = [{"server_id": "s8a", "url": "https://www.npmjs.com/package/p8-mcp", "name": "p8-mcp", "meta": None},
               {"server_id": "s11", "url": "https://github.com/o/s11", "name": "s11", "meta": '{"ecosystem": "PyPI", "package": "p11_pkg.mcp"}'},
               {"server_id": "old", "url": "https://github.com/o/old", "name": "old", "meta": '{"ecosystem": "npm", "package": "old-pkg"}'}]
    advisories = [{"id": "GHSA-A", "severity": "CRITICAL", "ecosystem": "npm", "package": "p8-mcp", "identities": ["pkg:npm/p8-mcp"], "source_url": "x"},
                  {"id": "GHSA-B", "severity": "high", "ecosystem": "PyPI", "package": "p11-pkg-mcp", "identities": None, "source_url": "x"},
                  {"id": "GHSA-C", "severity": None, "ecosystem": "npm", "package": "old-pkg", "identities": ["pkg:npm/old-pkg"], "source_url": "x"}]
    gained, summary = D.dry_run(servers, advisories, [{"advisory_id": "GHSA-C", "server_id": "old"}])
    assert [(g["advisory_id"], g["server_id"], g["why"], g["severity"]) for g in gained] == [
        ("GHSA-A", "s8a", "package_page", "CRITICAL"), ("GHSA-B", "s11", "pypi_spelling", "HIGH")]
    assert summary["links_gained"] == 2 and summary["links_lost"] == 0 and summary["servers_gaining_their_first_link"] == 2
    assert summary["by_reason"] == {"package_page": 1, "pypi_spelling": 1}
    assert V.SWITCH not in __import__("os").environ
    for name, rows in (("s", servers), ("a", advisories), ("l", [])):
        (tmp_path / name).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert D.main(["--servers", str(tmp_path / "s"), "--advisories", str(tmp_path / "a"), "--links", str(tmp_path / "l"),
                   "--out", str(tmp_path / "out")]) == 0
    # a link today's rules already make is not counted as gained, even where it has not been made yet
    assert len((tmp_path / "out" / "gained.jsonl").read_text().splitlines()) == 2
