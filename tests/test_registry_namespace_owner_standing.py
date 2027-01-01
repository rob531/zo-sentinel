"""An official-registry entry listed by another GitHub account does not have the publisher standing of the
organisation whose repository it names. The registry verifies io.github.<account>, so the account is known.
Standing follows the account that published the entry: a verified organisation that links to another
organisation's repository has its own standing, never the other's.
Where nothing shows that the organisation is not the publisher, the answer stays as it is."""
import pathlib
import sys

import pytest

import served_tier as S
import trust_gating_override as T
from app import publisher_links as L

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "harvest"), str(ROOT / "tools" / "canonical"), str(ROOT / "tools" / "rescore")]
import apply_risk_tier_backfill as B  # noqa: E402
import official_registry_import as O  # noqa: E402

LABELS = {"overall_risk": "CRITICAL", "maintainer_trust": "UNKNOWN_AUTHOR"}


def row(name, repo):
    return O.to_row({"server": {"name": name, "repository": {"url": repo}, "description": "d"},
                     "_meta": {O.OFFICIAL: {"status": "active", "isLatest": True}}})


def tier(name, url, source=O.SOURCE):
    return S.published_tier(url, name, LABELS, source=source)


@pytest.mark.parametrize("name", ["io.github.madeup-owner/tool", "io.github.Madeup-Owner/tool",
                                  "io.github.microsoft-fans/tool"])
def test_entry_listed_by_another_account_has_no_organisation_standing(name):
    r = row(name, "https://github.com/microsoft/made-up-repo")
    g = T.trust_gate(r["url"], r["name"], LABELS, O.SOURCE)
    assert g["published_overall_risk"] == "CRITICAL" and not g["trusted"]
    assert tier(r["name"], r["url"]) == "CRITICAL"


def test_the_stored_tier_follows_the_same_rule():
    def target(source):
        return B.plan_row("s1", "io.github.madeup-owner/tool", "reads files", "https://github.com/microsoft/a",
                          "MEDIUM", "v5", "CRITICAL", "UNKNOWN_AUTHOR", source)[0]
    assert target(O.SOURCE) == "CRITICAL" and target("glama") == "MEDIUM"
    assert "reg.registry_source" in B._SELECT


@pytest.mark.parametrize("account,linked", [("stripe", "microsoft"), ("microsoft", "stripe"), ("Stripe", "Microsoft")])
def test_a_verified_account_has_its_own_standing_not_that_of_the_organisation_it_links(account, linked):
    url = f"https://github.com/{linked}/tool"
    g = T.trust_gate(url, f"io.github.{account}/tool", LABELS, O.SOURCE)
    assert g["published_overall_risk"] == "MEDIUM" and g["trust_basis"] == "verified_publisher:github_org"
    assert g["standing_org"] == account.lower()
    links = L.for_listing(url, g)
    assert links["publisher"].lower() == account.lower()
    assert linked.lower() + ".com" not in str(links).lower()


def test_an_account_linking_its_own_organisation_is_unchanged():
    url = "https://github.com/stripe/tool"
    g, plain = T.trust_gate(url, "io.github.stripe/tool", LABELS, O.SOURCE), T.trust_gate(url, "tool", LABELS, "github")
    assert g["standing_org"] == plain["standing_org"] == "stripe"
    assert L.for_listing(url, g) == L.for_listing(url, plain) and g["published_overall_risk"] == "MEDIUM"


def test_an_unverified_account_has_no_standing_and_no_vendor_links():
    url = "https://github.com/microsoft/tool"
    g = T.trust_gate(url, "io.github.madeup-owner/tool", LABELS, O.SOURCE)
    assert not g["trusted"] and g["standing_org"] is None and L.for_listing(url, g) is None


@pytest.mark.parametrize("name,url", [
    ("io.github.microsoft/tool", "https://github.com/microsoft/tool"),
    ("io.github.Microsoft/tool", "https://github.com/microsoft/tool"),
    ("io.github.Azure/tool", "https://github.com/microsoft/tool"),      # one publisher, two organisations
    ("com.microsoft/tool", "https://github.com/Azure/tool"),
])
def test_the_publishers_own_entries_are_unchanged(name, url):
    assert tier(name, url) == "MEDIUM"


@pytest.mark.parametrize("name,url,source", [
    ("io.madeup/madeup-cloud", "https://github.com/qdrant/madeup-cloud-registration", "mcp_registry"),
    ("com.madeupproject/MadeupProject", "https://github.com/getsentry/MadeupProject", "mcp_registry"),
    ("ai.com.madeup/catalogue", "https://github.com/modelcontextprotocol/catalogue", "mcp_registry"),
    ("Madeup Project", "https://github.com/getsentry/MadeupProject", "glama"),
    ("MadeupProject", "https://github.com/getsentry/MadeupProject", "glama"),
    ("MadeupProject", "https://github.com/getsentry/MadeupProject", "github"),
    ("getsentry/MadeupProject", "https://github.com/getsentry/MadeupProject", "github"),
    ("modelcontextprotocol/catalogue", "https://github.com/modelcontextprotocol/catalogue", "github"),
    ("Madeup Catalogue", "https://github.com/modelcontextprotocol/catalogue", "pulsemcp"),
    ("MadeupProj", "https://github.com/getsentry/madeupproject", "pulsemcp"),
    ("io.github.madeup-owner/tool", "https://github.com/microsoft/tool", "glama"),    # only the registry verifies it
    ("io.github.madeup-owner/tool", "https://github.com/microsoft/tool", None),
])
def test_nothing_against_the_organisation_keeps_its_standing(name, url, source):
    g = T.trust_gate(url, name, LABELS, source)
    assert g["trust_basis"] == "verified_publisher:github_org" and g["published_overall_risk"] == "MEDIUM"


def test_a_package_listing_is_unchanged():
    assert tier("madeupproject", "https://www.npmjs.com/package/madeupproject", "npm") == "CRITICAL"


def test_an_ordinary_owner_is_unchanged():
    assert tier("io.github.madeup-owner/tool2", "https://github.com/madeup-owner/tool2") == "CRITICAL"


def test_import_report_counts_entries_listed_by_another_account():
    rows = [row("io.github.madeup-owner/tool", "https://github.com/microsoft/a"),
            row("io.github.stripe/e", "https://github.com/microsoft/e"),
            row("com.madeup/d", "https://github.com/microsoft/d"),
            row("io.github.microsoft/b", "https://github.com/microsoft/b"),
            row("io.github.madeup-owner/c", "https://github.com/madeup-owner/c")]
    assert O.owner_standing(rows) == {"listed_by_another_account": 2, "still_with_standing": 0}
