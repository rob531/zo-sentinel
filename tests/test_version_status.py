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


@pytest.mark.parametrize("junk", [None, 7, "", "latest", "abc", "v", "=", "1.0.0+", "1.0.0-01"])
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


# ------------------------------------------------------------- a source that narrowed its claim
def origin(source, when, id_=None, versions=None, zero=False, **extra):
    out = {"source": source, "modified_time": when, "sha256": "0" * 64, **extra}
    if id_:
        out["id"] = id_
    if versions:
        out["versions"] = versions
    if zero:
        out["ranges"] = [{"type": "SEMVER", "events": [{"introduced": "0"}]}]
    return out


def merged(origins, versions=("2.1.1",), pkg=BB):
    return {**mal("MAL-2025-191195", pkg, list(versions), [{"introduced": "0"}]),
            "database_specific": {"malicious-packages-origins": origins}}


GH = "GHSA-j9hg-hmwf-9qx7"
NARROWED = merged([                       # as the public record stands: the same source claimed the
    origin("google-open-source-security", "2025-11-25T00:16:49Z", versions=["2.1.1"]),   # whole package,
    origin("ghsa-malware", "2025-11-25T00:08:14Z", GH, zero=True),                       # then named
    origin("amazon-inspector", "2025-12-01T04:11:22Z", versions=["2.1.1"]),              # one version
    origin("ghsa-malware", "2026-03-02T21:36:38Z", GH, versions=["2.1.1"])])


def test_a_whole_package_claim_its_own_source_later_narrowed_is_not_read(on):
    ever = ["1.0.0", "2.1.1", "2.4.3", "3.0.0"]
    assert VS.check_version("npm", BB, "2.1.1", [NARROWED], ever)["answer"] == "named"
    assert VS.check_version("npm", BB, "3.0.0", [NARROWED], ever)["answer"] == "not_named"
    st = VS.listing_status("npm", BB, "3.0.0", ["2.4.3", "3.0.0"], ever, [NARROWED], "2026-12-23")
    assert st["state"] == VS.PAST_ONLY and not st["malicious"] and VS.tier_floor(st) is None
    assert st["advisories"][0]["whole_package_claim"] is False
    assert st["advisories"][0]["named_versions"] == ["2.1.1"]
    assert "every version" not in VS.page_note(st)
    # read in either order: the newest word of each source is what counts
    flipped = merged(NARROWED["database_specific"]["malicious-packages-origins"][::-1])
    assert VS.check_version("npm", BB, "3.0.0", [flipped], ever)["answer"] == "not_named"


@pytest.mark.parametrize("origins", [
    None, [], "x", [None], [{}],
    [origin("ghsa-malware", "2026-03-02T21:36:38Z", GH, zero=True)],                       # still whole-package
    [origin("ghsa-malware", "2025-11-25T00:08:14Z", GH, versions=["2.1.1"]),               # widened later
     origin("ghsa-malware", "2026-03-02T21:36:38Z", GH, zero=True)],
    [origin("ghsa-malware", "2025-11-25T00:08:14Z", GH, zero=True),                        # another source's
     origin("amazon-inspector", "2026-03-02T21:36:38Z", "IN-MAL-1", versions=["2.1.1"])],  # word narrows nothing
    [origin("ghsa-malware", "2025-11-25T00:08:14Z", GH, zero=True),                        # another id of the
     origin("ghsa-malware", "2026-03-02T21:36:38Z", "GHSA-other", versions=["2.1.1"])],    # same source
    [origin("ghsa-malware", "2025-11-25T00:08:14Z", GH, zero=True),                        # same instant: doubt stands
     origin("ghsa-malware", "2025-11-25T00:08:14Z", GH, versions=["2.1.1"])],
    [origin("ghsa-malware", "yesterday", GH, versions=["2.1.1"])],                         # unreadable date
    [origin("ghsa-malware", None, GH, versions=["2.1.1"])],
    [origin("ghsa-malware", "2026-03-02T21:36:38Z", GH)],                                  # says nothing
    [origin("", "2026-03-02T21:36:38Z", GH, versions=["2.1.1"])],
    [origin("ghsa-malware", "2026-03-02T21:36:38Z", GH, versions="2.1.1")],
    [origin("ghsa-malware", "2026-03-02T21:36:38Z", GH, versions=["2.1.1"]), "junk"],
    [origin("ghsa-malware", "2026-03-02T21:36:38Z", GH, versions=["2.1.1"], ranges="0")],
])
def test_a_whole_package_claim_stands_unless_every_source_has_narrowed_it(origins):
    adv = merged(origins)
    assert VS.check_version("npm", BB, "3.0.0", [adv], ["2.1.1", "3.0.0"])["answer"] == "whole_package_claim"
    assert VS.check_version("npm", BB, "2.1.1", [adv], ["2.1.1", "3.0.0"])["answer"] == "named"


