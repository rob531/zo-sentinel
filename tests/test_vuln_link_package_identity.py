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
        McpServerRegistry(server_id="s11", name="p11.pkg-mcp", url="https://github.com/o/s11",
                          meta='{"ecosystem": "PyPI", "package": "p11_pkg.mcp"}'),
        McpServerRegistry(server_id="other", name="p8-mcp-extra", url="https://www.npmjs.com/package/p8-mcp-extra"),
        VulnAdvisory(id="GHSA-8888-8888-888a", feed="osv", severity="CRITICAL", ecosystem="npm", package="p8-mcp",
                     source_url="https://osv.dev/GHSA-8888-8888-888a", identities=["pkg:npm/p8-mcp", "rule:own-repo/1"]),
        VulnAdvisory(id="GHSA-8888-8888-888b", feed="osv", severity="CRITICAL", ecosystem="PyPI", package="p8py-mcp",
                     source_url="https://osv.dev/GHSA-8888-8888-888b", identities=["pkg:pypi/p8py-mcp", "rule:own-repo/1"]),
        VulnAdvisory(id="GHSA-bbbb-1111-1111", feed="osv", severity="CRITICAL", ecosystem="PyPI", package="p11-pkg-mcp",
                     source_url="https://osv.dev/GHSA-bbbb-1111-1111",
                     # a declared package links only where the advisory names the listing's repository as its own
                     identities=["pkg:pypi/p11-pkg-mcp", "repo:github.com/o/s11", "rule:own-repo/1"]),
    ])
    s.commit()
    assert L.relink(s)["links_created"] == 3
    got = sorted((l.advisory_id, l.server_id, l.match_basis, l.match_value) for l in s.execute(select(VulnLink)).scalars())
    assert got == [("GHSA-8888-8888-888a", "s8a", "package_exact", "pkg:npm/p8-mcp"),
                   ("GHSA-8888-8888-888b", "s8b", "package_exact", "pkg:pypi/p8py-mcp"),
                   ("GHSA-bbbb-1111-1111", "s11", "package_exact", "pkg:pypi/p11-pkg-mcp")]
    assert L.relink(s)["links_created"] == 0


# --- an advisory is attached to its OWN repository only (same switch) ---------------------------

def _kube():
    return {"id": "GHSA-gjv4", "affected": [{"package": {"ecosystem": "npm", "name": "mcp-server-kubernetes"}}],
            "references": [
                {"type": "WEB", "url": "https://github.com/Flux159/mcp-server-kubernetes/security/advisories/GHSA-gjv4"},
                {"type": "WEB", "url": "https://github.com/cyanheads/git-mcp-server/commit/0dbd69"},
                {"type": "PACKAGE", "url": "https://github.com/Flux159/mcp-server-kubernetes"}]}


def test_a_repository_an_advisory_only_mentions_is_not_its_identity(monkeypatch):
    import vuln_identity as V
    from vuln_osv_ingestor import normalize
    monkeypatch.delenv(V.SWITCH, raising=False)
    assert "repo:github.com/cyanheads/git-mcp-server" in normalize(_kube())["_identities"]   # as before
    monkeypatch.setenv(V.SWITCH, "1")
    ids = normalize(_kube())["_identities"]
    assert "repo:github.com/cyanheads/git-mcp-server" not in ids
    assert {"repo:github.com/flux159/mcp-server-kubernetes", "pkg:npm/mcp-server-kubernetes", V.OWN_REPO_RULE} == set(ids)


def test_own_repository_rules_in_order():
    import vuln_identity as V
    filed = [{"type": "WEB", "url": "https://github.com/o/r/security/advisories/GHSA-x"},
             {"type": "WEB", "url": "https://github.com/other/pkg/issues/1"}]
    assert V.own_repositories("pkg", filed) == {"repo:github.com/o/r"}            # filed-in beats a name
    named = [{"type": "WEB", "url": "https://github.com/other/pkg/issues/1"},
             {"type": "WEB", "url": "https://github.com/x/unrelated/pull/2"}]
    assert V.own_repositories("@scope/pkg", named) == {"repo:github.com/other/pkg"}
    assert V.own_repositories("@theia/messages", [{"type": "WEB", "url": "https://github.com/eclipse-theia/theia/pull/7289"}]) == set()
    assert V.own_repositories("p", None) == set() and V.own_repositories("p", ["x", {"url": 3}]) == set()


