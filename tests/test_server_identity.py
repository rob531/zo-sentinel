"""Server identity (0018): one server, one assessment, however many directories list it.

Standing guard. If any public surface stops resolving through app/identity.py,
or the rules start merging distinct servers that share a repo (#1471), this fails.
"""
import json
import pathlib
import sys

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "canonical"))

import identity_links  # noqa: E402
import identity_rules as R  # noqa: E402


def L(sid, src, name, url=None, meta=None, tier=None):
    return R.parse_listing(sid, src, url, name, json.dumps(meta) if meta else None, tier)


def proven(ls, *ids):
    """The same listings after identity_judge proved the repository these packages name (identity_links)."""
    links = {l.server_id: l.claimed_repo for l in ls if l.server_id in ids and l.claimed_repo}
    return [identity_links.apply(l, links) for l in ls]


def by_id(asg):
    return {a.server_id: a for a in asg}


# --------------------------------------------------------------------------- rules
def test_cross_directory_listings_of_one_server_merge():
    ls = [
        L("gh", "github", "supabase-community/supabase-mcp",
          "https://github.com/supabase-community/supabase-mcp", tier="MEDIUM"),
        L("gl", "glama", "Supabase MCP Server",
          "https://github.com/supabase-community/supabase-mcp/", tier="CRITICAL"),
        L("pu", "pulsemcp", "supabase-mcp", "https://github.com/Supabase-Community/supabase-mcp.git"),
        L("np", "npm", "@supabase/mcp-server-supabase", "https://www.npmjs.com/package/@supabase/mcp-server-supabase",
          meta={"name": "@supabase/mcp-server-supabase",
                "repository": {"type": "git", "url": "git+https://github.com/supabase-community/supabase-mcp.git"}}),
        L("py", "pypi", "supabase-mcp-server", "https://pypi.org/project/supabase-mcp-server/",
          meta={"repository_url": "https://github.com/supabase-community/supabase-mcp"}, tier="MEDIUM"),
    ]
    assert by_id(R.assign(ls))["np"].canonical_server_id == "np"    # '@supabase' only starts like the owner
    assert by_id(R.assign(ls))["py"].canonical_server_id == "py"
    a = by_id(R.assign(proven(ls, "np", "py")))
    assert len({x.identity_key for x in a.values()}) == 1
    assert {x.canonical_server_id for x in a.values()} == {"gh"}   # scored + highest-priority source
    assert a["gl"].identity_class == "merged"


def test_repo_url_is_not_identity_distinct_names_stay_separate():
    # #1471: one monorepo URL, many different servers (no package info).
    url = "https://github.com/codespar/mcp-dev-latam"
    ls = [L(f"c{i}", "glama", n, url, tier=t) for i, (n, t) in
          enumerate([("mcp-nubank", "HIGH"), ("mcp-nupay", "LOW"), ("mcp-omie", None), ("Wompi", "MEDIUM")])]
    a = R.assign(ls)
    assert len({x.identity_key for x in a}) == 4
    assert all(x.canonical_server_id == x.server_id for x in a)


def test_multi_package_repo_keeps_each_package_separate():
    repo = {"repository": "https://github.com/codespar/mcp-dev-latam"}
    ls = [L("p1", "npm", "@codespar/mcp-nubank", meta={**repo, "name": "@codespar/mcp-nubank"}, tier="HIGH"),
          L("p2", "npm", "@codespar/mcp-nupay", meta={**repo, "name": "@codespar/mcp-nupay"}, tier="LOW"),
          L("g1", "glama", "mcp-nubank", "https://github.com/codespar/mcp-dev-latam"),
          L("g0", "github", "codespar/mcp-dev-latam", "https://github.com/codespar/mcp-dev-latam")]
    a = by_id(R.assign(ls))
    assert a["p1"].identity_key != a["p2"].identity_key
    assert a["g1"].canonical_server_id == "p1"            # same name as the package joins it
    assert a["g0"].canonical_server_id == "g0"            # the repo listing stays the repo
    assert a["p1"].identity_class == "multi_package"


