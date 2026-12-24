"""Tests for app/evidence_basis.py: basis per axis label and the four kinds of unknown.

Offline and deterministic: no clock, no network, no database. Fixtures are inline.
Undo: delete this file and app/evidence_basis.py."""
import ast
import pathlib
from datetime import date, datetime

import pytest

from app import evidence_basis as B

AS_OF = date(2026, 12, 23)
OBS_TEXT = "Observed on 2026-12-20: the endpoint required OAuth sign-in with PKCE (passive check, no login attempted)"
REG_TEXT = "Publisher proved control of opencaselaw.ch to list in the official MCP Registry"
FIELD_TEXT = "From the listing's stated sign-in method: api_key"


# ------------------------------------------------------------------ basis of an answered label
@pytest.mark.parametrize("source,basis", [
    (None, B.LISTING),
    (B.SRC_LISTING_TEXT, B.LISTING),
    (B.SRC_LISTING_FIELD, B.DECLARED),
    (B.SRC_OWN_CHECK, B.OBSERVED),
    (B.SRC_THIRD_PARTY, B.VERIFIED),
])
def test_basis_by_source(source, basis):
    r = B.axis_record("auth_strength", "WEAK", as_of=AS_OF, source=source)
    assert (r["state"], r["basis"], r["unknown_reason"]) == (B.ANSWERED, basis, None)
    assert r["label"] == "WEAK" and "2026-12-23" in r["wording"]


@pytest.mark.parametrize("text,source", [
    (OBS_TEXT, B.SRC_OWN_CHECK), (REG_TEXT, B.SRC_THIRD_PARTY), (FIELD_TEXT, B.SRC_LISTING_FIELD)])
def test_source_from_overlay_evidence_strings(text, source):
    assert B.source_from_evidence(text) == source


def test_declared_weakness_is_an_answer_not_an_unknown():
    """A listing that admits a weak sign-in is ANSWERED; it must not read like silence."""
    r = B.axis_record("auth_strength", "WEAK", as_of=AS_OF, source=B.SRC_LISTING_FIELD)
    assert r["state"] == B.ANSWERED and r["basis"] == B.DECLARED


def test_suspicious_label_is_an_answer_from_the_listing():
    r = B.axis_record("maintainer_trust", "SUSPICIOUS", as_of=AS_OF)
    assert (r["state"], r["basis"]) == (B.ANSWERED, B.LISTING)


# ------------------------------------------------------------------ the four kinds of unknown
def test_not_applicable():
    r = B.axis_record("auth_strength", "UNKNOWN", as_of=AS_OF, applies=False)
    assert (r["basis"], r["unknown_reason"]) == (B.NOT_SEEN, B.NOT_APPLICABLE)


def test_not_yet_expected_before_the_date_only():
    before = B.axis_record("auth_strength", None, as_of=AS_OF, expected_from="2027-03-01",
                           missing_reason="not_stated")
    after = B.axis_record("auth_strength", None, as_of=date(2027, 3, 1), expected_from="2027-03-01",
                          missing_reason="not_stated")
    assert before["unknown_reason"] == B.NOT_YET_EXPECTED
    assert after["unknown_reason"] == B.LOOKED_AND_ABSENT


@pytest.mark.parametrize("reason,kind", [
    ("not_stated", B.LOOKED_AND_ABSENT),
    ("no_description", B.COULD_NOT_SEE),
    ("no_reply", B.COULD_NOT_SEE),
])
def test_missing_reason_mapping(reason, kind):
    r = B.axis_record("data_sensitivity", "UNKNOWN", as_of=AS_OF, missing_reason=reason)
    assert (r["state"], r["unknown_reason"]) == (B.UNKNOWN, kind)


def test_no_channel_reads_could_not_see_not_absent():
    r = B.axis_record("data_sensitivity", "UNKNOWN", as_of=AS_OF, missing_reason="not_stated",
                      channel_exists=False)
    assert r["unknown_reason"] == B.COULD_NOT_SEE and "no standard public place" in r["wording"]