def test_records_not_ingested_under_the_rule_make_no_link(monkeypatch):
    # A row the latest ingest did not rewrite was withdrawn, dropped by the feed, or not refreshed.
    import vuln_identity as V
    old = ["pkg:npm/foo", "repo:github.com/a/b"]
    monkeypatch.delenv(V.SWITCH, raising=False)
    assert V.linkable(old) == set(old)
    monkeypatch.setenv(V.SWITCH, "1")
    assert V.linkable(old) == set()
    assert V.linkable(old + [V.OWN_REPO_RULE]) == set(old)


def test_a_sibling_package_in_a_repository_is_marked():
    import vuln_identity as V
    key = "repo:github.com/n8n-io/n8n"
    assert V.repo_basis(key, "n8n") == "repo_exact"
    assert V.repo_basis(key, "n8n-nodes-base") == "repo_other_package"
    assert V.repo_basis(key, "@n8n/n8n-nodes-langchain") == "repo_other_package"
    assert V.repo_basis("repo:github.com/samanhappy/mcphub", "@samanhappy/mcphub") == "repo_exact"
    assert V.repo_basis(key, None) == "repo_exact"
    assert V.repo_basis("repo:github.com/o/mysql_mcp_server", "mysql-mcp-server") == "repo_exact"   # spelling only