def test_a_narrowed_claim_with_no_exact_version_left_is_still_a_whole_package_claim():
    adv = merged([origin("ghsa-malware", "2026-03-02T21:36:38Z", GH, versions=["2.1.1"])], versions=())
    assert VS.check_version("npm", BB, "3.0.0", [adv], ["3.0.0"])["answer"] == "whole_package_claim"


def test_born_malicious_packages_stay_whole_package_claims():
    """Shapes of four public records whose newest word from a source is still 'every version'."""
    g, a = "ghsa-malware", "amazon-inspector"
    cases = {
        "mcp-knowledge-base": (["0.0.2"], [
            origin(g, "2025-09-16T04:57:06Z", "GHSA-f8qw-968c-jxpq", zero=True),
            origin(g, "2025-09-16T04:57:06Z", "GHSA-f8qw-968c-jxpq", zero=True),
            origin("google-open-source-security", "2025-09-17T05:58:45Z", versions=["0.0.2"]),
            origin(g, "2025-09-16T04:57:06Z", "GHSA-f8qw-968c-jxpq", zero=True)]),
        "proxy-seller-mcp": (["0.1.7"], [
            origin(a, "2026-07-14T03:47:41Z", "IN-MAL-2026-010380", versions=["0.1.7"]),
            origin(g, "2026-12-03T14:54:38Z", "GHSA-hcx6-mrh9-vc22", zero=True)]),
        "@bestcoolman/dev-mcp": (["0.0.5", "0.0.7"], [
            origin(g, "2026-11-09T22:42:45Z", "GHSA-vgx2-8w7x-xr8v", zero=True),
            origin(a, "2026-12-22T12:32:54Z", "IN-MAL-2026-025710", versions=["0.0.5"]),
            origin(a, "2026-12-22T12:33:01Z", "IN-MAL-2026-025711", versions=["0.0.7"])]),
        "mem0-mcp-server": (["1.0.6", "1.0.3"], [
            origin(g, "2026-11-16T19:58:41Z", "GHSA-9hvg-j8mj-55xr", zero=True),
            origin(a, "2026-12-22T15:30:34Z", "IN-MAL-2026-025839", versions=["1.0.6"])]),
    }
    for pkg, (versions, origins) in cases.items():
        adv = merged(origins, versions, pkg)
        got = VS.check_version("npm", pkg, "9.0.0", [adv], [*versions, "9.0.0"])
        assert got["answer"] == "whole_package_claim", pkg
        st = VS.listing_status("npm", pkg, "9.0.0", ["9.0.0"], [*versions, "9.0.0"], [adv])
        assert st["state"] == VS.UNKNOWN and st["reason"] == "whole_package_claim", pkg


# ----------------------------------------------------------------------- how npm spells a version
@pytest.mark.parametrize("a,b,same", [
    ("v1.0.0", "1.0.0", True), ("1.0.0+build.5", "1.0.0", True), ("=1.0.0", "1.0.0", True),
    ("=v1.0.0+x", "1.0.0+y", True), ("1.0.0", " 1.0.0 ", True), ("1.0.0-rc.1+b", "v1.0.0-rc.1", True),
    ("1.0.0", "1.0.1", False), ("1.0.0-beta1", "1.0.0-beta.1", False), ("1.0", "1.0.0", False),
    ("1.0.0", None, False), ("V1.0.0", "1.0.0", False),
])
def test_npm_reads_a_leading_v_and_build_metadata_as_the_same_release(a, b, same):
    assert VS.same_version("npm", a, b) is same and VS.same_version("npm", b, a) is same


def test_an_advisory_that_spells_a_version_the_long_way_still_names_it():
    adv = mal("MAL-8", "p", ["v1.0.0", "1.0.1+build.5"], [{"introduced": "v2.0.0"}, {"fixed": "2.1.0+b"}])
    ever = ["1.0.0", "1.0.1", "1.0.2", "2.0.5", "2.1.0"]
    got = {v: VS.check_version("npm", "p", v, [adv], ever)["answer"] for v in ever}
    assert got == {"1.0.0": "named", "1.0.1": "named", "1.0.2": "cannot_tell", "2.0.5": "named",
                   "2.1.0": "cannot_tell"}                    # the first release is named: later ones are not clean
    assert VS.check_version("npm", "p", "1.0.0+local", [adv], ever)["answer"] == "named"
    assert VS.check_version("npm", "p", "v1.0.1", [adv], ever)["answer"] == "named"
    assert VS.parse_version("npm", "v1.0.0") == VS.parse_version("npm", "1.0.0+b") == VS.parse_version("npm", "1.0.0")
    assert VS.canonical("npm", " =v1.0.0+b ") == "1.0.0" and VS.canonical("pypi", " 1.0+b ") == "1.0+b"
    # PyPI is untouched: a local version is its own release, and "1.0" is "1.0.0"
    assert VS.same_version("pypi", "1.0", "1.0.0") and not VS.same_version("pypi", "1.0+b", "1.0")


