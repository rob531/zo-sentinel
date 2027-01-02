"""Browserless sign-in reader: made-up documents only (example.com), no network."""
from services.active.agent_reach_map_api.browserless_signin import (
    CIBA_GRANT, DEVICE_GRANT, operator_of, read_browserless_signin, total_browserless_signin,
)

WITH_DEVICE = {
    "issuer": "https://auth.example.com/",
    "token_endpoint": "https://auth.example.com/token",
    "device_authorization_endpoint": "https://auth.example.com/device/code",
    "grant_types_supported": ["authorization_code", DEVICE_GRANT],
}
WITHOUT = {
    "issuer": "https://login.example.org/",
    "token_endpoint": "https://login.example.org/token",
    "grant_types_supported": ["authorization_code", "refresh_token"],
}


def test_document_with_the_fields_is_yes():
    r = read_browserless_signin(WITH_DEVICE)
    assert r == {"answer": "yes", "device_grant": True, "backchannel": False, "operator": "example.com"}


def test_document_without_the_fields_is_no():
    r = read_browserless_signin(WITHOUT)
    assert r["answer"] == "no" and r["device_grant"] is False and r["backchannel"] is False
    assert r["operator"] == "example.org"


def test_missing_or_broken_document_is_unknown_not_no():
    for bad in (None, "", "{not json", b"\xff\xfe", [], "[1]", 7, {}, {"grant_types_supported": [DEVICE_GRANT]}):
        r = read_browserless_signin(bad)
        assert r["answer"] == "unknown" and r["device_grant"] is None and r["operator"] == ""


def test_grant_name_alone_or_backchannel_endpoint_counts_and_bytes_and_text_parse():
    grant_only = {"issuer": "https://a.example.com", "grant_types_supported": [CIBA_GRANT]}
    assert read_browserless_signin(grant_only)["backchannel"] is True
    ep_only = {"issuer": "https://a.example.com", "backchannel_authentication_endpoint": "https://a.example.com/bc"}
    assert read_browserless_signin(ep_only)["answer"] == "yes"
    import json
    assert read_browserless_signin(json.dumps(WITH_DEVICE))["answer"] == "yes"
    assert read_browserless_signin(("\ufeff" + json.dumps(WITH_DEVICE)).encode("utf-8"))["answer"] == "yes"


def test_empty_endpoint_and_malformed_grants_are_not_yes():
    doc = {"issuer": "https://a.example.com", "device_authorization_endpoint": "  ", "grant_types_supported": "device_code"}
    assert read_browserless_signin(doc)["answer"] == "no"


def test_operator_of_handles_shared_hosting_and_empty():
    assert operator_of("Auth.Example.COM.") == "example.com"
    assert operator_of("tenant-a.workers.dev") == "tenant-a.workers.dev"
    assert operator_of("") == "" and operator_of(None) == ""


def test_totals_count_operators_beside_hosts():
    docs = [WITH_DEVICE, dict(WITH_DEVICE, issuer="https://other.example.com/"), WITHOUT, "{broken"]
    t = total_browserless_signin(docs)
    assert t["documents"] == 4 and t["yes"] == 2 and t["no"] == 1 and t["unknown"] == 1
    assert t["device_grant"] == 2 and t["backchannel"] == 0
    assert t["operators"] == 2 and t["operators_yes"] == 1  # two yes documents, one operator