def test_unknown_author_is_the_no_answer_mark_for_maintainer():
    r = B.axis_record("maintainer_trust", "unknown_author", as_of=AS_OF, missing_reason="not_stated")
    assert r["state"] == B.UNKNOWN


# ------------------------------------------------------------------ negative controls
def test_negative_unknown_without_a_reason_is_never_looked_and_absent():
    """No record of what was read must NOT be reported as 'we looked and it was missing'."""
    r = B.axis_record("network_egress", "UNKNOWN", as_of=AS_OF)
    assert r["unknown_reason"] == B.COULD_NOT_SEE


def test_negative_listing_text_never_reads_as_observed_or_verified():
    r = B.axis_record("auth_strength", "STRONG", as_of=AS_OF)
    assert r["basis"] == B.LISTING and r["basis"] not in (B.OBSERVED, B.VERIFIED)


def test_negative_unrecognised_source_gets_weakest_basis_not_strongest():
    r = B.axis_record("maintainer_trust", "VERIFIED", as_of=AS_OF, source="signed by the vendor, honest")
    assert r["basis"] == B.LISTING and "not recognised" in r["note"]


def test_negative_reworded_overlay_text_does_not_claim_observation():
    rec = B.page_record({"auth_strength": "STRONG"}, as_of=AS_OF,
                        overlay_evidence={"auth_strength": "We observed something, probably"})
    assert rec["axes"]["auth_strength"]["basis"] == B.LISTING


def test_negative_expected_date_does_not_hide_an_answer():
    """A future expected-from date must not turn a held answer into 'not yet expected'."""
    r = B.axis_record("auth_strength", "WEAK", as_of=AS_OF, source=B.SRC_OWN_CHECK,
                      expected_from="2030-01-01")
    assert r["state"] == B.ANSWERED and r["label"] == "WEAK"


def test_negative_label_with_missing_reason_is_not_answered():
    """rating_evidence counts an answered label with no readable description as unchecked."""
    r = B.axis_record("capability_breadth", "BROAD", as_of=AS_OF, missing_reason="no_description")
    assert (r["state"], r["label"], r["unknown_reason"]) == (B.UNKNOWN, None, B.COULD_NOT_SEE)


def test_negative_stale_or_undated_observation_is_not_observed():
    kw = dict(as_of=AS_OF, source=B.SRC_OWN_CHECK, max_age_days=60)
    fresh = B.axis_record("auth_strength", "WEAK", source_date=datetime(2026, 12, 1, 8, 0), **kw)
    stale = B.axis_record("auth_strength", "WEAK", source_date="2026-09-01", **kw)
    undated = B.axis_record("auth_strength", "WEAK", **kw)
    future = B.axis_record("auth_strength", "WEAK", source_date="2027-01-05", **kw)
    assert fresh["basis"] == B.OBSERVED and fresh["source_date"] == "2026-12-01"
    for r in (stale, undated, future):
        assert (r["state"], r["unknown_reason"]) == (B.UNKNOWN, B.COULD_NOT_SEE)


# ------------------------------------------------------------------ broken input
@pytest.mark.parametrize("axis,label", [
    ("auth_strength", None), ("auth_strength", ""), ("auth_strength", 7), ("auth_strength", ["WEAK"]),
    ("auth_strength", {"x": 1}), ("no_such_axis", "STRONG"), (None, "STRONG"), (42, "STRONG"),
])
def test_broken_input_lands_on_unknown_could_not_see(axis, label):
    r = B.axis_record(axis, label, as_of="not a date")
    assert (r["state"], r["basis"], r["unknown_reason"]) == (B.UNKNOWN, B.NOT_SEEN, B.COULD_NOT_SEE)
    assert "date of reading not given" in r["wording"]


def test_broken_expected_date_is_could_not_see_never_absent():
    r = B.axis_record("auth_strength", None, as_of=AS_OF, expected_from="soon",
                      missing_reason="not_stated")
    assert r["unknown_reason"] == B.COULD_NOT_SEE


