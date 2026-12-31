"""A package's repository field is the package's own statement: it joins once the repository's side agrees."""
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools" / "canonical"), str(ROOT / "harvest")]
import identity_links as L  # noqa: E402
import identity_rules as R  # noqa: E402

REPO = "https://github.com/known-org/ledger-mcp"
KEY = "github.com/known-org/ledger-mcp"


def row(sid, source, name, url=REPO, meta=None, tier=None, **kw):
    return R.parse_listing(sid, source, url, name, json.dumps(meta or {}), tier, **kw)


def pkg(source="npm", name="ledger-mcp", **kw):
    return row("pkg", source, name, "https://x.invalid/" + name, {"repository": REPO}, "CRITICAL", **kw)


def answered_by(*listings):
    main = row("repo", "github", "known-org/ledger-mcp", tier="LOW")
    return {a.server_id: a.canonical_server_id for a in R.assign([main, *listings])}


@pytest.mark.parametrize("source", ["pypi", "npm", "npm_official"])
def test_a_package_that_only_names_the_repository_keeps_its_own_answer(source):
    assert answered_by(pkg(source)) == {"repo": "repo", "pkg": "pkg"}
    # a directory's display name for the repository is not a statement about a package
    assert answered_by(pkg(source), row("dir", "glama", "ledger-mcp"))["pkg"] == "pkg"


def test_the_owners_scope_joins_and_another_scope_does_not():
    assert answered_by(pkg(name="@known-org/ledger-mcp"))["pkg"] == "repo"
    assert answered_by(pkg(name="@someone/ledger-mcp"))["pkg"] == "pkg"


def test_a_proven_link_joins_only_the_repository_the_package_names():
    assert answered_by(L.apply(pkg(), {"pkg": KEY}))["pkg"] == "repo"
    assert answered_by(L.apply(pkg(), {"pkg": "github.com/known-org/other"}))["pkg"] == "pkg"
    assert answered_by(L.apply(pkg(), {"pkg": None}))["pkg"] == "pkg"


def test_a_registry_entry_names_the_package_only_from_the_owners_namespace():
    def entry(name, eco="npm"):
        return row("reg", "mcp_registry", name, meta={
            "repository": {"url": REPO}, "packages": [{"registry_type": eco, "identifier": "ledger-mcp"}]})
    assert answered_by(pkg(), entry("io.github.known-org/ledger"))["pkg"] == "repo"
    assert answered_by(pkg(), entry("io.github.Known-Org/ledger"))["pkg"] == "repo"
    assert answered_by(pkg(), entry("io.github.someone/ledger"))["pkg"] == "pkg"
    assert answered_by(pkg(), entry("io.github.known-org-x/ledger"))["pkg"] == "pkg"
    assert answered_by(pkg(), entry("com.known-org/ledger"))["pkg"] == "pkg"
    assert answered_by(pkg("pypi"), entry("io.github.known-org/ledger"))["pkg"] == "pkg"      # the npm one was named


def test_a_directory_page_of_the_repository_that_names_the_package_joins_it():
    assert answered_by(pkg(), row("dir", "glama", "Ledger", meta={"npm_package": "ledger-mcp"}))["pkg"] == "repo"


def test_each_rule_can_be_left_out_for_a_comparison():
    assert pkg(owner_rules=frozenset({"scope_equal"})).repo == KEY
    assert pkg(owner_rules=frozenset({"package_proof"})).claimed_repo == KEY
    assert R.OWNER_RULES == {"scope_equal", "package_proof"}