def test_mirror_republisher_never_merges():
    repo = {"repository": "https://github.com/acme/weather-mcp"}
    ls = [L("o", "npm", "weather-mcp", meta={**repo, "name": "weather-mcp"}, tier="LOW"),
          L("m", "npm", "@mseep/weather-mcp", meta={**repo, "name": "@mseep/weather-mcp"}, tier="HIGH"),
          L("g", "github", "acme/weather-mcp", "https://github.com/acme/weather-mcp")]
    a = by_id(R.assign(proven(ls, "o", "m")))
    assert a["m"].canonical_server_id == "m" and a["m"].identity_class == "mirror"
    assert a["o"].identity_key == a["g"].identity_key != a["m"].identity_key


def test_monorepo_children_are_separate_and_packages_find_their_dir():
    ls = [L("fs", "github", "filesystem",
            "https://github.com/modelcontextprotocol/servers/tree/main/src/filesystem", tier="MEDIUM"),
          L("git", "github", "git", "https://github.com/modelcontextprotocol/servers/tree/main/src/git", tier="LOW"),
          L("npfs", "npm", "@modelcontextprotocol/server-filesystem",
            meta={"name": "@modelcontextprotocol/server-filesystem",
                  "repository": {"url": "git+https://github.com/modelcontextprotocol/servers.git",
                                 "directory": "src/filesystem"}})]
    a = by_id(R.assign(ls))
    assert a["fs"].identity_key != a["git"].identity_key
    assert a["npfs"].canonical_server_id == "fs"


def test_same_url_exact_duplicates_merge():
    ls = [L("a", "glama", "foo-mcp", "https://github.com/x/foo-mcp"),
          L("b", "glama", "foo-mcp", "https://github.com/x/foo-mcp")]
    assert len({x.canonical_server_id for x in R.assign(ls)}) == 1


def test_remote_endpoint_duplicates_merge_but_differing_hosts_do_not():
    ls = [L("r1", "mcp_registry", "Acme", "https://mcp.acme.com/mcp"),
          L("r2", "pulsemcp", "Acme remote", "https://mcp.acme.com/mcp/"),
          L("r3", "pulsemcp", "Other", "https://mcp.other.com/mcp")]
    a = by_id(R.assign(ls))
    assert a["r1"].identity_key == a["r2"].identity_key != a["r3"].identity_key


def test_canonical_is_sticky_and_repicks_when_it_has_no_tier():
    ls = proven([L("a", "npm", "foo", meta={"name": "foo", "repository": "https://github.com/x/foo"}, tier="LOW"),
                 L("b", "github", "x/foo", "https://github.com/x/foo", tier="MEDIUM")], "a")
    key = R.assign(ls)[0].identity_key
    assert {x.canonical_server_id for x in R.assign(ls, {key: "a"})} == {"a"}       # sticky
    ls2 = proven([L("a", "npm", "foo", meta={"name": "foo", "repository": "https://github.com/x/foo"}),
                  ls[1]], "a")
    assert {x.canonical_server_id for x in R.assign(ls2, {key: "a"})} == {"b"}      # re-pick


def test_assignment_is_deterministic_and_idempotent():
    ls = [L(str(i), s, "foo", "https://github.com/x/foo") for i, s in enumerate(["glama", "pulsemcp", "github"])]
    first = R.assign(ls)
    cur = {a.identity_key: a.canonical_server_id for a in first}
    assert sorted(map(str, first)) == sorted(map(str, R.assign(list(reversed(ls)), cur)))


def test_every_listing_gets_exactly_one_assignment():
    ls = [L("n", "smithery", None), L("m", "npm", "bar"), L("u", "glama", "baz", "not a url")]
    a = R.assign(ls)
    assert sorted(x.server_id for x in a) == ["m", "n", "u"]


