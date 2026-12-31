"""An npm scope is the repository owner's only when the two names are equal, or the owner's side says so."""
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools" / "canonical"), str(ROOT / "harvest")]
import identity_judge as J  # noqa: E402
import identity_links as L  # noqa: E402
import identity_rules as R  # noqa: E402

REPO = "https://github.com/knownorg/ledger-mcp"
KEY = "github.com/knownorg/ledger-mcp"


def repo_row():
    return R.parse_listing("repo", "github", REPO, "knownorg/ledger-mcp", {}, "LOW")


def pkg_row(scope):
    return R.parse_listing("pkg", "npm", "https://www.npmjs.com/package/x", f"@{scope}/ledger-mcp",
                           json.dumps({"repository": REPO}), "CRITICAL")


def answered_by(*listings):
    return {a.server_id: a.canonical_server_id for a in R.assign(listings)}


@pytest.mark.parametrize("scope", ["kno", "knownorg-tools"])
def test_a_scope_that_only_starts_like_the_owner_keeps_its_own_answer(scope):
    assert answered_by(repo_row(), pkg_row(scope)) == {"repo": "repo", "pkg": "pkg"}


def test_equal_scope_joins_and_another_scope_does_not():
    assert answered_by(repo_row(), pkg_row("knownorg"))["pkg"] == "repo"
    assert answered_by(repo_row(), pkg_row("someone"))["pkg"] == "pkg"


def test_a_near_scope_joins_once_the_repository_is_proven():
    row = pkg_row("knownorg-tools")
    assert answered_by(repo_row(), L.apply(row, {"pkg": KEY}))["pkg"] == "repo"
    assert L.apply(row, {"pkg": "github.com/knownorg/other"}) == row        # it names another repository
    other = pkg_row("someone")
    assert L.apply(other, {"pkg": KEY}) == other
    assert J.scope_ok(J.as_row("pkg", "npm", "", "@knownorg-tools/ledger-mcp", {}), KEY)
    assert not J.scope_ok(J.as_row("pkg", "npm", "", "@someone/ledger-mcp", {}), KEY)


def test_a_near_scope_joins_when_the_owners_registry_entry_names_the_package():
    def entry(namespace):
        return R.parse_listing("reg", "mcp_registry", REPO, f"io.github.{namespace}/ledger", {
            "repository": {"url": REPO}, "packages": [{"registry_type": "npm", "identifier": "@knownorg-tools/ledger-mcp"}]})
    assert set(answered_by(repo_row(), pkg_row("knownorg-tools"), entry("knownorg")).values()) == {"repo"}
    assert answered_by(repo_row(), pkg_row("knownorg-tools"), entry("someone"))["repo"] == "repo"
    assert answered_by(repo_row(), pkg_row("knownorg-tools"), entry("someone"))["pkg"] != "repo"


def test_setting_packages_apart_does_not_pull_other_rows_together():
    def row(i, name):
        return R.parse_listing(i, "npm", None, f"@knownorg-tools/{name}", {"repository": REPO}, "HIGH")
    rows = [repo_row(), row("a", "billing"), row("b", "invoices"),
            R.parse_listing("dir", "glama", REPO, "Billing MCP", {})]
    assert answered_by(*rows) == {"repo": "repo", "a": "a", "b": "b", "dir": "dir"}
    keys = {a.server_id: (a.base_key, a.identity_key) for a in R.assign(rows)}
    assert keys["a"] == (KEY, KEY + "#claim:npm/@knownorg-tools/billing")


def test_two_rows_of_one_unproven_package_are_one_server():
    twin = R.parse_listing("twin", "npm_official", None, "@kno/ledger-mcp", {"repository": REPO})
    assert answered_by(repo_row(), pkg_row("kno"), twin) == {"repo": "repo", "pkg": "pkg", "twin": "pkg"}


def test_the_sync_looks_again_at_a_package_once_its_link_changes(monkeypatch):
    import identity_sync as S
    row = pkg_row("knownorg-tools")
    stored = ("pkg", "npm", None, "@knownorg-tools/ledger-mcp", json.dumps({"repository": REPO}), "CRITICAL", KEY)

    class Cur:
        def __init__(self, ikey): self.ikey, self.rows = ikey, []
        def execute(self, sql, params=None): self.rows = [(*stored, self.ikey)] if "si.identity_key" in sql and "ANY" in sql and "si.base_key, " in sql else []
        def fetchmany(self, n): return []
        def fetchall(self): return self.rows
        def close(self): pass

    def considered(ikey, links):
        monkeypatch.setattr(S.identity_links, "load", lambda: links)
        con = type("Con", (), {"cursor": lambda self, name=None: Cur(ikey)})()
        return [x.server_id for x in S.load_incremental(con)[0]]
    claim = KEY + R.CLAIM + row.package
    assert considered(claim, {"pkg": KEY}) == ["pkg"]        # proven: leaves its own identity
    assert considered(KEY, {"pkg": KEY}) == []               # already joined
    assert considered(KEY, {"pkg": None}) == ["pkg"]         # withdrawn: set apart again
    assert considered(claim, {"pkg": None}) == []


def test_the_rule_can_be_left_out_for_a_comparison():
    row = R.parse_listing("pkg", "npm", "", "@knownorg-tools/ledger-mcp", {"repository": REPO}, owner_rules=frozenset())
    assert row.repo == KEY and row.claimed_repo is None