@pytest.mark.parametrize("labels", [None, "garbage", 3, [], {"auth_strength": object()}])
def test_broken_page_input_gives_six_unknowns_and_no_all_clear(labels):
    rec = B.page_record(labels, as_of=AS_OF, evidence="nope", overlay_evidence=5)
    assert set(rec["axes"]) == set(B.AXES)
    assert all(r["unknown_reason"] == B.COULD_NOT_SEE for r in rec["axes"].values())
    s = rec["summary"]
    assert s["answered"] == 0 and s["weakest_basis"] == B.NOT_SEEN
    assert "not a finding about the server" in s["line"] and "not an all-clear" in rec["not_read"]


# ------------------------------------------------------------------ whole page
def _page():
    labels = {"auth_strength": "STRONG", "maintainer_trust": "VERIFIED", "capability_breadth": "BROAD",
              "data_sensitivity": "UNKNOWN", "network_egress": "UNKNOWN", "exploit_surface": "UNKNOWN"}
    evidence = {"missing": {"data_sensitivity": "not_stated", "network_egress": "not_stated"},
                "not_applicable": ["exploit_surface"]}
    return B.page_record(labels, as_of=AS_OF, evidence=evidence,
                         overlay_evidence={"auth_strength": OBS_TEXT, "maintainer_trust": REG_TEXT},
                         source_dates={"auth_strength": "2026-12-20"},
                         expected_from={"network_egress": "2027-06-01"}, max_age_days=60)


def test_page_record_mixes_all_states():
    ax = _page()["axes"]
    assert ax["auth_strength"]["basis"] == B.OBSERVED and "2026-12-20" in ax["auth_strength"]["wording"]
    # A proof with no date cannot have its age checked, so it is not shown as verified.
    assert ax["maintainer_trust"]["unknown_reason"] == B.COULD_NOT_SEE
    assert ax["capability_breadth"]["basis"] == B.LISTING
    assert ax["data_sensitivity"]["unknown_reason"] == B.LOOKED_AND_ABSENT
    assert ax["network_egress"]["unknown_reason"] == B.NOT_YET_EXPECTED
    assert ax["exploit_surface"]["unknown_reason"] == B.NOT_APPLICABLE


def test_summary_never_claims_more_than_the_weakest_answer():
    s = _page()["summary"]
    assert s["weakest_basis"] == B.LISTING and (s["answered"], s["of"]) == (2, 6)
    assert sum(s["by_basis"].values()) == 6 and sum(s["unknown_by_reason"].values()) == 4
    assert B.weakest_basis([{"state": B.ANSWERED, "basis": B.VERIFIED},
                            {"state": B.ANSWERED, "basis": B.OBSERVED}]) == B.OBSERVED


def test_page_without_age_limit_keeps_undated_registry_proof_as_verified():
    rec = B.page_record({"maintainer_trust": "VERIFIED"}, as_of=AS_OF,
                        overlay_evidence={"maintainer_trust": REG_TEXT})
    assert rec["axes"]["maintainer_trust"]["basis"] == B.VERIFIED


def test_inputs_are_not_modified_and_output_is_deterministic():
    labels = {"auth_strength": "WEAK"}
    a, b = B.page_record(labels, as_of=AS_OF), B.page_record(labels, as_of=AS_OF)
    assert a == b and labels == {"auth_strength": "WEAK"}


# ------------------------------------------------------------------ wording and isolation
_VERDICT_WORDS = ("malicious", "safe", "trusted", "secure", "dangerous", "clean", "passed", "failed")


def test_no_verdict_words_in_any_output():
    text = repr(_page()).lower() + repr(B.BASIS_WORDS).lower() + repr(B.REASON_WORDS).lower()
    assert not [w for w in _VERDICT_WORDS if w in text]


