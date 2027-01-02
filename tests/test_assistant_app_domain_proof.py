"""Domain-proof reader: genuine token, web page answer, catch-all answer (made-up tokens)."""

from services.active.agent_reach_map_api.domain_proof import (
    NOT_PRESENT,
    PROOF_PATH,
    TOKEN_PRESENT,
    read_domain_proof,
)

FAKE = "example-token_0123456789abcdef"
OTHER = "control-token_9876543210fedcba"


def test_genuine_token_is_present_and_not_echoed():
    r = read_domain_proof(200, "text/plain; charset=utf-8", FAKE + "\n", OTHER)
    assert r["verdict"] == TOKEN_PRESENT and r["token_present"] is True
    assert FAKE not in repr(r)


def test_web_page_answer_is_not_a_proof():
    page = "<!DOCTYPE html><html><body>example.com</body></html>"
    r = read_domain_proof(200, "text/html", page, OTHER)
    assert r["verdict"] == NOT_PRESENT and r["reason"] == "not_plain_text"
    # an html body mislabelled as text still fails the single-token rule
    assert read_domain_proof(200, "text/plain", page, OTHER)["reason"] == "not_single_token"


def test_catch_all_answer_is_not_a_proof():
    r = read_domain_proof(200, "text/plain", FAKE, FAKE + "\n")
    assert r["verdict"] == NOT_PRESENT and r["reason"] == "same_as_catch_all"


def test_other_non_proofs():
    assert read_domain_proof(404, "text/plain", FAKE)["reason"] == "status_not_200"
    assert read_domain_proof(200, "application/json", FAKE)["reason"] == "not_plain_text"
    assert read_domain_proof(200, "text/plain", "short")["reason"] == "not_single_token"
    assert read_domain_proof(200, "text/plain", FAKE + " " + OTHER)["reason"] == "not_single_token"
    assert read_domain_proof(200, "text/plain", "")["reason"] == "empty_body"
    assert read_domain_proof(None, None, None)["verdict"] == NOT_PRESENT


def test_no_control_answer_still_reads_a_single_token():
    assert read_domain_proof(200, "text/plain", FAKE)["token_present"] is True


def test_proof_path_is_the_fixed_address():
    assert PROOF_PATH == "/.well-known/openai-apps-challenge"
