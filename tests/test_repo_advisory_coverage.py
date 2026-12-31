"""repo_advisory_coverage: which repository advisories the Versions file cannot show, and why."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "evidence"))
import repo_advisory_coverage as C  # noqa: E402

PKGS = {"npm:foo": {"versions": [{"version": "1.0.0", "advisories": [{"id": "GHSA-aaaa-bbbb-cccc"}]}]},
        "pypi:bar": {"versions": [{"version": "2.0.0", "advisories": []}]}}


def adv(i, sev, eco, name, vuln, patched=""):
    return {"id": i, "severity": sev, "packages": [{"ecosystem": eco, "name": name, "vulnerable": vuln, "patched": patched}]}


def reasons(*advs):
    return {r["advisory"]: r["reason"] for r in C.classify(list(advs), PKGS)}


def test_parse_range():
    assert C.parse_range(">= 0.2.0, <= 0.6.0") == [(">=", "0.2.0"), ("<=", "0.6.0")]
    assert C.parse_range("= 0.1.0") == [("=", "0.1.0")]
    assert C.parse_range(">= 0.2.13 AND < 1.5.1") == [(">=", "0.2.13"), ("<", "1.5.1")]
    assert C.parse_range(">= 4.13.0 < 7.2.0") == [(">=", "4.13.0"), ("<", "7.2.0")]
    assert C.parse_range(">= v13.0.0") == [(">=", "13.0.0")]
    assert C.parse_range("whatever") is None and C.parse_range("") is None and C.parse_range(None) is None


def test_each_reason():
    r = reasons(adv("GHSA-aaaa-bbbb-cccc", "critical", "npm", "foo", "< 1.2.0", "1.2.0"),
                adv("GHSA-dddd-eeee-ffff", "high", "pip", "bar", ">= 1.0.0, < 3.0.0", "3.0.0"),
                adv("GHSA-gggg-hhhh-iiii", "high", "npm", "nope", "< 1.2.0", "1.2.0"),
                adv("GHSA-jjjj-kkkk-llll", "high", "maven", "com.x:y", "< 1.2.0"),
                adv("GHSA-mmmm-nnnn-oooo", "critical", "npm", "foo", "garbage"))
    assert r == {"GHSA-aaaa-bbbb-cccc": "covered", "GHSA-dddd-eeee-ffff": "id_not_on_record",
                 "GHSA-gggg-hhhh-iiii": "package_not_in_file", "GHSA-jjjj-kkkk-llll": "ecosystem_not_supported",
                 "GHSA-mmmm-nnnn-oooo": "range_unparseable"}


def test_low_and_medium_and_withdrawn_are_skipped():
    assert reasons(adv("GHSA-aaaa-bbbb-cccc", "medium", "npm", "foo", "< 1")) == {}
    w = adv("GHSA-aaaa-bbbb-cccc", "high", "npm", "foo", "< 1")
    w["withdrawn"] = True
    assert C.classify([w], PKGS) == []


def test_rules_mismatch_when_patched_inside_range():
    # patched 1.0.0 is still inside ">= 0.1.0, <= 2.0.0": the advisory contradicts itself. Presence is
    # still reported on its own; the rules disagreement is a separate field.
    rows = C.classify([adv("GHSA-aaaa-bbbb-cccc", "high", "npm", "foo", ">= 0.1.0, <= 2.0.0", "1.0.0")], PKGS)
    assert (rows[0]["reason"], rows[0]["rules"]) == ("covered", "rules_mismatch")


def test_summary_counts_missing_and_changes_nothing():
    advs = [adv("GHSA-aaaa-bbbb-cccc", "critical", "npm", "foo", "< 1.2.0", "1.2.0"),
            adv("GHSA-gggg-hhhh-iiii", "high", "npm", "nope", "< 1.2.0", "1.2.0")]
    before = repr(PKGS)
    s = C.summarize(advs, C.classify(advs, PKGS), PKGS)
    assert (s["critical_high_advisories"], s["advisories_covered"], s["advisories_missing"]) == (2, 1, 1)
    assert s["missing_ids"] == ["GHSA-gggg-hhhh-iiii"] and repr(PKGS) == before
