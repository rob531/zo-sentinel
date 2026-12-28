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


def _cap_view(gate, **kw):
    v = {"cap_basis": P.cap_basis(gate), "cap_lowered": bool(gate["capped"]),
         "cap_raw_tier": gate["original_overall_risk"], "cap_maintainer": P.cap_maintainer(gate),
         "tier": gate["published_overall_risk"], "report": gate.get("report")}
    v.update(kw)
    return v


def test_cap_wording_says_what_the_evidence_is():
    """Only an exact organisation or own-host match is called a recognised publisher (CAP-VS-CODE-20261228)."""
    exact = G.trust_gate("https://github.com/stripe/agent-toolkit", "x", LABELS)
    model = G.trust_gate("https://github.com/pnp/cli-microsoft365-mcp-server", "x",
                         {"overall_risk": "CRITICAL", "maintainer_trust": "ESTABLISHED"})
    assert exact["capped"] and model["capped"]
    assert P.cap_basis(exact) == "publisher" and P.cap_basis(model) == "model_estimate"
    assert P.cap_basis(G.trust_gate("https://github.com/someone/x", "x", LABELS)) is None
    assert P.cap_note(_cap_view(exact)) == ("Published by a recognised official publisher, so the label is "
                                            "shown no higher than Medium instead of High.")
    assert P.cap_note(_cap_view(model)) == (
        "From the listing text, our model read this maintainer as established, so the label is shown no higher "
        "than Medium instead of Critical. We have not confirmed who publishes it.")
    verified = G.trust_gate("https://github.com/someone/y", "y", {"overall_risk": "HIGH", "maintainer_trust": "VERIFIED"})
    assert "read this maintainer as verified" in P.cap_note(_cap_view(verified))


def test_no_cap_sentence_when_nothing_was_lowered():
    for url, labels in (("https://github.com/stripe/agent-toolkit", {"overall_risk": "MEDIUM"}),
                        ("https://github.com/someone/x", {"overall_risk": "LOW", "maintainer_trust": "ESTABLISHED"}),
                        ("https://github.com/someone/x", {"overall_risk": "HIGH"})):
        gate = G.trust_gate(url, "x", labels)
        assert not gate["capped"] and P.cap_note(_cap_view(gate)) == ""


def test_judge_decision_above_a_model_estimate_says_so():
    view = {"cap_basis": "model_estimate", "cap_lowered": False, "cap_raw_tier": "HIGH",
            "cap_maintainer": "established", "tier": "HIGH", "report": {"kind": "decided_tier"}}
    assert P.cap_note(view) == ("From the listing text, our model read this maintainer as established; that "
                                "unconfirmed estimate does not lower a rating from an AI check of the code.")
    assert P.cap_note(dict(view, tier="MEDIUM")) == ""
    assert P.cap_note(dict(view, cap_basis="publisher")) == ""
    assert P.cap_note(dict(view, report={"kind": "own_review"})) == ""


def test_tool_answer_carries_the_basis():
    from datetime import datetime, timezone
    view = {"server_id": "abc", "name": "demo", "url": None, "source": "github", "description": "",
            "status": "scored", "tier": "MEDIUM", "evidence": 0.6, "axes": {"overall_risk": "HIGH"},
            "scored_at": datetime.now(timezone.utc), "model_version": "v5", "trusted_cap": True,
            "held_back": False, "cap_lowered": True, "cap_raw_tier": "HIGH", "cap_maintainer": "established"}
    p = M.assessment_payload(dict(view, cap_basis="model_estimate"))
    assert p["official_publisher_cap"] is False and p["label_capped"] and p["cap_basis"] == "model_estimate"
    assert "not confirmed who publishes it" in p["cap_note"]
    p = M.assessment_payload(dict(view, cap_basis="publisher", cap_maintainer=None))
    assert p["official_publisher_cap"] is True and p["cap_basis"] == "publisher"
    p = M.assessment_payload(dict(view, cap_basis="publisher", cap_lowered=False))
    assert p["official_publisher_cap"] is True and not p["label_capped"] and p["cap_note"] is None


def test_dead_link_check_sorts_answers():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "publisher_links_check", Path(__file__).resolve().parent.parent / "tools" / "publisher_links_check.py")
    C = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(C)
    assert C.classify(200, "") == "ok"
    assert C.classify(404, "") == "dead" and C.classify(410, "") == "dead"
    assert C.classify(None, "no_such_host") == "dead"
    for status, detail in ((403, ""), (401, ""), (429, ""), (503, ""), (None, "TimeoutError")):
        assert C.classify(status, detail) == "unknown"
    data = {"publishers": {"a": {"links": [{"kind": "security", "url": "https://a.example/ok"},
                                           {"kind": "report", "url": "https://a.example/gone"},
                                           {"kind": "trust_center", "url": "http://a.example/plain"}]},
                           "b": {"links": [{"kind": "trust_center", "url": "https://b.example/wall"}]}}}
    calls = []

    def fake(url):
        calls.append(url)
        return {"https://a.example/ok": (200, ""), "https://a.example/gone": (404, "Not Found")}.get(url, (403, ""))

    rows = C.check(data, fetcher=fake, pause=0, workers=1)
    assert [r["result"] for r in rows] == ["ok", "dead", "unknown"]       # the http link is never read
    assert calls.count("https://a.example/ok") == 1 and calls.count("https://a.example/gone") == 2
    text = C.summary(rows)
    assert "Loaded 1, gone 1, could not be read 1" in text and "https://a.example/gone (404)" in text
    # every link in the real file is one the check will read
    real = json.loads(L.DATA.read_text(encoding="utf-8"))
    assert len(C.links(real)) == sum(len(p["links"]) for p in real["publishers"].values())


def test_every_recognised_publisher_but_the_protocol_org_has_a_record():
    pubs = json.loads(L.DATA.read_text(encoding="utf-8"))["publishers"]
    orgs = {o for p in pubs.values() for o in p["github_orgs"]}
    hosts = {h for p in pubs.values() for h in p["host_suffixes"]}
    # modelcontextprotocol is a standards organisation with no trust center of its own
    assert G.VERIFIED_GITHUB_ORGS - orgs == {"modelcontextprotocol"}
    assert set(G.VERIFIED_HOST_SUFFIXES) == hosts
