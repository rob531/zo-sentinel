"""version_ratings: a release's standing comes from public advisories; only a reported compromise changes its tier."""
import copy
import time

import pytest

import version_ratings as VR


def adv(id_, pkg, versions=None, events=None, eco="npm", **extra):
    entry = {"package": {"name": pkg, "ecosystem": eco}}
    if versions:
        entry["versions"] = versions
    if events:
        entry["ranges"] = [{"type": "SEMVER" if eco == "npm" else "ECOSYSTEM", "events": events}]
    return {"id": id_, "published": "2025-11-24T16:31:47Z", "affected": [entry], **extra}


PKG = "some-mcp"
HIJACK = adv("MAL-2025-0001", PKG, ["2.4.11", "2.4.10"])                       # exact versions named
FROM_ZERO = adv("MAL-2025-0002", PKG, events=[{"introduced": "0"}])            # a whole-package claim
FLAW = adv("GHSA-aaaa-bbbb-cccc", PKG, events=[{"introduced": "1.0.0"}, {"fixed": "1.2.0"}])
GIT_ONLY = {"id": "GHSA-dddd-eeee-ffff", "published": "2026-01-02T00:00:00Z",
            "affected": [{"package": {"name": PKG, "ecosystem": "npm"},
                          "ranges": [{"type": "GIT", "events": [{"introduced": "abc"}]}]}]}
EVER = ["1.0.0", "1.1.0", "1.2.0", "2.4.9", "2.4.10", "2.4.11", "2.4.12"]


def rec(version, advisories, ever=EVER, eco="npm", pkg=PKG, **kw):
    kw.setdefault("published", "2025-09-17T10:00:00.000Z")
    kw.setdefault("installable", True)
    return VR.version_record(eco, pkg, version, advisories=advisories, ever_published=ever, **kw)


def releases(*versions, installable=True):
    return [{"version": v, "published": f"2025-01-{i + 1:02d}T00:00:00Z", "installable": installable}
            for i, v in enumerate(versions)]


# --------------------------------------------------------------------------------- the switch
def test_enabled_is_off_by_default(monkeypatch):
    monkeypatch.delenv(VR.ENV_SWITCH, raising=False)
    assert VR.enabled() is False
    for value in ("0", "", "true", "yes", "on", "2"):
        monkeypatch.setenv(VR.ENV_SWITCH, value)
        assert VR.enabled() is False
    monkeypatch.setenv(VR.ENV_SWITCH, " 1 ")
    assert VR.enabled() is True


def test_the_switch_is_its_own_and_not_the_floor_rule_switch(monkeypatch):
    monkeypatch.delenv(VR.ENV_SWITCH, raising=False)
    monkeypatch.setenv("VERSION_AWARE_RATING", "1")
    assert VR.ENV_SWITCH == "VERSION_RATINGS" and VR.enabled() is False


# ------------------------------------------------------------------------------ each standing
def test_reported_compromised_when_a_compromise_advisory_names_the_exact_version():
    r = rec("2.4.11", [HIJACK, FLAW])
    assert r == {"version": "2.4.11", "published": "2025-09-17", "installable": True,
                 "standing": "reported_compromised", "reason": None,
                 "advisories": [{"id": "MAL-2025-0001", "kind": "malicious", "published": "2025-11-24"}]}


def test_a_neighbouring_version_the_advisory_does_not_name_is_no_report():
    r = rec("2.4.12", [HIJACK, FLAW])
    assert (r["standing"], r["reason"], r["advisories"]) == ("no_report", None, [])


def test_reported_vulnerable_when_a_vulnerability_range_covers_the_version():
    r = rec("1.1.0", [HIJACK, FLAW])
    assert r["standing"] == "reported_vulnerable" and r["reason"] is None
    assert r["advisories"] == [{"id": "GHSA-aaaa-bbbb-cccc", "kind": "vulnerability", "published": "2025-11-24"}]
    assert rec("1.2.0", [FLAW])["standing"] == "no_report"            # the fixed version


def test_whole_package_claim_gives_unclear_with_its_reason_and_advisory():
    r = rec("2.4.9", [FROM_ZERO])
    assert (r["standing"], r["reason"]) == ("unclear", "whole_package_claim")
    assert [a["id"] for a in r["advisories"]] == ["MAL-2025-0002"]


def test_an_advisory_that_cannot_be_evaluated_gives_unclear():
    r = rec("2.4.9", [GIT_ONLY])
    assert (r["standing"], r["reason"]) == ("unclear", "cannot_tell")
    assert r["advisories"] == [{"id": "GHSA-dddd-eeee-ffff", "kind": "vulnerability", "published": "2026-01-02"}]


def test_a_later_release_after_a_named_first_release_is_unclear():
    first = adv("MAL-2025-0003", PKG, ["1.0.0"])
    r = rec("2.4.9", [first])
    assert (r["standing"], r["reason"]) == ("unclear", "first_release_named")
    assert r["advisories"] == [{"id": "MAL-2025-0003", "kind": "malicious", "published": "2025-11-24"}]
    assert rec("1.0.0", [first])["standing"] == "reported_compromised"


def test_whole_package_claim_outranks_a_vulnerability_on_the_same_version():
    r = rec("1.1.0", [FLAW, FROM_ZERO])
    assert (r["standing"], r["reason"]) == ("unclear", "whole_package_claim")
    assert [a["id"] for a in r["advisories"]] == ["MAL-2025-0002", "GHSA-aaaa-bbbb-cccc"]
    assert VR.version_tier(r["standing"], "LOW") is None