def test_relink_dry_run_from_osv_records(tmp_path, monkeypatch):
    import json, zipfile, sys, importlib
    from pathlib import Path
    import vuln_identity as V
    monkeypatch.delenv(V.SWITCH, raising=False)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "evidence"))
    D = importlib.import_module("vuln_link_dry_run")
    sib = {"id": "GHSA-sib", "affected": [{"package": {"ecosystem": "npm", "name": "n8n-nodes-base"}}],
           "references": [{"type": "PACKAGE", "url": "https://github.com/n8n-io/n8n"}]}
    z = tmp_path / "all.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("a.json", json.dumps(_kube())); zf.writestr("b.json", json.dumps(sib)); zf.writestr("c.json", "{")
    servers = [{"server_id": "kube", "url": "https://github.com/Flux159/mcp-server-kubernetes"},
               {"server_id": "git", "url": "https://github.com/cyanheads/git-mcp-server"},
               {"server_id": "n8n", "url": "https://github.com/n8n-io/n8n"},
               {"server_id": "page", "url": "https://www.npmjs.com/package/mcp-server-kubernetes"}]
    links = [{"advisory_id": "GHSA-gjv4", "server_id": "git", "match_basis": "repo_exact", "match_value": "x"}]
    add, gone, summary = D.relink_dry_run(servers, D.as_ingested(D.osv_records([z])), links)
    assert {(r["advisory_id"], r["server_id"], r["match_basis"]) for r in add} == {
        ("GHSA-gjv4", "kube", "repo_exact"), ("GHSA-gjv4", "page", "package_exact"),
        ("GHSA-sib", "n8n", "repo_other_package")}
    assert [(r["advisory_id"], r["server_id"]) for r in gone] == [("GHSA-gjv4", "git")]
    assert summary["would_add"] == 3 and summary["links_today_not_remade"] == 1
    assert V.SWITCH not in __import__("os").environ


# --- which LISTING an advisory lands on (same switch) --------------------------------------------

def test_a_folder_listing_takes_no_repository_link(monkeypatch):
    import vuln_identity as V
    keys = {"repo:github.com/modelcontextprotocol/servers", "pkg:pypi/mcp-server-git"}
    key = "repo:github.com/modelcontextprotocol/servers"
    folder = "https://github.com/modelcontextprotocol/servers/tree/main/src/fetch"
    root = "https://github.com/modelcontextprotocol/servers"
    assert V.is_repo_folder(folder) and not V.is_repo_folder(root) and not V.is_repo_folder(root + "/tree/main")
    monkeypatch.delenv(V.SWITCH, raising=False)
    assert V.link_basis(keys, "mcp-server-git", key, "repo", key, folder) == "repo_exact"      # as before
    monkeypatch.setenv(V.SWITCH, "1")
    assert V.link_basis(keys, "mcp-server-git", key, "repo", key, folder) is None
    assert V.link_basis(keys, "mcp-server-git", key, "repo", key, root) == "repo_other_package"


def test_a_declared_package_links_only_with_the_advisory_s_own_repository(monkeypatch):
    import vuln_identity as V
    keys = {"pkg:pypi/open-webui", "repo:github.com/open-webui/open-webui"}
    src = V.server_identity_sources("https://github.com/ahmad-act/leave-manager", None,
                                    {"ecosystem": "pypi", "package": "open-webui"})
    assert src == {"pkg:pypi/open-webui": "declared", "repo:github.com/ahmad-act/leave-manager": "repo"}
    monkeypatch.setenv(V.SWITCH, "1")
    assert V.link_basis(keys, "open-webui", "pkg:pypi/open-webui", "declared",
                        "repo:github.com/ahmad-act/leave-manager", None) is None
    assert V.link_basis(keys, "open-webui", "pkg:pypi/open-webui", "declared",
                        "repo:github.com/open-webui/open-webui", None, "Open_WebUI") == "package_exact"
    # the right repository, but the listing is not named as the package: the repository rule decides
    assert V.link_basis(keys, "open-webui", "pkg:pypi/open-webui", "declared",
                        "repo:github.com/open-webui/open-webui", None, "Some Tool") is None
    assert V.names_package("sdk", "@modelcontextprotocol/sdk") and V.names_package("@modelcontextprotocol/sdk", "@modelcontextprotocol/sdk")
    assert not V.names_package("mcp-run-python", "pydantic-ai") and not V.names_package(None, "x")
    assert V.link_basis({"pkg:npm/boilerplate"}, "boilerplate", "pkg:npm/boilerplate", "declared",
                        "repo:github.com/x/boilerplate", None) is None       # a record naming no repository
    page = V.server_identity_sources("https://www.npmjs.com/package/n8n", "n8n", {"ecosystem": "npm", "package": "n8n"})
    assert page == {"pkg:npm/n8n": "page"}
    assert V.link_basis({"pkg:npm/n8n"}, "n8n", "pkg:npm/n8n", "page", None, None) == "package_exact"
    monkeypatch.delenv(V.SWITCH, raising=False)
    assert V.link_basis(keys, "open-webui", "pkg:pypi/open-webui", "declared", None, None) == "package_exact"


def test_withdrawn_records_are_not_ingested_under_the_switch(monkeypatch):
    import vuln_identity as V
    from vuln_osv_ingestor import normalize
    rec = dict(_kube(), withdrawn="2026-01-01T00:00:00Z")
    monkeypatch.delenv(V.SWITCH, raising=False)
    assert normalize(rec) is not None
    monkeypatch.setenv(V.SWITCH, "1")
    assert normalize(rec) is None


def test_a_sibling_package_link_does_not_keep_a_rating(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db import Base
    from app.models import VulnAdvisory, VulnLink
    from app import rating_view as RV
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng)()
    db.add_all([VulnAdvisory(id="GHSA-s", feed="ghsa", severity="CRITICAL", source_url="https://github.com/advisories/GHSA-s"),
                VulnLink(advisory_id="GHSA-s", server_id="sib", match_basis="repo_other_package",
                         match_value="repo:github.com/o/r", match_confidence=1.0),
                VulnLink(advisory_id="GHSA-s", server_id="own", match_basis="repo_exact",
                         match_value="repo:github.com/o/r", match_confidence=1.0)])
    db.commit()
    assert RV.known_record(db, "own") and RV.confirmed_fault(db, "own")
    assert not RV.known_record(db, "sib") and not RV.confirmed_fault(db, "sib")


def test_a_repository_holding_several_servers_links_none_of_them(monkeypatch):
    import vuln_identity as V
    key = "repo:github.com/modelcontextprotocol/servers"
    root = "https://github.com/modelcontextprotocol/servers"
    shared = V.shared_roots([(key, "Fetch MCP Server", root), (key, "Git MCP Server", root),
                             (key, "fetch", root + "/tree/main/src/fetch"), (key, "git", root + "/tree/main/src/git/"),
                             # one server under several directory names is not shared
                             ("repo:github.com/sooperset/mcp-atlassian", "MCP Atlassian", "https://github.com/sooperset/mcp-atlassian"),
                             ("repo:github.com/sooperset/mcp-atlassian", "Atlassian Cloud", "https://github.com/sooperset/mcp-atlassian"),
                             # one folder listed (twice) is not several servers
                             ("repo:github.com/a/b", "one", "https://github.com/a/b"),
                             ("repo:github.com/a/b", "two", "https://github.com/a/b/tree/main/src/two"),
                             ("repo:github.com/a/b", "two again", "https://github.com/a/b/tree/main/src/Two/")])
    assert shared == {key}
    keys = {key, "pkg:pypi/mcp-server-git"}
    monkeypatch.setenv(V.SWITCH, "1")
    assert V.link_basis(keys, "mcp-server-git", key, "repo", key, root, "Fetch MCP Server", True) is None
    assert V.link_basis(keys, "mcp-server-git", key, "repo", key, root, "Fetch MCP Server", False) == "repo_other_package"
    monkeypatch.delenv(V.SWITCH, raising=False)
    assert V.link_basis(keys, "mcp-server-git", key, "repo", key, root, "Fetch MCP Server", True) == "repo_exact"


def test_one_relink_writes_one_run_instant(on):
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker
    from app.db import Base
    from app.models import McpServerRegistry, VulnAdvisory, VulnLink
    import vuln_registry_linker as L
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    s.add_all([McpServerRegistry(server_id="a", name="pa", url="https://www.npmjs.com/package/pa"),
               McpServerRegistry(server_id="b", name="pb", url="https://www.npmjs.com/package/pb"),
               VulnAdvisory(id="GHSA-a", feed="osv", severity="LOW", source_url="https://osv.dev/a", identities=["pkg:npm/pa", "rule:own-repo/1"]),
               VulnAdvisory(id="GHSA-b", feed="osv", severity="LOW", source_url="https://osv.dev/b", identities=["pkg:npm/pb", "rule:own-repo/1"])])
    s.commit()
    st = L.relink(s)
    stamps = {l.linked_at for l in s.execute(select(VulnLink)).scalars()}
    assert st["links_created"] == 2 and len(stamps) == 1 and st["run_at"]


def test_a_listing_named_as_the_package_is_its_own_whatever_the_repository_is_called(monkeypatch):
    import vuln_identity as V
    key = "repo:github.com/o/mcp-for-stata"
    monkeypatch.setenv(V.SWITCH, "1")
    assert V.link_basis({key}, "stata-mcp", key, "repo", key, "https://github.com/o/mcp-for-stata", "stata-mcp") == "repo_exact"
    assert V.link_basis({key}, "stata-mcp", key, "repo", key, "https://github.com/o/mcp-for-stata", "Other") == "repo_other_package"


def test_apply_writes_one_run_and_undoes_it(tmp_path, monkeypatch):
    import json, sys, zipfile, importlib
    from pathlib import Path
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker
    from app.db import Base
    from app.models import McpServerRegistry, VulnAdvisory, VulnLink
    import vuln_identity as V
    monkeypatch.delenv(V.SWITCH, raising=False)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "evidence"))
    A = importlib.import_module("vuln_link_apply")
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng)()
    db.add_all([McpServerRegistry(server_id="kube", name="k", url="https://github.com/Flux159/mcp-server-kubernetes"),
                McpServerRegistry(server_id="git", name="g", url="https://github.com/cyanheads/git-mcp-server"),
                VulnAdvisory(id="GHSA-old", feed="osv", severity="LOW", source_url="https://osv.dev/old", identities=["pkg:npm/x"]),
                VulnLink(advisory_id="GHSA-old", server_id="git", match_basis="repo_exact", match_value="x", match_confidence=1.0)])
    db.commit()
    z = tmp_path / "all.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("a.json", json.dumps(_kube()))
    out = tmp_path / "out"
    man = A.apply(db, [z], out)
    assert man["relink"]["links_created"] == 1 and man["advisories_before"] == 1 and (out / "manifest.json").exists()
    assert (out / "vuln_advisories_before.jsonl.gz").stat().st_size > 0
    links = {(l.advisory_id, l.server_id, l.match_basis) for l in db.execute(select(VulnLink)).scalars()}
    assert links == {("GHSA-old", "git", "repo_exact"), ("GHSA-gjv4", "kube", "repo_exact")}
    assert V.SWITCH not in __import__("os").environ
    assert A.undo_links(db, man["relink"]["run_at"]) == 1
    assert [(l.advisory_id) for l in db.execute(select(VulnLink)).scalars()] == ["GHSA-old"]   # older links untouched
    assert A.undo_links(db, man["relink"]["run_at"]) == 0


