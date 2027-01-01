"""Draft UCP profile method: each check proven on one known-good and one known-bad document, plus the
cut-document rule (a cut document is UNKNOWN, never graded on text it does not show)."""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tools.ucp_profile import checks as C  # noqa: E402

TODAY = dt.date(2027, 1, 1)
ORIGIN = ("shop.example.com", "example.com")


def good():
    return {"ucp": {"version": "2026-04-08",
                    "services": {"dev.ucp.shopping": [{"version": "2026-04-08", "transport": "rest",
                                                       "spec": "https://ucp.dev/2026-04-08/specification/overview/",
                                                       "endpoint": "https://api.example.com/ucp"}]},
                    "capabilities": {}},
            "signing_keys": [{"kty": "EC", "kid": "k1", "crv": "P-256", "x": "a", "y": "b"}]}


def run(doc, origin=ORIGIN):
    return C.check_profile(json.dumps(doc), origin, TODAY)


def status(res, name):
    return res["checks"][name]["status"]


def test_known_good_passes_every_check():
    r = run(good())
    assert [status(r, c) for c in C.CHECKS] == [C.PASS] * 4 and r["verdict"] == C.PASS and not r["cut"]


def test_schema_bad():
    d = good(); del d["ucp"]["services"]
    assert status(run(d), "schema") == C.FAIL
    d = good(); d["ucp"]["services"]["dev.ucp.shopping"][0].pop("transport")
    assert status(run(d), "schema") == C.FAIL
    assert status(run({"protocol_version": "2026-04-08", "services": {}}), "schema") == C.FAIL   # no "ucp" object


def test_version_bad():
    d = good(); d["ucp"]["version"] = "1.0"
    assert status(run(d), "version") == C.FAIL
    d = good(); d["ucp"]["services"]["dev.ucp.shopping"][0]["version"] = "2026-13-40"
    assert status(run(d), "version") == C.FAIL
    d = good(); d["ucp"]["version"] = "2027-06-01"            # after TODAY
    assert status(run(d), "version") == C.FAIL


def test_endpoint_domain_bad():
    d = good(); d["ucp"]["services"]["dev.ucp.shopping"][0]["endpoint"] = "not a url"
    assert status(run(d), "endpoint_domain") == C.FAIL
    d = good(); d["ucp"]["services"]["dev.ucp.shopping"][0]["endpoint"] = "http://api.example.com/ucp"
    assert status(run(d), "endpoint_domain") == C.FAIL
    d = good(); d["ucp"]["services"]["dev.ucp.shopping"][0]["endpoint"] = "https://notexample.com/ucp"
    assert status(run(d), "endpoint_domain") == C.UNKNOWN    # another host is allowed, never a PASS; suffix match must be on a dot boundary
    d = good(); d["ucp"]["services"]["dev.ucp.shopping"][0].pop("endpoint")
    assert status(run(d), "endpoint_domain") == C.UNKNOWN    # nothing stated is not a fail


def test_signing_keys_bad():
    d = good(); d["signing_keys"] = [{"kty": "EC"}]
    assert status(run(d), "signing_keys") == C.FAIL
    d = good(); d["signing_keys"] = [{"kty": "EC", "kid": "k", "d": "secret"}]
    assert status(run(d), "signing_keys") == C.FAIL
    d = good(); d["signing_keys"] = "abc"
    assert status(run(d), "signing_keys") == C.FAIL
    d = good(); d["signing_keys"] = []
    assert status(run(d), "signing_keys") == C.UNKNOWN


def test_cut_document_is_unknown_not_graded():
    text = json.dumps(good(), indent=2)[:400]                 # cut mid-document
    r = C.check_profile(text, ORIGIN, TODAY)
    assert r["cut"] and status(r, "schema") == C.UNKNOWN and status(r, "signing_keys") == C.UNKNOWN
    assert r["verdict"] == C.UNKNOWN


def test_cut_document_still_fails_on_visible_fault():
    d = good(); d["ucp"]["services"]["dev.ucp.shopping"][0]["endpoint"] = "http://api.example.com/ucp"
    text = json.dumps(d)[:-40]                                # cut after the endpoint
    r = C.check_profile(text, ORIGIN, TODAY)
    assert r["cut"] and status(r, "endpoint_domain") == C.FAIL
    bad_ver = json.dumps(dict(good(), ucp=dict(good()["ucp"], version="1.0")))[:-60]
    assert status(C.check_profile(bad_ver, ORIGIN, TODAY), "version") == C.FAIL


def test_run_rows_one_result_per_operator_and_stated_unknown():
    rows = [{"origin": "a.com", "operator": "a.com", "served_text_first_1500_chars": json.dumps(good()).replace("example.com", "a.com")},
            {"origin": "b.com", "operator": "b.com", "served_text_first_1500_chars": '{"ucp": {"ver'},
            {"origin": "b.com", "operator": "b.com", "served_text_first_1500_chars": json.dumps({"x": 1})}]
    res = {r["operator"]: r for r in C.run_rows(rows, TODAY)}
    assert set(res) == {"a.com", "b.com"} and res["a.com"]["verdict"] == C.PASS
    assert res["b.com"]["profiles"] == 2 and res["b.com"]["cut"] == 1 and res["b.com"]["verdict"] == C.FAIL


def test_checks_discriminate_on_published_shapes():
    """The real saved shapes: one-shape 'services' as a dict of transports is not the published list shape."""
    alt = {"protocol_version": "2026-04-08", "services": {"dev.ucp.shopping": {"version": "2026-04-08"}}}
    assert status(run(alt), "schema") == C.FAIL
    assert status(run(good()), "schema") == C.PASS


def test_shapes_the_specification_allows_do_not_fail():
    empty = {"ucp": {"version": "2026-08-25", "services": {}, "payment_handlers": {}}}
    assert status(run(empty), "schema") == C.PASS                # "MUST be present even when empty"
    first = {"ucp": {"version": "2026-01-11", "services": {"dev.ucp.shopping": {
        "version": "2026-01-11", "spec": "https://ucp.dev/2026-01-11/specification/overview",
        "rest": {"schema": "https://ucp.dev/x.json", "endpoint": "https://example.com/ucp/v1"}}}}}
    r = run(first)
    assert status(r, "schema") == status(r, "version") == status(r, "endpoint_domain") == C.PASS
    first["ucp"]["services"]["dev.ucp.shopping"]["rest"]["endpoint"] = "http://example.com/ucp/v1"
    assert status(run(first), "endpoint_domain") == C.FAIL       # the older shape is read, not skipped
    del first["ucp"]["services"]["dev.ucp.shopping"]["rest"]
    assert status(run(first), "schema") == C.FAIL


def test_keys_are_read_from_the_newer_field_too():
    d = good(); d["keys"] = d.pop("signing_keys")
    assert status(run(d), "signing_keys") == C.PASS
    d["keys"][0]["d"] = "secret"
    assert status(run(d), "signing_keys") == C.FAIL


def test_a_document_with_no_ucp_object_fails_once():
    r = run({"x": 1})
    assert [status(r, c) for c in C.CHECKS] == [C.FAIL, C.UNKNOWN, C.UNKNOWN, C.UNKNOWN] and r["verdict"] == C.FAIL