def test_an_exact_compromise_hit_stands_beside_a_whole_package_claim():
    merged = adv("MAL-2025-0004", PKG, ["2.4.11"], [{"introduced": "0"}])
    assert rec("2.4.11", [merged])["standing"] == "reported_compromised"
    assert rec("2.4.9", [merged])["standing"] == "unclear"


def test_a_version_the_registry_never_published_is_unclear_and_never_no_report():
    r = rec("9.9.9", [HIJACK])
    assert (r["standing"], r["reason"], r["advisories"]) == ("unclear", "no_such_version", [])


def test_advisories_for_another_package_or_ecosystem_do_not_count():
    other = adv("MAL-2025-0005", "other-mcp", ["2.4.11"])
    pypi = adv("MAL-2025-0006", PKG, ["2.4.11"], eco="PyPI")
    assert rec("2.4.11", [other, pypi])["standing"] == "no_report"


def test_pypi_names_and_versions_follow_their_own_rules():
    a = adv("MAL-2025-0007", "Some_MCP", ["1.0"], eco="PyPI")
    r = rec("1.0.0", [a], ever=["0.9", "1.0.0"], eco="pypi", pkg="some-mcp")
    assert r["standing"] == "reported_compromised"


# ----------------------------------------------------------------------- withdrawn advisories
def test_withdrawn_advisories_are_ignored():
    gone = {**HIJACK, "withdrawn": "2025-12-01T00:00:00Z"}
    gone_claim = {**FROM_ZERO, "withdrawn": "2025-12-01T00:00:00Z"}
    gone_flaw = {**FLAW, "withdrawn": "2025-12-01T00:00:00Z"}
    for version in ("2.4.11", "1.1.0", "2.4.9"):
        r = rec(version, [gone, gone_claim, gone_flaw])
        assert (r["standing"], r["advisories"]) == ("no_report", [])
    assert rec("2.4.11", [gone, FLAW])["standing"] == "no_report"
    assert rec("1.1.0", [gone_claim, FLAW])["standing"] == "reported_vulnerable"


# ---------------------------------------------------------------------------------- the tier
@pytest.mark.parametrize("listing", ["LOW", "MEDIUM", "HIGH", "CRITICAL", None])
def test_version_tier(listing):
    assert VR.version_tier("reported_compromised", listing) == "CRITICAL"
    assert VR.version_tier("reported_vulnerable", listing) == listing
    assert VR.version_tier("no_report", listing) == listing
    assert VR.version_tier("unclear", listing) is None
    assert VR.version_tier("something_else", listing) is None


def test_a_vulnerability_never_gives_critical():
    worst = {"id": "GHSA-9999-9999-9999", "aliases": ["CVE-2026-9999"], "published": "2026-03-01T00:00:00Z",
             "database_specific": {"severity": "CRITICAL"},
             "severity": [{"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:C/C:H/I:H/A:H"}],
             "affected": [{"package": {"name": PKG, "ecosystem": "npm"}, "versions": ["1.1.0"],
                           "ranges": [{"type": "SEMVER", "events": [{"introduced": "0"}]}]}]}
    for version in EVER:
        r = rec(version, [worst, FLAW])
        assert r["standing"] == "reported_vulnerable"
        for listing in ("LOW", "MEDIUM", "HIGH", None):
            assert VR.version_tier(r["standing"], listing) == listing != "CRITICAL"


# ------------------------------------------------------------------------- the package record
def test_package_record_shape_and_newest_first():
    out = VR.package_record("npm", PKG, current="2.4.12", registry_removed=False,
                            releases=releases("1.0.0", "2.4.11", "1.10.0", "2.4.10", "1.9.0", "2.4.12", "2.4.12-rc.1"),
                            advisories=[HIJACK])
    assert set(out) == {"current", "registry_removed", "versions", "left_out", "vulnerable_not_listed"} and out["left_out"] == []
    assert out["current"] == "2.4.12" and out["registry_removed"] is False
    assert [e["version"] for e in out["versions"]] == ["2.4.12", "2.4.12-rc.1", "2.4.11", "2.4.10", "1.10.0", "1.9.0", "1.0.0"]
    assert [e["standing"] for e in out["versions"]].count("reported_compromised") == 2
    assert VR.sound(out)


def test_unparseable_versions_are_placed_by_published_date():
    rels = [{"version": "1.0.0", "published": "2025-01-01", "installable": True},
            {"version": "2.0.0", "published": "2025-03-01", "installable": True},
            {"version": "3.0.0", "published": "2025-05-01", "installable": True},
            {"version": "2.0.0.1", "published": "2025-04-01", "installable": True},    # not semver
            {"version": "weird", "published": None, "installable": True},
            {"version": "0.1-legacy", "published": "2024-01-01", "installable": False}]
    out = VR.package_record("npm", PKG, current="3.0.0", registry_removed=False, releases=rels, advisories=[])
    assert [e["version"] for e in out["versions"]] == ["3.0.0", "2.0.0.1", "2.0.0", "1.0.0", "0.1-legacy", "weird"]
    assert all(e["standing"] == "no_report" for e in out["versions"])
    assert VR.sound(out)