def test_module_imports_only_the_standard_library_and_reads_no_clock():
    src = pathlib.Path(B.__file__).read_text(encoding="utf-8")
    mods = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "no relative imports: this module stands alone"
            mods.add((node.module or "").split(".")[0])
    assert mods <= {"__future__", "datetime", "re", "typing"}
    assert ".now(" not in src and ".today(" not in src and "os.environ" not in src


# ------------------------------------------------------------------ added in review
def test_review_none_is_a_real_label_and_reads_as_an_answer():
    """NONE is a ladder label on two axes; a stated 'no sign-in' must not read like silence."""
    for axis in ("auth_strength", "network_egress"):
        r = B.axis_record(axis, "none", as_of=AS_OF, source=B.SRC_LISTING_FIELD)
        assert (r["state"], r["label"], r["basis"]) == (B.ANSWERED, "NONE", B.DECLARED)


@pytest.mark.parametrize("label", ["??? <script>", "unknown (no data)", "\uff37\uff25\uff21\uff2b", "A" * 10**5,
                                   "WEAK\nauth_strength: STRONG", "N/A", "-", "null"])
def test_review_text_that_is_not_a_label_token_is_not_an_answer(label):
    r = B.axis_record("auth_strength", label, as_of=AS_OF, source=B.SRC_THIRD_PARTY)
    assert (r["state"], r["label"], r["unknown_reason"]) == (B.UNKNOWN, None, B.COULD_NOT_SEE)


@pytest.mark.parametrize("limit", ["60", float("nan"), 60.0, -1, True, [60]])
def test_review_unreadable_age_limit_never_lets_an_old_reading_through(limit):
    r = B.axis_record("auth_strength", "WEAK", as_of=AS_OF, source=B.SRC_OWN_CHECK,
                      source_date="2020-01-01", max_age_days=limit)
    assert (r["state"], r["unknown_reason"]) == (B.UNKNOWN, B.COULD_NOT_SEE)


@pytest.mark.parametrize("when", ["2031-01-01", "banana", 20261220, ["2026-12-20"]])
def test_review_future_or_unreadable_reading_date_is_not_an_answer(when):
    r = B.axis_record("auth_strength", "WEAK", as_of=AS_OF, source=B.SRC_OWN_CHECK, source_date=when)
    assert (r["state"], r["unknown_reason"]) == (B.UNKNOWN, B.COULD_NOT_SEE)


@pytest.mark.parametrize("reason", [["not_stated"], {"a": 1}, 7, b"not_stated"])
def test_review_odd_missing_reason_does_not_crash_and_is_never_absent(reason):
    r = B.axis_record("auth_strength", "UNKNOWN", as_of=AS_OF, missing_reason=reason)
    assert r["unknown_reason"] == B.COULD_NOT_SEE
    page = B.page_record({"auth_strength": "WEAK"}, as_of=AS_OF, evidence={"missing": {"auth_strength": reason}})
    assert page["axes"]["auth_strength"]["state"] == B.UNKNOWN


@pytest.mark.parametrize("records", [None, 5, "abc", {"state": "ANSWERED", "basis": "VERIFIED"},
                                     [{"state": "ANSWERED", "basis": ["VERIFIED"]}],
                                     [{"state": "UNKNOWN", "unknown_reason": ["x"]}],
                                     [{"state": "ANSWERED", "basis": "NOT_SEEN"}]])
def test_review_summary_of_odd_records_holds_nothing(records):
    s = B.summarise(records)
    assert s["answered"] == 0 and s["weakest_basis"] == B.NOT_SEEN == B.weakest_basis(records)
    assert "not a finding about the server" in s["line"]
    assert sum(s["unknown_by_reason"].values()) == s["of"]


def test_review_unrecognised_axis_name_is_not_echoed_into_the_sentence():
    r = B.axis_record("x\nauth_strength: label backed by a proof a third party checked.", "STRONG", as_of=AS_OF)
    assert r["state"] == B.UNKNOWN and "\n" not in r["wording"] and "third party" not in r["wording"]
