"""An official-registry entry has its repository owner's publisher standing only when the entry's own
namespace, which the registry verifies, belongs to that owner."""
import pathlib
import sys

import pytest

import served_tier as S
import trust_gating_override as T

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "harvest"), str(ROOT / "tools" / "canonical")]
import official_registry_import as O  # noqa: E402

LABELS = {"overall_risk": "CRITICAL", "maintainer_trust": "UNKNOWN_AUTHOR"}


def row(name, repo):
    return O.to_row({"server": {"name": name, "repository": {"url": repo}, "description": "d"},
                     "_meta": {O.OFFICIAL: {"status": "active", "isLatest": True}}})


def tier(name, repo):
    r = row(name, repo)
    return S.published_tier(r["url"], r["name"], LABELS)


@pytest.mark.parametrize("name", ["io.github.madeup-owner/tool", "com.madeup/tool", "xyz.microsoft/tool",
                                  "com.stripe/tool", "io.github.microsoft-fans/tool", "com.notmicrosoft/tool"])
def test_a_namespace_of_someone_else_has_no_organisation_standing(name):
    r = row(name, "https://github.com/microsoft/made-up-repo")
    g = T.trust_gate(r["url"], r["name"], LABELS)
    assert g["published_overall_risk"] == "CRITICAL" and not g["trusted"]
    assert not T.trust_gate(r["url"], r["name"], {})["trusted"]


@pytest.mark.parametrize("name,repo", [
    ("io.github.microsoft/tool", "https://github.com/microsoft/tool"),
    ("io.github.Microsoft/tool", "https://github.com/microsoft/tool"),
    ("com.microsoft/tool", "https://github.com/Azure/tool"),
    ("io.github.Azure/tool", "https://github.com/microsoft/tool"),      # one publisher, two organisations
    ("com.microsoft.learn/tool", "https://github.com/microsoft/tool"),
    ("com.mongodb/tool", "https://github.com/mongodb/tool"),
    ("io.modelcontextprotocol/everything", "https://github.com/modelcontextprotocol/servers"),
])
def test_the_owners_own_namespace_keeps_standing(name, repo):
    assert tier(name, repo) == "MEDIUM"


@pytest.mark.parametrize("name", ["tool", "microsoft/tool", "Microsoft Learn MCP", "@azure/mcp", None])
def test_names_that_are_not_registry_namespaces_are_unchanged(name):
    assert S.published_tier("https://github.com/microsoft/tool", name, LABELS) == "MEDIUM"


def test_an_ordinary_owner_is_unchanged():
    assert tier("io.github.madeup-owner/tool2", "https://github.com/madeup-owner/tool2") == "CRITICAL"


def test_every_verified_organisation_has_its_publishers_namespaces():
    listed = [org for orgs, _ in T.PUBLISHER_DOMAINS for org in orgs]
    assert sorted(listed) == sorted(T.VERIFIED_GITHUB_ORGS)


def test_import_report_counts_entries_whose_namespace_differs(monkeypatch):
    rows = [row("io.github.madeup-owner/tool", "https://github.com/microsoft/a"),
            row("io.github.microsoft/b", "https://github.com/microsoft/b"),
            row("io.github.madeup-owner/c", "https://github.com/madeup-owner/c")]
    assert O.owner_standing(rows) == {"namespace_differs": 1, "still_with_standing": 0}