def test_an_unparseable_version_is_still_read_against_the_advisories():
    rels = releases("1.0.0", "1.0.0.5")
    by_name = adv("MAL-2025-0008", PKG, ["1.0.0.5"])
    out = VR.package_record("npm", PKG, current="1.0.0", registry_removed=False, releases=rels, advisories=[by_name])
    assert {e["version"]: e["standing"] for e in out["versions"]} == {"1.0.0.5": "reported_compromised",
                                                                    "1.0.0": "no_report"}
    out = VR.package_record("npm", PKG, current="1.0.0", registry_removed=False, releases=rels, advisories=[FROM_ZERO])
    assert {e["standing"] for e in out["versions"]} == {"unclear"}
    out = VR.package_record("npm", PKG, current="1.0.0", registry_removed=False, releases=rels, advisories=[FLAW])
    assert {e["version"]: (e["standing"], e["reason"]) for e in out["versions"]} == {
        "1.0.0.5": ("unclear", "cannot_tell"), "1.0.0": ("reported_vulnerable", None)}


def test_keep_newest_trims_but_keeps_every_entry_that_is_not_no_report():
    many = [f"1.{i}.0" for i in range(50)]
    old_bad = adv("MAL-2025-0009", PKG, ["1.3.0"])
    old_flaw = adv("GHSA-gggg-hhhh-iiii", PKG, ["1.5.0", "1.6.0"])
    out = VR.package_record("npm", PKG, current="1.49.0", registry_removed=False, releases=releases(*many),
                            advisories=[old_bad, old_flaw], keep_newest=4)
    assert [e["version"] for e in out["versions"]] == ["1.49.0", "1.48.0", "1.47.0", "1.46.0",
                                                       "1.6.0", "1.5.0", "1.3.0"]
    assert [e["standing"] for e in out["versions"]][4:] == ["reported_vulnerable", "reported_vulnerable",
                                                            "reported_compromised"]
    none = VR.package_record("npm", PKG, current="1.49.0", registry_removed=False, releases=releases(*many),
                             advisories=[old_bad, old_flaw], keep_newest=0)
    assert [e["version"] for e in none["versions"]] == ["1.49.0", "1.6.0", "1.5.0", "1.3.0"]   # the current one stays
    default = VR.package_record("npm", PKG, current="1.49.0", registry_removed=False, releases=releases(*many),
                                advisories=[old_bad, old_flaw])
    assert len(default["versions"]) == 33 and VR.KEEP_NEWEST == 30


def test_a_whole_package_claim_keeps_every_release_however_many():
    many = [f"1.{i}.0" for i in range(40)]
    out = VR.package_record("npm", PKG, current="1.39.0", registry_removed=False, releases=releases(*many),
                            advisories=[FROM_ZERO], keep_newest=2)
    assert len(out["versions"]) == 40 and {e["standing"] for e in out["versions"]} == {"unclear"}


def test_a_named_version_the_registry_no_longer_lists_is_kept_as_not_installable():
    out = VR.package_record("npm", PKG, current=None, registry_removed=True,
                            releases=[{"version": "0.0.1-security", "published": "2025-09-27", "installable": False}],
                            advisories=[HIJACK, adv("MAL-2025-0010", "other-mcp", ["7.7.7"])])
    assert out["current"] is None and out["registry_removed"] is True
    by = {e["version"]: e for e in out["versions"]}
    assert set(by) == {"2.4.11", "2.4.10", "0.0.1-security"}
    assert by["2.4.11"] == {"version": "2.4.11", "published": None, "installable": False,
                            "standing": "reported_compromised", "reason": None,
                            "advisories": [{"id": "MAL-2025-0001", "kind": "malicious", "published": "2025-11-24"}]}
    assert VR.sound(out)


def test_package_record_is_deterministic_and_drops_duplicate_and_empty_releases():
    rels = releases("1.0.0", "1.1.0", "1.0.0") + [{"version": " "}, {"published": "2025-01-01"}, None]
    a = VR.package_record("npm", PKG, current=" ", registry_removed=0, releases=rels, advisories=[FLAW])
    b = VR.package_record("npm", PKG, current="", registry_removed=False, releases=list(reversed(rels[:3])),
                          advisories=[FLAW])
    assert [e["version"] for e in a["versions"]] == ["1.1.0", "1.0.0"] == [e["version"] for e in b["versions"]]
    assert a["current"] is None and a["registry_removed"] is False


def test_inputs_are_not_changed():
    advisories, rels = [copy.deepcopy(HIJACK), copy.deepcopy(FLAW)], releases(*EVER)
    before = copy.deepcopy((advisories, rels))
    VR.package_record("npm", PKG, current="2.4.12", registry_removed=False, releases=rels, advisories=advisories)
    assert (advisories, rels) == before


# --------------------------------------------------------------------------------------- find
@pytest.fixture
def record():
    return VR.package_record("npm", PKG, current="2.4.12", registry_removed=False,
                             releases=releases(*EVER, "3.0.0-beta.1", "1.0.0.5"), advisories=[HIJACK, FLAW])


@pytest.mark.parametrize("typed,want", [
    ("2.4.11", "2.4.11"), ("v2.4.11", "2.4.11"), ("V2.4.11", "2.4.11"), (" 2.4.11 ", "2.4.11"),
    ("=2.4.11", "2.4.11"), ("==2.4.11", "2.4.11"), ("=v2.4.11", "2.4.11"), ("2.4.11\n", "2.4.11"),
    ("3.0.0-beta.1", "3.0.0-beta.1"), ("1.0.0.5", "1.0.0.5"),
])
def test_find_tolerates_how_people_type_a_version(record, typed, want):
    found = VR.find(record, "npm", typed)
    assert found is not None and found["version"] == want


