"""version_status: a past bad version never raises a rating; only a confirmed malicious current release can, and only when switched on."""
import pytest

import version_status as VS


def mal(id_, pkg, versions=None, events=None, eco="npm", **extra):
    entry = {"package": {"name": pkg, "ecosystem": eco}}
    if versions:
        entry["versions"] = versions
    if events:
        entry["ranges"] = [{"type": "SEMVER", "events": events}]
    return {"id": id_, "published": "2025-11-24T16:31:47Z", "affected": [entry], **extra}


PM, PK, BB = "@postman/postman-mcp-server", "postmark-mcp", "@browserbasehq/mcp"
HIJACK = mal("MAL-2025-190909", PM, ["2.4.11", "2.4.10", "2.4.12"])        # exact versions of a genuine project
BY_DESIGN = mal("MAL-2025-47604", PK, events=[{"introduced": "1.0.16"}])   # turned malicious, never came back
MERGED = mal("MAL-2025-191195", BB, ["2.1.1"], [{"introduced": "0"}])      # one source says "from 0", others 2.1.1
CVE = {"id": "GHSA-xxxx-yyyy-zzzz", "aliases": ["CVE-2026-0001"], "published": "2026-02-01T00:00:00Z",
       "affected": [{"package": {"name": "some_mcp", "ecosystem": "PyPI"},
                     "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "1.4.0"}]}]}]}


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv(VS.ENV_SWITCH, "1")


@pytest.mark.parametrize("eco,a,b,want", [
    ("npm", "1.0.10", "1.0.9", 1), ("npm", "2.0.0-alpha.2", "2.0.0", -1), ("npm", "2.0.0-rc.1", "2.0.0-beta.9", 1),
    ("npm", "1.0.0+build5", "1.0.0", 0), ("npm", "1.0.0-alpha.10", "1.0.0-alpha.9", 1),
    ("npm", "1.0.0-alpha", "1.0.0-alpha.1", -1), ("npm", "1.0.0-canary", "1.0.0-rc", -1),
    ("npm", "1.0.0-beta1", "1.0.0-beta.1", 1), ("npm", "1.0.0-r1", "1.0.0", -1),
    ("pypi", "1.0", "1.0.0", 0), ("pypi", "1.0.post1", "1.0", 1), ("pypi", "1.0.dev3", "1.0a1", -1),
    ("pypi", "1.0a1.dev1", "1.0a1", -1), ("pypi", "1.0-1", "1.0", 1), ("pypi", "1!0.5", "2.0", 1),
])
def test_version_order_follows_each_ecosystem(eco, a, b, want):
    assert VS._cmp(eco, a, b) == want


@pytest.mark.parametrize("junk", [None, 7, "", "latest", "abc", "v1.0.0", "1.0.0-01"])
def test_what_is_not_a_version_has_no_order(junk):
    assert VS.parse_version("npm", junk) is None
    if isinstance(junk, str):
        bounded = mal("GHSA-b", "p", events=[{"introduced": "1.0.0"}, {"fixed": "2.0.0"}])
        assert VS.affects(bounded, "npm", "p", junk) is None


def test_npm_versions_match_only_as_spelled():
    adv = mal("MAL-1", "p", ["1.0.0-beta1"])
    assert VS.check_version("npm", "p", "1.0.0-beta1", [adv])["answer"] == "named"
    assert VS.check_version("npm", "p", "1.0.0-beta.1", [adv])["answer"] == "not_named"


def test_a_lookup_never_reads_a_typo_or_a_missing_version_as_not_named():
    ever = ["2.4.9", "2.4.10", "2.4.11", "2.4.12", "2.15.0"]
    assert VS.check_version("npm", PM, "v2.4.11", [HIJACK], ever)["answer"] == "named"      # npm reads v2.4.11 as 2.4.11
    assert VS.check_version("npm", PM, "=2.4.11", [HIJACK])["version"] == "2.4.11"
    for junk in ("^2.4.0", "latest", "2.x", "", ">=2", None):
        assert VS.check_version("npm", PM, junk, [HIJACK], ever)["answer"] == "not_a_version"
    assert VS.check_version("npm", PM, "9.9.9", [HIJACK], ever)["answer"] == "no_such_version"
    assert VS.check_version("npm", PM, "2.15.0", [HIJACK], ever)["answer"] == "not_named"
    # a record's word stands for a version the registry has forgotten (PyPI deletes releases)
    assert VS.check_version("npm", PM, "2.4.11", [HIJACK], ["2.15.0"])["answer"] == "named"
    gone = dict(HIJACK, withdrawn="2026-01-01T00:00:00Z")
    got = VS.check_version("npm", PM, "2.4.11", [gone], ever)
    assert got["answer"] == "not_named" and got["withdrawn_advisories"] == ["MAL-2025-190909"]


def test_a_lookup_after_a_bad_first_release_cannot_tell():
    adv = mal("MAL-2", "p", ["1.0.0"])
    got = VS.check_version("npm", "p", "1.0.1", [adv], ["1.0.0", "1.0.1"])
    assert got["answer"] == "cannot_tell" and got["reason"] == "first_release_named"
    # PyPI forgets a deleted first release: the record's own versions place it
    py = mal("MAL-3", "q", ["0.1.0"], eco="PyPI")
    st = VS.listing_status("pypi", "q", "0.2.0", ["0.2.0"], ["0.2.0"], [py])
    assert st["state"] == VS.UNKNOWN and st["reason"] == "first_release_named"


def test_pinned_bad_version_is_named_and_others_are_not():
    bad = VS.check_version("npm", PM, "2.4.11", [HIJACK])
    assert bad["answer"] == "named" and bad["malicious"] and bad["advisories"][0]["id"] == "MAL-2025-190909"
    assert VS.check_version("npm", PM, "2.15.0", [HIJACK])["answer"] == "not_named"
    assert VS.check_version("npm", "postman-mcp-server", "2.4.11", [HIJACK])["answer"] == "not_named"
    assert VS.check_version("pypi", PM, "2.4.11", [HIJACK])["answer"] == "not_named"
    assert VS.check_version("pypi", "SOME-mcp", "1.0", [CVE])["answer"] == "named"


def test_hijacked_project_with_a_clean_current_release_is_past_only_and_never_floors(on):
    st = VS.listing_status("npm", PM, "2.15.0", ["2.4.9", "2.15.0"],
                           ["2.4.9", "2.4.10", "2.4.11", "2.4.12", "2.15.0"], [HIJACK], "2026-12-23")
    assert st["state"] == VS.PAST_ONLY and not st["malicious"] and VS.tier_floor(st) is None
    assert st["advisories"][0]["named_versions"] == ["2.4.10", "2.4.11", "2.4.12"]
    assert VS.page_note(st) == (
        "OpenSSF malicious-packages record MAL-2025-190909, published 2025-11-24, lists versions 2.4.10, 2.4.11, "
        "2.4.12 of @postman/postman-mcp-server as compromised. None of them can be installed today. "
        "The current release, 2.15.0, is not listed. Checked 2026-12-23.")


def test_rolled_back_project_is_past_only():
    """The bad versions were the newest; they were removed and latest went back."""
    adv = mal("MAL-2026-3588", "cmux-agent-mcp", ["0.1.3", "0.1.4"])
    st = VS.listing_status("npm", "cmux-agent-mcp", "0.1.2", ["0.1.1", "0.1.2"], ["0.1.1", "0.1.2", "0.1.3", "0.1.4"], [adv])
    assert st["state"] == VS.PAST_ONLY


def test_bad_version_left_installable_is_said_so():
    st = VS.listing_status("npm", PM, "2.15.0", ["2.4.9", "2.4.11", "2.15.0"], None, [HIJACK])
    assert st["state"] == VS.PAST_ONLY and st["advisories"][0]["still_installable"] == ["2.4.11"]
    assert "1 of them can still be installed" in VS.page_note(st)


def test_malicious_current_release_floors_critical_only_when_switched_on(monkeypatch):
    st = VS.listing_status("npm", PK, "1.0.18", ["1.0.15", "1.0.18"], None, [BY_DESIGN])
    assert st["state"] == VS.CURRENT_AFFECTED and st["malicious"]
    monkeypatch.delenv(VS.ENV_SWITCH, raising=False)
    assert VS.tier_floor(st) is None and VS.tier_floor(st, previous="CRITICAL") is None
    monkeypatch.setenv(VS.ENV_SWITCH, "1")
    assert VS.tier_floor(st) == "CRITICAL"


def test_a_bad_release_under_another_tag_counts_as_current(on):
    st = VS.listing_status("npm", PM, "2.15.0", ["2.4.12", "2.15.0"], None, [HIJACK], also_current=["2.4.12"])
    assert st["state"] == VS.CURRENT_AFFECTED and VS.tier_floor(st) == "CRITICAL"


def test_a_new_release_does_not_clear_an_open_ended_advisory(on):
    st = VS.listing_status("npm", PK, "1.0.99", ["1.0.99"], None, [BY_DESIGN])
    assert st["state"] == VS.CURRENT_AFFECTED and VS.tier_floor(st) == "CRITICAL" and st["advisories"][0]["open_ended"]


def test_a_new_release_after_a_bad_first_release_is_not_shown_as_clean(on):
    """Born bad, exact versions named, then a new version appears: the publisher is the suspect."""
    adv = mal("MAL-2", "x402-scraper-mcp", ["1.0.0"])
    st = VS.listing_status("npm", "x402-scraper-mcp", "2.0.1", ["1.0.0", "2.0.1"], None, [adv])
    assert st["state"] == VS.UNKNOWN and st["reason"] == "first_release_named"
    assert VS.tier_floor(st) is None and VS.tier_floor(st, previous="CRITICAL") == "CRITICAL"
    assert "do not treat a later release as checked" in VS.page_note(st)


def test_floor_ends_only_on_a_clean_read_that_has_stood(on):
    during = VS.listing_status("npm", PM, "2.4.12", ["2.4.9", "2.4.12"], None, [HIJACK])
    after = VS.listing_status("npm", PM, "2.4.13", ["2.4.9", "2.4.13"], ["2.4.9", "2.4.12", "2.4.13"], [HIJACK])
    assert VS.tier_floor(during) == "CRITICAL" and after["state"] == VS.PAST_ONLY
    assert VS.tier_floor(after) is None                                   # never floored: a past version does not raise
    assert VS.tier_floor(after, "CRITICAL", clean_days=3) == "CRITICAL"
    assert VS.tier_floor(after, "CRITICAL", clean_days=None) == "CRITICAL"
    assert VS.tier_floor(after, "CRITICAL", clean_days=VS.COOL_OFF_DAYS) is None
    # a named version left installable keeps the floor, however long the clean read has stood
    left = VS.listing_status("npm", PM, "2.4.13", ["2.4.9", "2.4.12", "2.4.13"], None, [HIJACK])
    assert left["state"] == VS.PAST_ONLY and VS.tier_floor(left, "CRITICAL", clean_days=99) == "CRITICAL"


def test_unknown_never_starts_or_ends_a_floor(on):
    unread = VS.listing_status("npm", PM, None, ["2.15.0"], None, [HIJACK])
    assert unread["state"] == VS.UNKNOWN and unread["reason"] == "current_release_not_read"
    assert VS.tier_floor(unread) is None and VS.tier_floor(unread, "CRITICAL", clean_days=99) == "CRITICAL"
    withdrawn_advisory = VS.listing_status("npm", PK, "1.0.18", ["1.0.18"], None, [dict(BY_DESIGN, withdrawn="2026-12-01T00:00:00Z")])
    assert withdrawn_advisory["state"] == VS.NONE_KNOWN and VS.tier_floor(withdrawn_advisory, "CRITICAL") is None


def test_merged_blanket_record_does_not_call_a_vendors_live_release_malicious(on):
    st = VS.listing_status("npm", BB, "3.0.0", ["2.4.3", "3.0.0"], ["2.1.1", "2.4.3", "3.0.0"], [MERGED], "2026-12-23")
    assert st["state"] == VS.UNKNOWN and st["reason"] == "whole_package_claim"
    assert not st["malicious"] and VS.tier_floor(st) is None
    assert st["advisories"][0]["named_versions"] == ["2.1.1"]
    assert VS.check_version("npm", BB, "2.1.1", [MERGED])["answer"] == "named"
    assert VS.check_version("npm", BB, "3.0.0", [MERGED])["answer"] == "whole_package_claim"
    assert "could not confirm the current release, 3.0.0" in VS.page_note(st)
    dotted = mal("MAL-3", BB, ["2.1.1"], [{"introduced": "0.0.0"}])        # "0.0.0" is the same blanket
    assert VS.listing_status("npm", BB, "3.0.0", ["3.0.0"], None, [dotted])["state"] == VS.UNKNOWN


def test_withdrawn_is_malicious_only_when_confirmed(on):
    ever = ["1.0.0", "1.0.15", "1.0.16", "1.0.18"]
    open_ended = VS.listing_status("npm", PK, None, [], ever, [BY_DESIGN])
    assert open_ended["state"] == VS.WITHDRAWN and open_ended["malicious"] and VS.tier_floor(open_ended) == "CRITICAL"
    # a vendor rolled back, then retired the package: an exact past version is not enough
    retired = VS.listing_status("npm", "p", None, [], ["1.0.0", "1.0.1"], [mal("MAL-4", "p", ["1.0.1"])])
    assert retired["state"] == VS.WITHDRAWN and not retired["malicious"] and retired["reason"] == "removal_not_confirmed"
    assert VS.tier_floor(retired) is None
    # the merged blanket record must not floor a vendor that renames its package
    renamed = VS.listing_status("npm", BB, None, [], ["2.1.1", "3.0.0"], [MERGED])
    assert not renamed["malicious"] and VS.tier_floor(renamed) is None
    # the registry's own placeholder confirms it, as does a blanket-only record or every version named
    held = VS.listing_status("npm", "p", None, [], ["1.0.0", "1.0.1"], [mal("MAL-4", "p", ["1.0.1"])], registry_removed=True)
    born = VS.listing_status("npm", "typo-mcp", None, [], ["1.0.0"], [mal("MAL-5", "typo-mcp", events=[{"introduced": "0"}])])
    every = VS.listing_status("npm", "p", None, [], ["1.0.0", "1.0.1"], [mal("MAL-6", "p", ["1.0.0", "1.0.1"])])
    assert all(s["malicious"] and VS.tier_floor(s) == "CRITICAL" for s in (held, born, every))
    assert "security holding package" in VS.page_note(held)


def test_a_firm_finding_is_not_undone_by_an_unreadable_one(on):
    git_only = {"id": "GHSA-g", "affected": [{"package": {"name": PK, "ecosystem": "npm"},
                                             "ranges": [{"type": "GIT", "events": [{"introduced": "abc"}]}]}]}
    st = VS.listing_status("npm", PK, "1.0.18", ["1.0.18"], None, [git_only, BY_DESIGN])
    assert st["state"] == VS.CURRENT_AFFECTED and st["malicious"]
    alone = VS.listing_status("npm", PK, "1.0.18", ["1.0.18"], None, [git_only])
    assert alone["state"] == VS.UNKNOWN and alone["reason"] == "could_not_evaluate"


def test_vulnerability_never_floors_and_an_unfixed_one_is_a_plain_hit(on):
    cur = VS.listing_status("pypi", "Some.MCP", "1.3.0", ["1.3.0"], None, [CVE], "2026-12-23")
    assert cur["state"] == VS.CURRENT_AFFECTED and not cur["malicious"] and VS.tier_floor(cur) is None
    assert "covers the current release, 1.3.0. It lists a fix in 1.4.0." in VS.page_note(cur)
    fixed = VS.listing_status("pypi", "some-mcp", "1.4.0", ["1.3.0", "1.4.0"], None, [CVE])
    assert fixed["state"] == VS.PAST_ONLY and fixed["advisories"][0]["still_installable"] == ["1.3.0"]
    unfixed = {"id": "GHSA-u", "affected": [{"package": {"name": "p", "ecosystem": "npm"},
                                            "ranges": [{"type": "SEMVER", "events": [{"introduced": "0"}]}]}]}
    st = VS.listing_status("npm", "p", "9.9.9", ["9.9.9"], None, [unfixed])
    assert st["state"] == VS.CURRENT_AFFECTED and not st["malicious"] and "lists no fixed version" in VS.page_note(st)


def test_each_sentence_speaks_for_its_own_advisory():
    """A malicious past version and an ordinary flaw in the current one must not be merged into one claim."""
    old = mal("MAL-1", "p", ["1.0.1"])
    flaw = {"id": "GHSA-1", "affected": [{"package": {"name": "p", "ecosystem": "npm"},
                                         "ranges": [{"type": "SEMVER", "events": [{"introduced": "2.0.0"}]}]}]}
    st = VS.listing_status("npm", "p", "2.0.0", ["1.0.0", "2.0.0"], ["1.0.0", "1.0.1", "2.0.0"], [old, flaw])
    assert st["state"] == VS.CURRENT_AFFECTED and not st["malicious"]
    note = VS.page_note(st)
    assert "MAL-1, published 2025-11-24, lists version 1.0.1 of p as compromised." in note
    assert "Advisory GHSA-1 reports a vulnerability in p. It covers the current release, 2.0.0." in note
    assert "among them" not in note and "GHSA-1, MAL" not in note


def test_removed_releases_are_named_from_the_advisory():
    adv = mal("MAL-7", "zotero-mcp-server", ["0.3.1"], eco="PyPI")
    st = VS.listing_status("pypi", "zotero_mcp_server", "0.4.0", ["0.2.0", "0.4.0"], ["0.2.0", "0.4.0"], [adv])
    assert st["state"] == VS.PAST_ONLY and st["advisories"][0]["named_versions"] == ["0.3.1"]


def test_page_sentences_never_use_the_words_listing_pages_ban():
    for st in (VS.listing_status("npm", PM, "2.15.0", ["2.15.0"], ["2.4.11", "2.15.0"], [HIJACK]),
               VS.listing_status("npm", PK, "1.0.18", ["1.0.18"], None, [BY_DESIGN]),
               VS.listing_status("npm", PK, None, [], ["1.0.18"], [BY_DESIGN]),
               VS.listing_status("npm", BB, "3.0.0", ["3.0.0"], None, [MERGED])):
        note = VS.page_note(st).lower()
        assert "compromised" in note and not any(w in note for w in ("malicious ", "untrusted", " unsafe"))


def test_no_advisory_is_never_reassurance():
    st = VS.listing_status("npm", "fine-mcp", "1.0.0", ["1.0.0"], None, [HIJACK])     # another package's advisory
    assert st["state"] == VS.NONE_KNOWN and VS.page_note(st) is None and st["advisories"] == []
    assert VS.listing_status("npm", "gone", None, None, None, [])["state"] == VS.UNKNOWN


def test_range_boundaries_in_any_order():
    events = [{"introduced": "1.0.0"}, {"last_affected": "1.2.0"}, {"introduced": "2.0.0"}, {"fixed": "2.0.5"}]
    want = {"0.9.0": False, "1.0.0": True, "1.2.0": True, "1.2.1": False,
            "2.0.0": True, "2.0.4": True, "2.0.5": False, "3.0.0": False, "2.0.5-rc.1": True}
    for ev in (events, events[::-1]):
        adv = mal("GHSA-r", "p", events=ev)
        assert {v: VS.affects(adv, "npm", "p", v) for v in want} == want