def test_sync_offline_stats_from_csv(tmp_path):
    import csv
    import identity_sync as S
    p = tmp_path / "reg.csv"
    with open(p, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["server_id", "registry_source", "url", "name", "metadata", "risk_tier"])
        w.writerow(["gh", "github", "https://github.com/x/foo", "x/foo", "", "LOW"])
        w.writerow(["gl", "glama", "https://github.com/x/foo", "foo", "", "CRITICAL"])
        w.writerow(["z", "glama", "https://github.com/y/zed", "zed", "", "HIGH"])
    ls = S.from_csv(str(p))
    st = S.stats(ls, R.assign(ls))
    assert st["listings"] == 3 and st["servers"] == 2 and st["merged_groups"] == 1
    assert st["split_tier_groups_as_listed"] == 1 and st["split_tier_groups_as_served"] == 0
    assert st["scored_servers"] == 2


# --------------------------------------------------------------------------- serving
@pytest.fixture()
def db(monkeypatch):
    from app.db import Base
    from app import models as Mo
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng)
    with S() as s:
        for sid, src, name, url, tier in [("gh", "github", "x/foo", "https://github.com/x/foo", "LOW"),
                                          ("gl", "glama", "foo", "https://glama.ai/mcp/servers/foo", "CRITICAL"),
                                          ("z", "glama", "zed", "https://github.com/y/zed", "MEDIUM")]:
            s.add(Mo.McpServerRegistry(server_id=sid, registry_source=src, name=name, url=url, risk_tier=tier))
        for sid, canon in [("gh", "gh"), ("gl", "gh"), ("z", "z")]:
            s.add(Mo.ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                                    identity_class="merged" if canon == "gh" else "single",
                                    canonical_server_id=canon, rule=R.RULES_VERSION))
        s.commit()
    from app import public_pages as P
    monkeypatch.setattr(P, "_session", lambda: S())
    return S


def test_resolver_and_fail_open(db):
    from app.identity import also_listed, canonical_map, canonical_of
    with db() as s:
        assert canonical_of(s, "gl") == "gh" and canonical_of(s, "gh") == "gh"
        assert canonical_of(s, "unknown") == "unknown"
        assert canonical_map(s, ["gl", "z", "q"]) == {"gl": "gh", "z": "z", "q": "q"}
        assert also_listed(s, "gh") == [("glama", "https://glama.ai/mcp/servers/foo")]
    eng = create_engine("sqlite://")
    with sessionmaker(bind=eng)() as s:        # no table at all: resolves to itself
        assert canonical_of(s, "gl") == "gl"