@pytest.mark.parametrize("typed", [
    "^2.4.11", "~2.4.11", ">=2.4.11", "<3", "2.4.x", "2.x", "*", "2.4", "2", "latest", "next",
    "2.4.10 - 2.4.12", "2.4.11 || 2.4.12", "2.4.11,2.4.12", ">=2.4.10 <2.4.12", "", " ", "=", "v",
    "9.9.9", "2.4.11<script>", "2.4.11/../x", "2.4.11" + "0" * 60, None, 2, ["2.4.11"],
])
def test_find_rejects_ranges_tags_absent_versions_and_junk(record, typed):
    assert VR.find(record, "npm", typed) is None


def test_find_returns_a_copy_and_reads_pypi_spellings(record):
    found = VR.find(record, "npm", "2.4.11")
    found["standing"] = "no_report"
    assert VR.find(record, "npm", "2.4.11")["standing"] == "reported_compromised"
    py = VR.package_record("pypi", "some-mcp", current="1.0.0", registry_removed=False,
                           releases=releases("1.0.0", "1.1.0rc1"), advisories=[])
    assert VR.find(py, "pypi", "1.0")["version"] == "1.0.0"
    assert VR.find(py, "pypi", "==1.0.0")["version"] == "1.0.0"
    assert VR.find(py, "pypi", "v1.1.0-rc.1")["version"] == "1.1.0rc1"
    for ranged in (">=1.0", "~=1.0", "1.*", "!=1.0.0", "<2"):
        assert VR.find(py, "pypi", ranged) is None


def test_find_survives_a_record_that_is_not_one():
    for junk in (None, {}, {"versions": None}, {"versions": [None, {"version": 3}]}, []):
        assert VR.find(junk, "npm", "1.0.0") is None


# -------------------------------------------------------------------------------------- sound
def good():
    return {"current": None, "registry_removed": True, "versions": [
        {"version": "1.0.16", "published": "2025-09-17", "installable": False,
         "standing": "reported_compromised", "reason": None,
         "advisories": [{"id": "MAL-2025-47604", "kind": "malicious", "published": "2025-09-26"}]},
        {"version": "1.0.15", "published": None, "installable": False, "standing": "unclear",
         "reason": "first_release_named",
         "advisories": [{"id": "MAL-2025-47604", "kind": "malicious", "published": "2025-09-26"}]},
        {"version": "1.0.14", "published": "2025-09-01", "installable": True, "standing": "reported_vulnerable",
         "reason": None, "advisories": [{"id": "GHSA-aaaa-bbbb-cccc", "kind": "vulnerability", "published": None}]},
        {"version": "1.0.13", "published": "2025-08-01", "installable": True, "standing": "no_report",
         "reason": None, "advisories": []}]}


def test_sound_accepts_a_well_formed_record_and_extra_top_level_keys():
    assert VR.sound(good()) is True
    assert VR.sound({**good(), "current": "1.0.13", "registry": "npm", "checked": "2026-12-24"}) is True
    assert VR.sound({**good(), "left_out": []}) is True
    assert VR.sound({**good(), "left_out": ["1!2.0", "9" * 80]}) is True


def _edit(path, value):
    def change(r):
        target = r
        for key in path[:-1]:
            target = target[key]
        if value is KeyError:
            del target[path[-1]]
        else:
            target[path[-1]] = value
    return change


V0, A0 = ("versions", 0), ("versions", 0, "advisories", 0)
BROKEN = [
    (("current",), KeyError), (("current",), 3), (("current",), "1.0 || 2"), (("current",), "<b>"),
    (("registry_removed",), KeyError), (("registry_removed",), "yes"), (("registry_removed",), 1),
    (("versions",), KeyError), (("versions",), []), (("versions",), None), (("versions",), {"1.0.16": {}}),
    (V0, None), (V0, "1.0.16"),
    (V0 + ("version",), KeyError), (V0 + ("version",), ""), (V0 + ("version",), ">=1.0"),
    (V0 + ("version",), "1.0.16<script>"), (V0 + ("version",), 1.0), (V0 + ("version",), "1.0.13"),
    (V0 + ("published",), KeyError), (V0 + ("published",), "17 Sep 2025"),
    (V0 + ("published",), "2025-09-17T10:00:00Z"), (V0 + ("published",), 20250917),
    (V0 + ("installable",), KeyError), (V0 + ("installable",), "false"), (V0 + ("installable",), None),
    (V0 + ("standing",), KeyError), (V0 + ("standing",), "safe"), (V0 + ("standing",), None),
    (V0 + ("standing",), ["no_report"]), (V0 + ("standing",), "no_report"),
    (V0 + ("standing",), "reported_vulnerable"),
    (V0 + ("reason",), KeyError), (V0 + ("reason",), "because"),
    (V0 + ("advisories",), KeyError), (V0 + ("advisories",), []), (V0 + ("advisories",), None),
    (V0 + ("advisories",), ["MAL-2025-47604"]),
    (A0 + ("id",), KeyError), (A0 + ("id",), "x"), (A0 + ("id",), "MAL 2025/../1"), (A0 + ("id",), None),
    (A0 + ("kind",), KeyError), (A0 + ("kind",), "vulnerability"), (A0 + ("kind",), "bad"),
    (A0 + ("published",), KeyError), (A0 + ("published",), "yesterday"),
    (("checked",), "24 Dec 2026"), (("checked",), "2026-12-24\n"), (("checked",), 20261224), (("checked",), None),
    (("left_out",), None), (("left_out",), "1!2.0"), (("left_out",), [3]), (("left_out",), {"1!2.0": 1}),
    (("current",), "1.0.13\n"), (V0 + ("version",), "1.0.16\n"), (V0 + ("published",), "2025-09-17\n"),
    (A0 + ("id",), "MAL-2025-47604\n"), (A0 + ("published",), "2025-09-26\n"),
    (("versions", 1, "reason"), "cannot_tell\n"), (("versions", 1, "advisories"), []),
    (("versions", 1, "reason"), None), (("versions", 1, "reason"), ""), (("versions", 1, "reason"), "Not Sure!"),
    (("versions", 2, "advisories"), []),
    (("versions", 2, "advisories", 0, "kind"), "malicious"),
    (("versions", 3, "advisories"), [{"id": "GHSA-aaaa-bbbb-cccc", "kind": "vulnerability", "published": None}]),
    (("versions", 3, "reason"), "cannot_tell"),
]


