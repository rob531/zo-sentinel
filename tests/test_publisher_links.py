"""Publisher trust and security links: shown only for a publisher the trust gate recognised."""
import json

import trust_gating_override as G
from app import mcp_endpoint as M
from app import public_pages as P
from app import publisher_links as L

LABELS = {"overall_risk": "HIGH", "maintainer_trust": "UNKNOWN_AUTHOR"}


def _links(url, name="server"):
    return L.for_listing(url, G.trust_gate(url, name, LABELS))


def test_file_stays_inside_the_gate_lists():
    pubs = json.loads(L.DATA.read_text(encoding="utf-8"))["publishers"]
    assert pubs
    seen_orgs, seen_hosts = set(), set()
    for key, pub in pubs.items():
        assert pub["name"] and pub["links"], key
        for org in pub["github_orgs"]:
            assert org in G.VERIFIED_GITHUB_ORGS and org not in seen_orgs, org
            seen_orgs.add(org)
        for host in pub["host_suffixes"]:
            assert host in G.VERIFIED_HOST_SUFFIXES and host not in seen_hosts, host
            seen_hosts.add(host)
        for link in pub["links"]:
            assert link["kind"] in L.KINDS and link["url"].startswith("https://"), link


def test_recognised_publisher_by_org_and_by_host():
    a = _links("https://github.com/Stripe/agent-toolkit")
    assert a["publisher"] == "Stripe" and a["links"][0]["url"] == "https://docs.stripe.com/security"
    assert a["note"] == L.NOTE
    b = _links("https://mcp.stripe.com/")
    assert b["publisher"] == "Stripe"
    assert _links("https://github.com/awslabs/mcp")["publisher"] == "Amazon Web Services"


def test_no_links_for_anyone_else():
    assert _links("https://github.com/stripe-community/mcp") is None          # not the organisation
    assert _links("https://github.com/someone/stripe") is None               # repository name only
    assert _links("https://stripe.com.evil.example/mcp") is None             # look-alike host
    assert _links("https://stripe.workers.dev/mcp") is None                  # shared host
    assert _links("https://github.com/str1pe/mcp", name="str1pe") is None    # digit swap
    assert _links(None) is None
    # recognised by the model's maintainer label only: not proof of who publishes it
    gate = G.trust_gate("https://github.com/someone/x", "x", {"overall_risk": "HIGH", "maintainer_trust": "VERIFIED"})
    assert gate["trusted"] and L.for_listing("https://github.com/someone/x", gate) is None
    # a listing a report names never gets the vendor's links
    gate = dict(G.trust_gate("https://github.com/stripe/x", "x", LABELS), report={"source": "x"})
    assert L.for_listing("https://github.com/stripe/x", gate) is None


def test_off_switch(monkeypatch):
    monkeypatch.setenv("PUBLISHER_LINKS", "0")
    assert _links("https://github.com/stripe/agent-toolkit") is None


def test_page_line_and_tool_field():
    pl = _links("https://github.com/stripe/agent-toolkit")
    html = P._publisher_links_html({"publisher_links": pl})
    assert 'href="https://docs.stripe.com/security" rel="nofollow noopener"' in html
    assert "From the publisher (Stripe)" in html and "do not change the rating" in html
    assert P._publisher_links_html({}) == ""
    from datetime import datetime, timezone
    view = {"server_id": "abc", "name": "demo", "url": "https://github.com/stripe/agent-toolkit", "source": "github",
            "description": "", "status": "scored", "tier": "MEDIUM", "evidence": 0.6,
            "axes": {"overall_risk": "HIGH"}, "scored_at": datetime.now(timezone.utc), "model_version": "v5",
            "trusted_cap": True, "held_back": False, "publisher_links": pl}
    assert M.assessment_payload(view)["publisher_links"]["publisher"] == "Stripe"
    assert "publisher_links" not in M.assessment_payload(dict(view, publisher_links=None))