def test_alias_page_redirects_and_badge_serves_canonical(db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app import public_pages as P
    seen = []
    monkeypatch.setattr(P, "load_public_view", lambda d, sid: seen.append(sid) or None)
    app = FastAPI()
    app.include_router(P.router)
    c = TestClient(app)
    r = c.get("/s/gl", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/s/gh"
    c.get("/badge/gl.svg")
    assert seen[-1] == "gh"


def test_mcp_get_assessment_and_search_collapse(db, monkeypatch):
    from app import mcp_endpoint as M
    from app import public_pages as P
    monkeypatch.setattr(P, "load_public_view", lambda d, sid: {
        "server_id": sid, "name": sid, "source": "github", "url": None, "held_back": False,
        "status": "unassessed", "tier": None})
    out = M.call_tool("get_assessment", {"server_id": "gl"})
    assert out["structuredContent"]["server_id"] == "gh"
    assert out["structuredContent"]["requested_server_id"] == "gl"
    with db() as s:
        rows = M.collapse_to_identity(s, [("gl", "foo", "glama", "u1", "CRITICAL"),
                                          ("gh", "x/foo", "github", "https://github.com/x/foo", "LOW"),
                                          ("z", "zed", "glama", "u3", "MEDIUM")])
    ranked = M.rank_search_rows(rows, "foo")
    assert [r[0] for r in ranked] == ["gh", "z"]


def test_dashboard_counts_are_per_server(db):
    import dashboard_summary_api as D
    with db() as s:
        out = D.compute_summary(s)
    assert out["registry_total"] == 2 and out["listings_total"] == 3 and out["scored"] == 2
    assert out["risk_distribution"] == {"LOW": 1, "MEDIUM": 1}


def test_public_surfaces_resolve_through_identity():
    """Static guard: removing identity resolution from any public surface fails CI."""
    pp = (ROOT / "app" / "public_pages.py").read_text()
    me = (ROOT / "app" / "mcp_endpoint.py").read_text()
    mn = (ROOT / "app" / "main.py").read_text()
    ds = (ROOT / "dashboard_summary_api.py").read_text()
    assert "canonical_info(" in pp and "canonical_of(" in pp, "server page + badge must resolve"
    assert 'not_alias_sql("r.server_id")' in pp, "sitemap must exclude alias listings"
    assert "canonical_of(" in me and "collapse_to_identity(db, cands" in me, "/mcp must resolve"
    assert "alias_tier_counts(" in mn, "landing scored count must be per server"
    assert "alias_tier_source_counts(" in ds, "dashboard counts + source list must be per server, one snapshot"
    # counts must stay off the request path (v177: an anti-join on every page load)
    assert "BackgroundValue(" in mn and "BackgroundValue(" in ds


def test_no_tier_written_to_alias_rows():
    """#1471 invariant: identity never copies a tier onto another row."""
    src = (ROOT / "tools" / "canonical" / "identity_sync.py").read_text().lower()
    assert "update mcp_server_registry" not in src and "insert into mcp_server_registry" not in src


def test_prod_source_names_npm_official_and_candidate_promoter():
    ls = [L("o", "npm_official", "@acme/foo-mcp", meta={"name": "@acme/foo-mcp"}),
          L("n", "npm", "@acme/foo-mcp", meta={"name": "@acme/foo-mcp"}, tier="LOW"),
          L("c", "candidate_promoter", "acme/foo-mcp"),
          L("g", "github", "acme/foo-mcp", "https://github.com/acme/foo-mcp", tier="MEDIUM")]
    a = by_id(R.assign(ls))
    assert a["o"].canonical_server_id == "n"            # same package, no repo link
    assert a["c"].canonical_server_id == "g"            # owner/repo slug -> the repo


# --------------------------------------------------------------------------- identity-v2 (real-data review)
def test_registry_search_urls_and_homepages_are_not_endpoints():
    ls = [L(f"r{i}", "mcp_registry", n, f"https://registry.modelcontextprotocol.io/v0/servers?search={n}",
            tier=t) for i, (n, t) in enumerate([("io.a/x", "HIGH"), ("io.b/y", "LOW")])]
    ls += [L("h1", "pulsemcp", "Memory A", "https://memoryapi.org"),
           L("h2", "pulsemcp", "Memory B", "https://memoryapi.org/")]
    assert len({x.canonical_server_id for x in R.assign(ls)}) == 4
    assert R.norm_endpoint("https://mcp.acme.com/mcp?tenant=1") != R.norm_endpoint("https://mcp.acme.com/mcp?tenant=2")


def test_fork_package_with_foreign_scope_does_not_join_original():
    ls = [L("g", "github", "floriscornel/teams-mcp", "https://github.com/floriscornel/teams-mcp", tier="LOW"),
          L("f", "npm", "@someone/teams-mcp",
            meta={"name": "@someone/teams-mcp", "repository": "https://github.com/floriscornel/teams-mcp"},
            tier="HIGH"),
          L("o", "npm", "@floriscornel/teams-mcp",
            meta={"name": "@floriscornel/teams-mcp", "repository": "https://github.com/floriscornel/teams-mcp"})]
    a = by_id(R.assign(ls))
    assert a["f"].canonical_server_id == "f"
    assert a["o"].canonical_server_id == "g"


def test_display_name_differing_from_slug_is_same_server():
    ls = [L("g", "github", "tembo-io/mcp", "https://github.com/tembo-io/mcp", tier="LOW"),
          L("gl", "glama", "Tembo MCP Server", "https://github.com/tembo-io/mcp", tier="HIGH"),
          L("p", "pulsemcp", "Tembo", "https://github.com/tembo-io/mcp")]
    assert {x.canonical_server_id for x in R.assign(ls)} == {"g"}


def test_platform_binaries_join_parent_and_new_mirror_prefixes():
    assert R.name_sig("mcp-cron-linux-arm64") == R.name_sig("mcp-cron")
    assert R.name_sig("jira-mcp-server-win32-x64") == R.name_sig("jira-mcp-server")
    assert R.is_mirror("@mcpflow.io/foo") and R.is_mirror("@pseem/foo") and R.is_mirror("@mcp-registry/foo")


def test_v21_owner_name_glued_mcp_and_claimed_foreign_scope():
    # owner name counts as the repo's name even when a directory lists 2+ names
    url = "https://github.com/awslabs/mcp"
    ls = [L("g", "github", "awslabs/mcp", url, tier="LOW"), L("a", "glama", "AWS Labs", url),
          L("x", "glama", "Billing Helper", url), L("y", "glama", "Cost Explorer", url)]
    a = by_id(R.assign(ls))
    assert a["a"].canonical_server_id == "g"
    assert a["x"].identity_key != a["y"].identity_key != a["g"].identity_key
    assert R.name_sig("reinvent2025mcp") == R.name_sig("re-invent-2025-mcp")
    # a foreign-scope package rejoins when a directory row on the repo names it exactly
    repo = "https://github.com/chartobserver/chart-mcp"
    ls = [L("g", "github", "chartobserver/chart-mcp", repo, tier="LOW"),
          L("gl", "glama", "@chartobs/chart-mcp", repo),
          L("p", "npm", "@chartobs/chart-mcp", meta={"name": "@chartobs/chart-mcp", "repository": repo})]
    assert {x.canonical_server_id for x in R.assign(ls)} == {"g"}


def test_v21_platform_binary_never_canonical():
    meta = {"repository": "https://github.com/startrust/trustcode"}
    ls = [L("b", "npm", "@startrust/trustcode-darwin-x64", meta={**meta, "name": "@startrust/trustcode-darwin-x64"},
            tier="LOW"),
          L("m", "npm", "@startrust/trustcode", meta={**meta, "name": "@startrust/trustcode"}, tier="LOW")]
    assert {x.canonical_server_id for x in R.assign(ls)} == {"m"}


def test_v22_monorepo_children_do_not_join_root_by_containment():
    url = "https://github.com/dave-london/pare"
    ls = [L("g", "github", "Dave-London/Pare", url, tier="LOW")] + \
         [L(f"r{i}", "mcp_registry", f"pare-{n}", url) for i, n in enumerate(["docker", "git", "npm"])]
    a = R.assign(ls)
    assert len({x.identity_key for x in a}) == 4


def test_v22_repo_rows_not_pulled_into_a_fork_package():
    repo = "https://github.com/microsoft/playwright-mcp"
    ls = [L("g", "github", "microsoft/playwright-mcp", repo, tier="LOW"),
          L("gl", "glama", "Playwright MCP Server", repo),
          L("f", "npm", "playwright-lf-mcp", meta={"name": "playwright-lf-mcp", "repository": repo}, tier="HIGH"),
          L("o", "npm", "@microsoft/playwright-mcp", meta={"name": "@microsoft/playwright-mcp", "repository": repo})]
    a = by_id(R.assign(proven(ls, "f")))
    assert a["gl"].canonical_server_id == a["g"].canonical_server_id == a["o"].canonical_server_id
    assert a["g"].identity_key != a["f"].identity_key
    assert R.name_sig("octocode-ai-linux-x64-baseline") == R.name_sig("octocode-ai")


def test_v23_collection_repo_with_one_child_package_keeps_repo_rows_apart():
    repo = "https://github.com/kindrat86/agentmail"
    ls = [L("g", "github", "kindrat86/agentmail", repo, tier="LOW"),
          L("p", "npm", "sanctions-mcp", meta={"name": "sanctions-mcp", "repository": repo}, tier="HIGH"),
          L("gl", "glama", "Sanctions MCP", repo)]
    # an unproven package still shows that the repo holds several servers: no other row moves to the repo
    assert {k: x.canonical_server_id for k, x in by_id(R.assign(ls)).items()} == {"g": "g", "p": "p", "gl": "gl"}
    a = by_id(R.assign(proven(ls, "p")))
    assert a["g"].canonical_server_id == "g" and a["p"].canonical_server_id == "p"
    assert a["gl"].canonical_server_id == "p"


def test_v23_redirect_302_until_canonical_scored_and_missing_canonical_fails_open(db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app import models as Mo
    from app import public_pages as P
    from app.identity import canonical_of
    with db() as s:
        s.add(Mo.McpServerRegistry(server_id="u", registry_source="github", name="u"))
        s.add(Mo.McpServerRegistry(server_id="ua", registry_source="glama", name="u"))
        s.add(Mo.ServerIdentity(server_id="u", base_key="ku", identity_key="ku", identity_class="merged",
                                canonical_server_id="u", rule="t"))
        s.add(Mo.ServerIdentity(server_id="ua", base_key="ku", identity_key="ku", identity_class="merged",
                                canonical_server_id="u", rule="t"))
        s.add(Mo.ServerIdentity(server_id="z2", base_key="kx", identity_key="kx", identity_class="merged",
                                canonical_server_id="gone", rule="t"))
        s.commit()
        assert canonical_of(s, "z2") == "z2"            # canonical vanished -> self
    monkeypatch.setattr(P, "load_public_view", lambda d, sid: None)
    app = FastAPI()
    app.include_router(P.router)
    c = TestClient(app)
    r = c.get("/s/ua", follow_redirects=False)
    assert r.status_code == 302 and r.headers["cache-control"] == "no-store"
    assert c.get("/s/gl", follow_redirects=False).status_code == 301


def test_v23_kill_switch_and_dashboard_fail_open(db, monkeypatch):
    import dashboard_summary_api as D
    from app.identity import canonical_of
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    with db() as s:
        assert canonical_of(s, "gl") == "gl"
        assert D.compute_summary(s)["registry_total"] == 3
    monkeypatch.delenv("IDENTITY_RESOLVE")
    eng = create_engine("sqlite://")
    from app import models as Mo
    Mo.McpServerRegistry.__table__.create(eng)      # registry only, no identity table
    with sessionmaker(bind=eng)() as s:
        s.add(Mo.McpServerRegistry(server_id="a", risk_tier="LOW")); s.commit()
        assert D.compute_summary(s)["registry_total"] == 1


def test_v24_owner_scoped_and_shared_word_packages_stay_with_their_repo():
    for repo, pkg in [("https://github.com/railwayapp/railway-mcp-server", "@railway/mcp-server"),
                      ("https://github.com/truval/truval", "@truval/mcp-server"),
                      ("https://github.com/taylorwilsdon/google_workspace_mcp", "workspace-mcp")]:
        ls = [L("g", "github", repo.split("github.com/")[1], repo, tier="LOW"),
              L("p", "npm", pkg, meta={"name": pkg, "repository": repo}),
              L("gl", "glama", "Some Display Name", repo)]
        assert {x.canonical_server_id for x in R.assign(proven(ls, "p"))} == {"g"}, pkg


def test_v24_sitemap_fails_open_and_also_listed_honours_switch(db, monkeypatch):
    from app import public_pages as P
    from app.identity import also_listed

    class FakeDb:
        calls = []
        bind = None

        def begin_nested(self):
            class Ctx:
                def __enter__(s): return s
                def __exit__(s, *a): return False
            return Ctx()

        def execute(self, stmt, params=None):
            sql = str(stmt)
            self.calls.append(sql)
            if "server_identity" in sql:
                raise RuntimeError("relation server_identity does not exist")

            class R:
                def all(s): return [("abc",)]
            return R()
    shards = P.sitemap_shards(FakeDb())
    assert sum(len(v) for v in shards.values()) == 1
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    with db() as s:
        assert also_listed(s, "gh") == []


def test_v25_library_word_siblings_stand_apart_server_words_still_merge():
    # Argon round 3: '@kubb/plugin-ts' is a sibling library, not the repo's MCP server.
    for repo, pkg in [("https://github.com/kubb-labs/kubb-mcp", "@kubb/plugin-ts"),
                      ("https://github.com/dojops/dojops-mcp", "@dojops/api")]:
        ls = [L("g", "github", repo.split("github.com/")[1], repo, tier="MEDIUM"),
              L("p", "npm", pkg, meta={"name": pkg, "repository": repo}, tier="HIGH")]
        got = _canon(ls)
        assert got == {"g": "g", "p": "p"}, (pkg, got)
    # server-generic words only -> still the owner's server
    repo = "https://github.com/railwayapp/railway-mcp-server"
    ls = [L("g", "github", "railwayapp/railway-mcp-server", repo, tier="LOW"),
          L("p", "npm", "@railway/mcp-server", meta={"name": "@railway/mcp-server", "repository": repo})]
    assert {x.canonical_server_id for x in R.assign(proven(ls, "p"))} == {"g"}


def _canon(ls):
    """Name rules only: every package here is one whose repository was proven."""
    return {a.server_id: a.canonical_server_id for a in R.assign(proven(ls, *(l.server_id for l in ls)))}


def test_v26_owner_stem_and_cli_sdk_suffix_recover_the_repos_own_package():
    for repo, pkg in [("https://github.com/lazymac2x/weather-api", "lazymac-mcp-weather"),
                      ("https://github.com/raalarcon9705/jira-mcp", "raalarcon-jira-mcp-server"),
                      ("https://github.com/acme/memoir", "memoir-cli"),
                      ("https://github.com/hcengineering/huly", "huly-mcp-sdk")]:
        ls = [L("g", "github", repo.split("github.com/")[1], repo, tier="LOW"),
              L("p", "npm", pkg, meta={"name": pkg, "repository": repo})]
        assert set(_canon(ls).values()) == {"g"}, pkg
    # a fork-named package still stands apart
    repo = "https://github.com/google/adk-python"
    ls = [L("g", "github", "google/adk-python", repo, tier="LOW"),
          L("p", "pypi", "adk-fork-tools", meta={"name": "adk-fork-tools", "repository": repo})]
    assert _canon(ls) == {"g": "g", "p": "p"}


def test_v26_library_only_package_vs_library_word_repo_and_empty_words():
    repo = "https://github.com/acme/widget-api-mcp"
    ls = [L("g", "github", "acme/widget-api-mcp", repo, tier="LOW"),
          L("p", "npm", "@acme/api", meta={"name": "@acme/api", "repository": repo}, tier="HIGH")]
    assert _canon(ls) == {"g": "g", "p": "p"}
    # an unscoped package made only of server words is not vacuously the repo's
    repo = "https://github.com/acme/widget"
    ls = [L("g", "github", "acme/widget", repo, tier="LOW"),
          L("p", "pypi", "mcp-server", meta={"name": "mcp-server", "repository": repo})]
    assert _canon(ls) == {"g": "g", "p": "p"}


def test_v26_ingestion_holes_closed():
    # packageless mirror never joins the original repo
    repo = "https://github.com/acme/widget-mcp"
    ls = [L("g", "github", "acme/widget-mcp", repo, tier="LOW"),
          L("m", "glama", "iflow-mcp_acme-widget-mcp", repo)]
    assert _canon(ls) == {"g": "g", "m": "m"}
    assert R.is_mirror("iflow-mcp_acme-widget-mcp")
    # loopback / placeholder endpoints are not identities
    for u in ("http://localhost:3000/mcp", "http://127.0.0.1:8080/sse", "https://example.com/mcp",
              "https://your-server.example/mcp", "http://0.0.0.0:8000/mcp"):
        assert R.norm_endpoint(u) is None, u
    assert R.norm_endpoint("https://mcp.real-vendor.io/sse") is not None
    # short or fork-suffixed scope prefixes do not count as the owner
    assert not R._scope_matches_owner("ab", "abcorp")
    assert not R._scope_matches_owner("acme", "acmefork")
    # near, so worth proving; not the same name, so not a join on its own
    for a, b in (("supabase", "supabasecommunity"), ("railway", "railwayapp")):
        assert R._scope_near_owner(a, b) and not R._scope_matches_owner(a, b)
    # non-ASCII names do not collapse to "" (which matched every root)
    assert R.name_sig("天气助手") and R.name_sig("天气助手") != R.name_sig("翻译助手")
    assert R.RULES_VERSION.startswith("identity-v2.")


def test_v27_owner_named_packages_os_names_and_org_cli():
    for repo, pkg in [("https://github.com/bowmark-ai/mcp", "bowmark-mcp"),
                      ("https://github.com/helius-labs/core-ai", "helius-mcp"),
                      ("https://github.com/krmj22/macos-mcp", "mcp-macos"),
                      ("https://github.com/minhalvp/android-mcp-server", "mcp-server-android")]:
        ls = [L("g", "github", repo.split("github.com/")[1], repo, tier="LOW"),
              L("p", "npm", pkg, meta={"name": pkg, "repository": repo})]
        assert set(_canon(ls).values()) == {"g"}, pkg
    # an org-level CLI does not attach to one specific server repo of that org
    for repo, pkg in [("https://github.com/aws/bedrock-mcp", "aws-cli"),
                      ("https://github.com/stripe/agent-toolkit", "mcp-stripe-cli")]:
        ls = [L("g", "github", repo.split("github.com/")[1], repo, tier="LOW"),
              L("p", "npm", pkg, meta={"name": pkg, "repository": repo})]
        assert _canon(ls) == {"g": "g", "p": "p"}, pkg
    for u in ("http://[::1]:3000/mcp", "http://[::]:8000/mcp", "http://172.20.0.5:8080/sse",
              "http://169.254.1.1/mcp"):
        assert R.norm_endpoint(u) is None, u
    assert R.name_sig("mcp 天气助手") != R.name_sig("mcp 翻译助手")
    assert R.name_sig("Supabase MCP") == "supabase"


def test_counts_subtract_aliases_and_never_block_or_blank():
    import threading
    import time as _t
    from app.bg_value import BackgroundValue
    calls = {"n": 0}
    gate = threading.Event()

    def compute():
        calls["n"] += 1
        if calls["n"] == 1:
            return 42
        gate.wait(5)
        raise RuntimeError("db overloaded")

    bv = BackgroundValue(compute, ttl=0.0, err_ttl=0.0, first_wait=1.0)
    assert bv.get() == 42                      # cold: waits for the first value
    t0 = _t.monotonic()
    assert bv.get() == 42                      # stale: refresh starts, page not held
    assert _t.monotonic() - t0 < 0.5
    gate.set()
    _t.sleep(0.2)
    assert bv.get() == 42                      # refresh failed: last good value kept


def test_landing_and_dashboard_counts_are_per_server(db, monkeypatch):
    import dashboard_summary_api as D
    from app import main as M
    with db() as s:
        out = D.compute_summary(s)
    monkeypatch.setattr("app.db.SessionLocal", db)
    M._SCORED_COUNT.reset()
    assert M._get_scored_server_count() == out["scored"]
    assert out["registry_total"] < out["listings_total"]