@pytest.mark.parametrize("path,value", BROKEN)
def test_sound_rejects_malformed_records(path, value):
    r = good()
    _edit(path, value)(r)
    assert VR.sound(r) is False


@pytest.mark.parametrize("junk", [None, [], "record", 3, {}, {"versions": []}])
def test_sound_rejects_things_that_are_not_records(junk):
    assert VR.sound(junk) is False


def test_everything_package_record_builds_is_sound():
    for advisories in ([], [HIJACK], [FLAW], [FROM_ZERO], [GIT_ONLY], [HIJACK, FLAW, FROM_ZERO, GIT_ONLY]):
        out = VR.package_record("npm", PKG, current="2.4.12", registry_removed=False,
                                releases=releases(*EVER, "1.0.0.5"), advisories=advisories)
        assert VR.sound(out), advisories
        assert all(e["standing"] in VR.STANDINGS for e in out["versions"])


# ------------------------------------------------------------------------------------ wording
def test_wording_rules_hold_in_the_module():
    assert VR.STANDINGS == ("reported_compromised", "reported_vulnerable", "unclear", "no_report")
    assert VR.NO_REPORT_NOTE == ("No public advisory we read names this version. "
                                 "That is not a finding that it is safe.")
    assert "malicious" not in VR.NO_REPORT_NOTE.lower()
    assert VR.advisory_url("MAL-2025-47604") == "https://osv.dev/vulnerability/MAL-2025-47604"
    assert VR.advisory_url("x\"><script>") is None and VR.advisory_url(None) is None
    assert VR.advisory_url("MAL-2025-47604\n") is None


# ------------------------------------------------------- a source that narrowed its own claim
def test_a_whole_package_claim_its_own_source_later_narrowed_leaves_other_releases_alone():
    def origin(source, when, id_=None, versions=None):
        out = {"source": source, "modified_time": when}
        out.update({"id": id_} if id_ else {})
        out.update({"versions": versions} if versions
                   else {"ranges": [{"type": "SEMVER", "events": [{"introduced": "0"}]}]})
        return out
    narrowed = {**adv("MAL-2025-0020", PKG, ["2.4.11"], [{"introduced": "0"}]), "database_specific": {
        "malicious-packages-origins": [origin("ghsa-malware", "2025-11-25T00:08:14Z", "GHSA-x"),
                                       origin("other", "2025-12-01T04:11:22Z", versions=["2.4.11"]),
                                       origin("ghsa-malware", "2026-03-02T21:36:38Z", "GHSA-x", ["2.4.11"])]}}
    out = VR.package_record("npm", PKG, current="2.4.12", registry_removed=False, releases=releases(*EVER),
                            advisories=[narrowed])
    assert {e["version"]: e["standing"] for e in out["versions"]} == {
        **{v: "no_report" for v in EVER}, "2.4.11": "reported_compromised"}
    still = copy.deepcopy(narrowed)
    still["database_specific"]["malicious-packages-origins"].pop()
    out = VR.package_record("npm", PKG, current="2.4.12", registry_removed=False, releases=releases(*EVER),
                            advisories=[still])
    assert {e["version"]: e["standing"] for e in out["versions"]} == {
        **{v: "unclear" for v in EVER}, "2.4.11": "reported_compromised"}


# ----------------------------------------------------------------------- how npm spells a version
def test_an_advisory_spelling_with_v_or_build_metadata_is_the_registrys_release():
    spelled = adv("MAL-2025-0021", PKG, ["v1.0.0", "1.1.0+build.5", "=7.0.0", "7.0.0+b", "v7.0.0"])
    out = VR.package_record("npm", PKG, current="1.2.0", registry_removed=False,
                            releases=releases("1.0.0", "1.1.0", "1.2.0"), advisories=[spelled])
    assert {e["version"]: e["standing"] for e in out["versions"]} == {
        "7.0.0": "reported_compromised",                     # one entry, as the registry would spell it
        "1.2.0": "unclear", "1.1.0": "reported_compromised", "1.0.0": "reported_compromised"}
    assert VR.sound(out)
    assert VR.find(out, "npm", "1.1.0+x")["version"] == "1.1.0"
    assert VR.find(out, "npm", "v1.0.0+build.5")["version"] == "1.0.0"
    assert VR.find(out, "npm", "1.0.1+x") is None