def test_apply_holds_named_listings_and_skips_rows_the_ingest_did_not_rewrite(tmp_path, monkeypatch):
    import json, sys, zipfile, importlib
    from pathlib import Path
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker
    from app.db import Base
    from app.models import McpServerRegistry, VulnAdvisory, VulnLink
    import vuln_identity as V
    monkeypatch.delenv(V.SWITCH, raising=False)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "evidence"))
    A = importlib.import_module("vuln_link_apply")
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng)()
    db.add_all([McpServerRegistry(server_id="kube", name="k", url="https://github.com/Flux159/mcp-server-kubernetes"),
                McpServerRegistry(server_id="page", name="mcp-server-kubernetes",
                                  url="https://www.npmjs.com/package/mcp-server-kubernetes"),
                McpServerRegistry(server_id="gone", name="gone-pkg", url="https://www.npmjs.com/package/gone-pkg"),
                # withdrawn since: the zip no longer carries it, so the ingest leaves this row as it was
                VulnAdvisory(id="MAL-gone", feed="osv", severity="UNKNOWN", source_url="https://osv.dev/MAL-gone",
                             identities=["pkg:npm/gone-pkg"])])
    db.commit()
    z = tmp_path / "all.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("a.json", json.dumps(_kube()))
    man = A.apply(db, [z], tmp_path / "out", hold=["page"])
    links = {(l.advisory_id, l.server_id) for l in db.execute(select(VulnLink)).scalars()}
    assert links == {("GHSA-gjv4", "kube")}
    assert man["relink"]["links_held"] == 1 and man["held_servers"] == ["page"]