# ------------------------------------------------------------------------------- "from 0.0.0-0"
@pytest.mark.parametrize("zero", ["0", "0.0.0", "0.0.0-0", " 0.0.0-0 ", "0.0"])
def test_every_spelling_of_zero_is_a_whole_package_claim(zero, on):
    adv = mal("MAL-9", "p", ["1.0.1"], [{"introduced": zero}])
    assert VS.check_version("npm", "p", "1.0.1", [adv], ["1.0.0", "1.0.1", "2.0.0"])["answer"] == "named"
    assert VS.check_version("npm", "p", "2.0.0", [adv], ["1.0.0", "1.0.1", "2.0.0"])["answer"] == "whole_package_claim"
    st = VS.listing_status("npm", "p", "2.0.0", ["2.0.0"], ["1.0.0", "1.0.1", "2.0.0"], [adv])
    assert st["state"] == VS.UNKNOWN and st["reason"] == "whole_package_claim" and VS.tier_floor(st) is None
    assert st["advisories"][0]["named_versions"] == ["1.0.1"]
    assert VS.check_version("npm", "p", "2.0.0", [mal("MAL-9", "p", events=[{"introduced": "0.0.1-0"}])],
                            ["2.0.0"])["answer"] == "named"      # a boundary someone chose


# ------------------------------------------------------------------- facts worked out once, and why
def test_the_advisory_behind_first_release_named_is_given():
    adv, other = mal("MAL-2", "p", ["1.0.0"]), mal("MAL-5", "p", ["1.0.3"])
    got = VS.check_version("npm", "p", "1.0.1", [other, adv], ["1.0.0", "1.0.1", "1.0.3"])
    assert got["reason"] == "first_release_named"
    assert got["first_release_advisories"] == [{"id": "MAL-2", "kind": "malicious", "published": "2025-11-24"}]
    assert VS.check_version("npm", "p", "1.0.0", [adv], ["1.0.0"])["first_release_advisories"] == []


def test_facts_worked_out_once_give_the_same_answers():
    ever = ["1.0.0", "1.0.1", "2.0.0", "2.0.0-rc.1", "odd"]
    for advisories in ([], [mal("MAL-2", "p", ["1.0.0"])], [mal("MAL-3", "p", ["2.0.0"])],
                       [mal("MAL-4", "p", ["2.0.0"], [{"introduced": "0"}])]):
        facts = VS.package_facts("npm", "p", ever, advisories)
        for v in [*ever, "9.9.9", "v1.0.1", "^1"]:
            assert (VS.check_version("npm", "p", v, advisories, ever, facts=facts)
                    == VS.check_version("npm", "p", v, advisories, ever))
    py = VS.package_facts("pypi", "p", ["1.0"], [])
    assert VS.check_version("pypi", "p", "1.0.0", [], ["1.0"], facts=py)["answer"] == "not_named"
    assert VS.check_version("pypi", "p", "1.1", [], ["1.0"], facts=py)["answer"] == "no_such_version"


def test_open_range_only_tells_an_open_tail_from_a_chosen_stretch():
    tail = mal("MAL-6", "p", ["3.0.0"], [{"introduced": "1.0.0"}, {"fixed": "1.5.0"}, {"introduced": "2.0.0"}])
    want = {"1.2.0": False, "1.5.0": False, "2.0.0": True, "2.9.0": True, "3.0.0": False, "0.5.0": False}
    assert {v: VS.open_range_only(tail, "npm", "p", v) for v in want} == want
    capped = mal("MAL-7", "p", events=[{"introduced": "1.0.0"}, {"last_affected": "1.5.0"}])
    assert VS.open_range_only(capped, "npm", "p", "1.5.0") is False
    assert VS.open_range_only(dict(BY_DESIGN, withdrawn="2026-01-01T00:00:00Z"), "npm", PK, "1.0.18") is False
    assert VS.open_range_only(BY_DESIGN, "npm", PK, "1.0.18") is True
    assert VS.open_range_only(mal("MAL-5", "p", events=[{"introduced": "0"}]), "npm", "p", "1.0.0") is False