def test_find_reads_build_metadata_as_the_same_release(record):
    assert VR.find(record, "npm", "2.4.11+x")["standing"] == "reported_compromised"
    assert VR.find(record, "npm", "=v2.4.11+build.5")["version"] == "2.4.11"
    assert VR.find(record, "npm", "2.4.11+") is None


# ------------------------------------------------------------------------------ "from 0.0.0-0"
@pytest.mark.parametrize("zero", ["0", "0.0.0", "0.0.0-0"])
def test_every_spelling_of_from_zero_is_a_whole_package_claim(zero):
    claim = adv("MAL-2025-0022", PKG, ["2.4.11"], [{"introduced": zero}])
    assert rec("2.4.11", [claim])["standing"] == "reported_compromised"
    r = rec("2.4.9", [claim])
    assert (r["standing"], r["reason"]) == ("unclear", "whole_package_claim")


# ----------------------------------------------------- an open range and a release made later
OPEN = {**adv("MAL-2025-47604", "postmark-mcp", events=[{"introduced": "1.0.16"}]),
        "published": "2025-09-26T04:14:45Z"}
PK_EVER = ["1.0.15", "1.0.16", "1.0.17", "1.0.18", "1.0.19"]


def pk(version, published, advisories=(OPEN,)):
    return VR.version_record("npm", "postmark-mcp", version, published=published, installable=False,
                             advisories=list(advisories), ever_published=PK_EVER)


def test_a_release_made_after_an_open_ended_advisory_is_unclear_not_named():
    for version, day in (("1.0.16", "2025-09-17"), ("1.0.17", "2025-09-22"), ("1.0.18", "2025-09-26T23:59:59Z")):
        r = pk(version, day)
        assert (r["standing"], r["reason"]) == ("reported_compromised", None), version
        assert [a["id"] for a in r["advisories"]] == ["MAL-2025-47604"]
    r = pk("1.0.19", "2025-09-27")
    assert (r["standing"], r["reason"]) == ("unclear", "published_after_advisory")
    assert r["advisories"] == [{"id": "MAL-2025-47604", "kind": "malicious", "published": "2025-09-26"}]
    assert VR.version_tier(r["standing"], "LOW") is None
    assert pk("1.0.15", "2025-09-01")["standing"] == "no_report"


def test_missing_dates_keep_an_open_ended_advisory_as_it_reads():
    assert pk("1.0.19", None)["standing"] == "reported_compromised"
    assert pk("1.0.19", "soon")["standing"] == "reported_compromised"
    undated = {k: v for k, v in OPEN.items() if k != "published"}
    assert pk("1.0.19", "2026-01-01", [undated])["standing"] == "reported_compromised"


def test_a_later_release_named_another_way_is_still_reported_compromised():
    exact = {**adv("MAL-2025-0023", "postmark-mcp", ["1.0.19"]), "published": "2025-10-01T00:00:00Z"}
    r = pk("1.0.19", "2025-09-27", [OPEN, exact])
    assert r["standing"] == "reported_compromised" and [a["id"] for a in r["advisories"]] == ["MAL-2025-0023"]
    closed = {**adv("MAL-2025-0024", "postmark-mcp", events=[{"introduced": "1.0.16"}, {"fixed": "1.0.20"}]),
              "published": "2025-09-26T00:00:00Z"}
    assert pk("1.0.19", "2025-09-27", [closed])["standing"] == "reported_compromised"   # a boundary someone chose
    # a vulnerability on the same release rides along; the release stays without a tier
    flaw = adv("GHSA-jjjj-kkkk-llll", "postmark-mcp", ["1.0.19"])
    r = pk("1.0.19", "2025-09-27", [OPEN, flaw])
    assert (r["standing"], r["reason"]) == ("unclear", "published_after_advisory")
    assert [a["id"] for a in r["advisories"]] == ["MAL-2025-47604", "GHSA-jjjj-kkkk-llll"]
    # a vulnerability's open range means what it says, whenever the release was made
    open_flaw = adv("GHSA-mmmm-nnnn-oooo", "postmark-mcp", events=[{"introduced": "1.0.16"}])
    assert pk("1.0.19", "2026-06-01", [open_flaw])["standing"] == "reported_vulnerable"


def test_the_open_range_rule_holds_in_a_package_record():
    rels = [{"version": v, "published": d, "installable": False} for v, d in (
        ("1.0.15", "2025-09-01"), ("1.0.16", "2025-09-17"), ("1.0.17", "2025-09-20"),
        ("1.0.18", "2025-09-25"), ("1.0.19", "2025-10-05"))]
    out = VR.package_record("npm", "postmark-mcp", current=None, registry_removed=True, releases=rels,
                            advisories=[OPEN])
    assert [(e["version"], e["standing"], e["reason"]) for e in out["versions"]] == [
        ("1.0.19", "unclear", "published_after_advisory"), ("1.0.18", "reported_compromised", None),
        ("1.0.17", "reported_compromised", None), ("1.0.16", "reported_compromised", None),
        ("1.0.15", "no_report", None)]
    assert VR.sound(out)