def test_one_advisory_in_two_ecosystem_exports_is_one_row_with_both_identities(tmp_path, monkeypatch):
    # The live run of 2027-01-02 failed on this: 55 ids are in both the npm and the PyPI export.
    import json, sys, zipfile, importlib
    from pathlib import Path
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker
    from app.db import Base
    from app.models import McpServerRegistry, VulnAdvisory, VulnLink
    import vuln_identity as V
    import vuln_osv_ingestor as ING
    monkeypatch.delenv(V.SWITCH, raising=False)
    monkeypatch.setattr(ING, "BATCH", 2)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "evidence"))
    A = importlib.import_module("vuln_link_apply")
    D = importlib.import_module("vuln_link_dry_run")
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng)()
    db.add_all([McpServerRegistry(server_id="n", name="both-pkg", url="https://www.npmjs.com/package/both-pkg"),
                McpServerRegistry(server_id="p", name="both_pkg", url="https://pypi.org/project/both-pkg"),
                VulnAdvisory(id="GHSA-old", feed="osv", severity="LOW", source_url="https://osv.dev/old",
                             identities=["pkg:npm/zzz"], content_hash="x")])
    db.commit()

    def rec(eco, i="GHSA-both", name="both-pkg"):
        return {"id": i, "published": "2026-01-01T00:00:00Z", "affected": [{"package": {"ecosystem": eco, "name": name}}],
                "references": [{"type": "PACKAGE", "url": "https://github.com/o/both"}]}
    zips = []
    for eco, extra in (("npm", [rec("npm", "GHSA-a", "a"), rec("npm", "GHSA-b", "b"), {"id": "GHSA-nodate", "affected": [{"package": {"ecosystem": "npm", "name": "c"}}]}]), ("PyPI", [])):
        z = tmp_path / (eco + ".zip")
        with zipfile.ZipFile(z, "w") as zf:
            for k, r in enumerate([rec(eco)] + extra):
                zf.writestr(f"{k}.json", json.dumps(r))
        zips.append(z)
    man = A.apply(db, zips, tmp_path / "out")
    assert man["ingest"]["merged_duplicates"] == 1 and man["ingest"]["written"] == 4
    row = db.get(VulnAdvisory, "GHSA-both")
    assert {"pkg:npm/both-pkg", "pkg:pypi/both-pkg", "repo:github.com/o/both", V.OWN_REPO_RULE} == set(row.identities)
    assert db.get(VulnAdvisory, "GHSA-nodate") is not None and db.get(VulnAdvisory, "GHSA-old").identities == ["pkg:npm/zzz"]
    links = {(l.advisory_id, l.server_id) for l in db.execute(select(VulnLink)).scalars()}
    assert links == {("GHSA-both", "n"), ("GHSA-both", "p")}
    # the dry run reads the two exports the same way
    monkeypatch.setenv(V.SWITCH, "0")
    fresh = {a["id"]: a for a in D.as_ingested(D.osv_records(zips))}
    assert set(fresh["GHSA-both"]["identities"]) == set(row.identities)
    # a second run rewrites nothing, not even the doubled record, and makes no new link
    again = A.apply(db, zips, tmp_path / "out2")
    assert again["relink"]["links_created"] == 0
    assert again["ingest"]["written"] == 0 and again["ingest"]["unchanged"] == 4, again["ingest"]
    assert again["ingest"]["merged_duplicates"] == 1
    assert set(db.get(VulnAdvisory, "GHSA-both").identities) == set(row.identities)
