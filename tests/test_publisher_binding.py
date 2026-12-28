"""The note that says why a vendor-hosted listing's publisher is treated as verified."""
import json

import pytest

from app import mcp_endpoint as M
from app import public_pages as P
from app import publisher_binding as B
from tests.test_public_pages import _view

URL = "https://mcp.example.law/anthropic"


def _meta(**kw):
    b = {"checked_at": "2026-12-28T22:23:06+00:00", "host": "mcp.example.law",
         "publisher_site": "https://www.example.law/", "publisher_domain": "example.law",
         "on_publisher_domain": True, "domain_source": "Claude's connector directory",
         "certificate": {"names": ["example.law", "*.example.law"], "names_total": 2, "issuer": "A CA",
                         "valid_until": "2027-02-08"},
         "certificate_covers_publisher": True, "oauth": {}, "oauth_on_same_host": True}
    b.update(kw)
    return json.dumps({"publisher_binding": b})


def _get(meta, source="curated_hosted", url=URL):
    return B.for_listing(source, url, meta)


def test_sentence_says_what_was_checked_and_when():
    e = _get(_meta())
    assert e["basis"] == "on_publisher_domain"
    assert e["summary"] == ("mcp.example.law is on example.law, the publisher's site in Claude's connector directory, "
                            "and had a valid certificate when checked on 28 December 2026. "
                            "Its sign-in details name the same address.")
    assert "sign-in" not in _get(_meta(oauth_on_same_host=False))["summary"]


def test_one_certificate_for_both_domains():
    e = _get(_meta(on_publisher_domain=False, publisher_domain="", publisher_site="https://example.com"))
    assert e["basis"] == "certificate_covers_both" and "both mcp.example.law and example.com" in e["summary"]


@pytest.mark.parametrize("meta,source,url", [
    (_meta(certificate_covers_publisher=False, on_publisher_domain=False), "curated_hosted", URL),
    (_meta(), "mcp_registry", URL), (_meta(), "curated_hosted", "https://moved.example.com/x"),
    (None, "curated_hosted", URL), ("not json", "curated_hosted", URL), ("[1]", "curated_hosted", URL),
    ('{"publisher_binding": null}', "curated_hosted", URL), (_meta(certificate=None), "curated_hosted", URL)])
def test_nothing_is_shown_without_evidence_for_this_address(meta, source, url):
    assert _get(meta, source, url) is None


def test_page_and_tool_answer_carry_it_and_nothing_else_changes():
    e = _get(_meta(host="mcp.example.law", publisher_domain="<b>example.law"))
    plain, shown = P.render_page(_view()), P.render_page(_view(publisher_binding=e))
    assert "<b>example.law" not in shown and "&lt;b&gt;example.law" in shown
    assert shown.replace(P._ownership_html({"publisher_binding": e}), "") == plain
    p = M.assessment_payload(_view(publisher_binding=e))
    assert p["publisher_binding"]["note"] == B.NOTE and "Address checked: " in M._assessment_text(p)


def test_a_reported_listing_gets_none():
    v = {"publisher_binding": _get(_meta()), "report": {"kind": "x"}}
    assert P._ownership_html(v) == ""