# ------------------------------------------------------------------------- the current release
def test_the_current_release_is_always_kept():
    many = [f"1.{i}.0" for i in range(50)] + ["2.0.0-beta.1", "2.0.0-beta.2", "2.0.0-beta.3"]
    out = VR.package_record("npm", PKG, current="1.2.0", registry_removed=False, releases=releases(*many),
                            advisories=[], keep_newest=2)
    assert [e["version"] for e in out["versions"]] == ["2.0.0-beta.3", "2.0.0-beta.2", "1.2.0"]
    assert out["current"] == "1.2.0" and VR.find(out, "npm", out["current"])["standing"] == "no_report"
    assert VR.sound(out)
    none = VR.package_record("npm", PKG, current="v1.2.0", registry_removed=False, releases=releases(*many),
                             advisories=[], keep_newest=0)
    assert [e["version"] for e in none["versions"]] == ["1.2.0"]
    py = VR.package_record("pypi", "some-mcp", current="1.0", registry_removed=False,
                           releases=releases("1.0.0", "2.0", "3.0", "4.0"), advisories=[], keep_newest=1)
    assert [e["version"] for e in py["versions"]] == ["4.0", "1.0.0"]


# ----------------------------------------------------------------- unclear always says because of what
def test_every_unclear_entry_a_package_record_builds_carries_its_advisory():
    first = adv("MAL-2025-0003", PKG, ["1.0.0"])
    for advisories in ([first], [FROM_ZERO], [GIT_ONLY], [first, FLAW], [FROM_ZERO, FLAW, GIT_ONLY]):
        out = VR.package_record("npm", PKG, current="2.4.12", registry_removed=False,
                                releases=releases(*EVER, "1.0.0.5"), advisories=advisories)
        unclear = [e for e in out["versions"] if e["standing"] == "unclear"]
        assert unclear and all(e["advisories"] for e in unclear), advisories
        assert VR.sound(out)
    out = VR.package_record("npm", PKG, current="2.4.12", registry_removed=False, releases=releases(*EVER),
                            advisories=[first])
    later = VR.find(out, "npm", "2.4.12")
    assert later["reason"] == "first_release_named" and [a["id"] for a in later["advisories"]] == ["MAL-2025-0003"]


# -------------------------------------------------------------------- one odd version string
def test_one_odd_version_string_is_left_out_and_the_record_stays_sound():
    long = "1.0.0-" + "a" * 60
    rels = releases("1.0.0", "1.1.0", long, "1!2.0", "1.2.0", "bad version", "1.0.0\n")
    out = VR.package_record("npm", PKG, current="1.2.0", registry_removed=False, releases=rels, advisories=[FLAW])
    assert [e["version"] for e in out["versions"]] == ["1.2.0", "1.1.0", "1.0.0"]
    assert out["left_out"] == sorted([long, "1!2.0", "bad version"]) and VR.sound(out)
    py = VR.package_record("pypi", "some-mcp", current="2.0", registry_removed=False,
                           releases=releases("1.0", "1!2.0", "2.0"), advisories=[])
    assert [e["version"] for e in py["versions"]] == ["2.0", "1.0"] and py["left_out"] == ["1!2.0"]
    assert VR.sound(py)
    # under a whole-package claim the odd one is still left out: the claim shows on every other release
    out = VR.package_record("npm", PKG, current="1.2.0", registry_removed=False, releases=rels, advisories=[FROM_ZERO])
    assert len(out["versions"]) == 3 and len(out["left_out"]) == 3 and VR.sound(out)


def test_an_odd_version_an_advisory_names_is_never_dropped():
    long = "1.0.0-" + "a" * 60
    named = adv("MAL-2025-0025", PKG, [long])
    out = VR.package_record("npm", PKG, current="1.1.0", registry_removed=False,
                            releases=releases("1.0.0", long, "1.1.0"), advisories=[named])
    assert out["left_out"] == [] and long in [e["version"] for e in out["versions"]]   # a compromise report
    assert VR.sound(out) is False                            # hidden whole, never shown without it
    epoch = adv("GHSA-pppp-qqqq-rrrr", "some-mcp", ["1!2.0"], eco="PyPI")
    out = VR.package_record("pypi", "some-mcp", current="1.0", registry_removed=False,
                            releases=releases("1.0", "1!2.0"), advisories=[epoch])
    # A vulnerability report is not a compromise report: its odd string is left out, the record stays usable.
    assert out["left_out"] == ["1!2.0"] and [e["standing"] for e in out["versions"]] == ["no_report"]
    assert VR.sound(out) is True


def test_a_wide_vulnerability_range_keeps_only_the_newest_of_the_old_releases_it_covers():
    many = [f"0.{i}.0" for i in range(200)] + ["1.0.0"]
    wide = adv("GHSA-aaaa-bbbb-cccc", PKG, events=[{"introduced": "0"}, {"fixed": "1.0.0"}])
    out = VR.package_record("npm", PKG, current="1.0.0", registry_removed=False, releases=releases(*many),
                            advisories=[wide], keep_newest=5)
    flaws = [e for e in out["versions"] if e["standing"] == "reported_vulnerable"]
    assert len(out["versions"]) == 5 + VR.KEEP_VULNERABLE and len(flaws) == 4 + VR.KEEP_VULNERABLE
    assert out["vulnerable_not_listed"] == 200 - len(flaws) and VR.sound(out)


def test_left_out_strings_do_not_use_up_the_newest_kept():
    rels = releases("1.0.0", "1.1.0", "1.2.0", "1.3.0-" + "b" * 60)
    out = VR.package_record("npm", PKG, current="1.2.0", registry_removed=False, releases=rels, advisories=[],
                            keep_newest=2)
    assert [e["version"] for e in out["versions"]] == ["1.2.0", "1.1.0"]


# -------------------------------------------- a compromise advisory filed without the usual id
def ghsa_malware(id_="GHSA-ssss-tttt-uuuu", versions=("1.1.0",), **extra):
    return {**adv(id_, PKG, list(versions)), "database_specific": {"cwe_ids": ["CWE-506"]}, **extra}


def test_an_embedded_code_advisory_without_the_compromise_id_is_unclear_not_a_vulnerability():
    r = rec("1.1.0", [ghsa_malware()])
    assert (r["standing"], r["reason"]) == ("unclear", "malware_advisory_without_mal_id")
    assert r["advisories"] == [{"id": "GHSA-ssss-tttt-uuuu", "kind": "vulnerability", "published": "2025-11-24"}]
    assert VR.version_tier(r["standing"], "LOW") is None
    assert rec("1.2.0", [ghsa_malware()])["standing"] == "no_report"
    from_zero = {**adv("GHSA-ssss-tttt-uuuu", PKG, events=[{"introduced": "0"}]),
                 "database_specific": {"cwe_ids": ["CWE-79", "cwe-506"]}}
    assert rec("2.4.9", [from_zero])["reason"] == "malware_advisory_without_mal_id"
    per_package = adv("GHSA-ssss-tttt-uuuu", PKG, ["1.1.0"])
    per_package["affected"][0]["database_specific"] = {"cwes": [{"cweId": "CWE-506"}]}
    assert rec("1.1.0", [per_package])["reason"] == "malware_advisory_without_mal_id"
    r = rec("1.1.0", [ghsa_malware(), FLAW])                              # beside an ordinary flaw
    assert r["reason"] == "malware_advisory_without_mal_id" and len(r["advisories"]) == 2
    out = VR.package_record("npm", PKG, current="1.2.0", registry_removed=False,
                            releases=releases("1.0.0", "1.1.0", "1.2.0", "1.1.0.5"),
                            advisories=[ghsa_malware(versions=("1.1.0", "1.1.0.5"))])
    assert {e["version"]: e["standing"] for e in out["versions"]} == {
        "1.2.0": "no_report", "1.1.0.5": "unclear", "1.1.0": "unclear", "1.0.0": "no_report"}
    assert VR.sound(out)


def test_the_same_advisory_with_the_compromise_id_or_another_weakness_reads_as_before():
    aliased = ghsa_malware(aliases=["MAL-2025-0026"])
    assert rec("1.1.0", [aliased])["standing"] == "reported_compromised"
    assert rec("1.1.0", [ghsa_malware(), HIJACK])["standing"] == "unclear"
    assert rec("2.4.11", [ghsa_malware(versions=("2.4.11",)), HIJACK])["standing"] == "reported_compromised"
    other = {**adv("GHSA-ssss-tttt-uuuu", PKG, ["1.1.0"]), "database_specific": {"cwe_ids": ["CWE-79"]}}
    assert rec("1.1.0", [other])["standing"] == "reported_vulnerable"
    for junk in (None, "CWE-506x", ["CWE-5060"], {"cwe_ids": 506}):
        odd = {**adv("GHSA-ssss-tttt-uuuu", PKG, ["1.1.0"]), "database_specific": {"cwe_ids": junk}}
        assert rec("1.1.0", [odd])["standing"] == "reported_vulnerable"
    assert rec("1.1.0", [{**ghsa_malware(), "withdrawn": "2026-01-01T00:00:00Z"}])["standing"] == "no_report"


# -------------------------------------------------------------------------------- a trailing newline
def test_a_trailing_newline_never_passes_a_check():
    r = rec("2.4.11", [{**HIJACK, "id": "MAL-2025-0001\n"}])
    assert r["advisories"] == []
    assert rec("2.4.11", [{**HIJACK, "published": "2025-11-24\n"}])["advisories"][0]["published"] == "2025-11-24"
    assert rec("2.4.11", [HIJACK], published="2025-09-1\n")["published"] is None


# ------------------------------------------------------------------------------------------ speed
def test_a_package_with_very_many_releases_builds_quickly():
    many = [f"{a}.{b}.{c}" for a in range(15) for b in range(10) for c in range(10)]
    rels = [{"version": v, "published": f"20{10 + i // 100:02d}-01-01", "installable": True}
            for i, v in enumerate(many)]
    bad = adv("MAL-2025-0027", PKG, [many[700], "v" + many[701], "99.0.0"])
    start = time.perf_counter()
    out = VR.package_record("npm", PKG, current=many[-1], registry_removed=False, releases=rels,
                            advisories=[bad, FLAW, adv("GHSA-vvvv-wwww-xxxx", PKG, events=[{"introduced": "3.0.0"},
                                                                                         {"fixed": "3.0.5"}])])
    took = time.perf_counter() - start
    assert len(many) == 1500 and took < 5, took
    by = {e["version"]: e["standing"] for e in out["versions"]}
    assert by[many[700]] == by[many[701]] == by["99.0.0"] == "reported_compromised"
    assert sum(1 for s in by.values() if s == "reported_vulnerable") == 20 + 5
    assert sum(1 for s in by.values() if s == "no_report") == 29 and VR.sound(out)   # 99.0.0 is the newest
    born = adv("MAL-2025-0028", PKG, [many[0]])
    start = time.perf_counter()
    out = VR.package_record("npm", PKG, current=many[-1], registry_removed=False, releases=rels, advisories=[born])
    assert time.perf_counter() - start < 5
    assert [e["standing"] for e in out["versions"]].count("unclear") == 1499 and VR.sound(out)
