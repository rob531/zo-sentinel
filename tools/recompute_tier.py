"""recompute_tier.py -- recompute a published risk tier from its published axis labels.

What it does: reads rating records (the axis labels and the few stated facts a rating page shows),
applies the published rule in plain code with no imports beyond the standard library, and writes a
dated JSON report saying, per record, which tier the rule gives and every step that moved it. If a
record also carries the tier that was served, the report says whether the two are the same.

The rule it re-states (read from served_tier.py, trust_gating_override.py, rating_evidence.py and
the one "unrated" line in app/rating_view.py; nothing here changes them):

  1. Start from the overall_risk label. Only LOW, MEDIUM, HIGH or CRITICAL (any letter case, no
     surrounding spaces) is a tier. Anything else gives no tier.
  2. Publisher cap: when the publisher is on the verified list, or the maintainer_trust label is
     ESTABLISHED or VERIFIED, and the listing is not flagged as a possible impersonation, a tier
     above MEDIUM is shown as MEDIUM.
  3. Named report: when a published report names the listing, it is shown as CRITICAL. This
     outranks step 2, and it needs no overall_risk label: the rating then comes from the report.
  4. Unrated bar (only when that display is switched on): when fewer than 60% of the axes that
     apply could be checked, a LOW or MEDIUM tier is replaced by UNRATED, unless the listing is
     flagged as a possible impersonation, or an advisory or threat record is on file for it. A HIGH
     or CRITICAL tier is a warning and is never replaced, and neither is a tier that step 2 capped
     down from one. (The site also keeps the tier of a listing its rating judge has ruled on, and of
     one that says of itself it is built to be vulnerable; state those here as an on-file record.)

What it does not do: it does not re-read a listing or re-run any model. The axis labels are
taken as given. Whether a publisher is on the verified list, whether a report names the listing
and whether an advisory matches are facts stated in the record, not looked up here. Listings whose
labels are withheld from the public page are outside this program.

Implements final-form findings T-054 (rule half recomputes offline, with test vectors),
T-003 (a grade an outsider can recompute), T-006 (the rating as one re-computable reading of a
record) and T-022 (only the published method sets a grade).

REPORT-ONLY. It reads a file and writes a file. It opens no database and no network connection,
and it imports nothing from the app or from the scoring code, so it cannot change or feed a rating.

Run:
    python tools/recompute_tier.py --in records.json --out report.json [--unrated-display on|off]
    python tools/recompute_tier.py --vectors vectors.json      # record -> tier test vectors

Record shape (a JSON list of these, or one per line):
    {"id": "...",
     "labels": {"overall_risk": "HIGH", "maintainer_trust": "UNKNOWN_AUTHOR", "auth_strength": ...},
     "facts": {"verified_publisher": false, "impersonation_flag": false, "named_report": false,
               "confirmed_critical_advisory": false,
               "axes_checked": 4, "axes_that_apply": 6},
     "unrated_display": true,            # optional; overrides --unrated-display
     "served_tier": "HIGH"}              # optional; compared when present
Instead of axes_checked / axes_that_apply, facts may give what they are counted from:
    "kind": "open" | "gated" | "package" | "unconfirmed", "has_description": true,
    "own_checks": ["auth_strength"], "no_reply": []

Undo: delete this file and tests/test_recompute_tier.py; nothing else refers to it.
"""
from __future__ import annotations

import argparse
import datetime
import itertools
import json
import sys

RULE_READ_ON = "2026-12-23"   # the date the rule files named above were read
TIERS = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
ORDER = {t: i for i, t in enumerate(TIERS)}
CAP_TIER = "MEDIUM"
REPORTED_TIER = "CRITICAL"
UNRATED = "UNRATED"
MIN_SHARE_CHECKED = 0.60
WITHHOLDABLE = ("LOW", "MEDIUM")
CAPPING_MAINTAINER_LABELS = ("ESTABLISHED", "VERIFIED")

# The label that means "cannot tell", per rated axis.
NO_ANSWER = {
    "auth_strength": "UNKNOWN",
    "capability_breadth": "UNKNOWN",
    "data_sensitivity": "UNKNOWN",
    "network_egress": "UNKNOWN",
    "maintainer_trust": "UNKNOWN_AUTHOR",
    "exploit_surface": "UNKNOWN",
}
KINDS = ("open", "gated", "package", "unconfirmed")
NOT_APPLICABLE = {"package": ("auth_strength",)}

RECOMPUTED, INCOMPLETE = "recomputed", "incomplete"
SAME, DIFFERENT, NOT_COMPARED = "same", "different", "not_compared"
_BOOL_FACTS = ("verified_publisher", "impersonation_flag", "named_report", "confirmed_critical_advisory",
               "advisory_or_threat_record")
_RECORD_KEYS = ("id", "labels", "facts", "unrated_display", "served_tier")
_FACT_KEYS = _BOOL_FACTS + ("axes_checked", "axes_that_apply", "kind", "has_description", "own_checks", "no_reply")
_REPEATED_KEY = "a JSON object in this record repeats a key"


def _no_repeats(pairs):
    """json hook: an object that repeats a key is not read as its last value; it is marked unreadable."""
    d = dict(pairs)
    if len(d) != len(pairs) or _REPEATED_KEY in d.values():
        return _REPEATED_KEY
    return d


def _known(obj: dict, allowed: tuple, where: str) -> None:
    """A misspelt key must not be read as "not stated"."""
    extra = sorted(str(k) for k in obj if k not in allowed)
    if extra:
        raise _Bad(f"{where} key {extra[0]!r} is not a known key")


class _Bad(Exception):
    """The record cannot be read as a rating record."""


def _flag(facts: dict, key: str) -> bool:
    v = facts.get(key, False)
    if not isinstance(v, bool):
        raise _Bad(f"facts.{key} must be true or false")
    return v


def axes_checked(labels: dict, facts: dict) -> tuple:
    """(checked, that_apply) for the unrated bar: stated in the record, or counted from its parts."""
    if "axes_checked" in facts or "axes_that_apply" in facts:
        n, of = facts.get("axes_checked"), facts.get("axes_that_apply")
        ok = all(isinstance(x, int) and not isinstance(x, bool) for x in (n, of))
        if not ok or of <= 0 or not 0 <= n <= of:
            raise _Bad("facts.axes_checked and facts.axes_that_apply must be whole numbers, 0 <= checked <= apply, apply > 0")
        return n, of
    kind = facts.get("kind")
    if kind not in KINDS:
        raise _Bad("the unrated bar needs facts.axes_checked and facts.axes_that_apply, or facts.kind")
    readable = facts.get("has_description")
    if not isinstance(readable, bool):
        raise _Bad("facts.has_description must be true or false")
    lists = []
    for key in ("own_checks", "no_reply"):
        v = facts.get(key, [])
        if not isinstance(v, list) or any(a not in NO_ANSWER for a in v):
            raise _Bad(f"facts.{key} must be a list of axis names")
        lists.append(set(v))
    own = lists[0]
    skip = NOT_APPLICABLE.get(kind, ())
    n = of = 0
    for axis, blank in NO_ANSWER.items():
        if axis in skip:
            continue
        of += 1
        answered = (str(labels.get(axis) or "").strip().upper() or blank) != blank
        if axis in own or (answered and readable):
            n += 1
    return n, of


def recompute(record, unrated_display: bool = False) -> dict:
    """One record -> {"status", "tier", "steps", ...}. Never raises on bad input: a record that
    cannot be read comes back as "incomplete" with no tier."""
    out = {"id": None, "status": INCOMPLETE, "tier": None, "steps": [], "comparison": NOT_COMPARED}
    try:
        if record == _REPEATED_KEY:
            raise _Bad(_REPEATED_KEY)
        if not isinstance(record, dict):
            raise _Bad("the record is not a JSON object")
        _known(record, _RECORD_KEYS, "record")
        out["id"] = record.get("id") if isinstance(record.get("id"), (str, int)) else None
        labels = record.get("labels")
        if _REPEATED_KEY in (labels, record.get("facts")):
            raise _Bad(_REPEATED_KEY)
        if not isinstance(labels, dict):
            raise _Bad("the record has no labels object")
        facts = record.get("facts", {})
        if not isinstance(facts, dict):
            raise _Bad("facts is not a JSON object")
        _known(facts, _FACT_KEYS, "facts")
        if "unrated_display" in record:
            unrated_display = record["unrated_display"]
            if not isinstance(unrated_display, bool):
                raise _Bad("unrated_display must be true or false")
        verified, squat, report, fault, on_file = (_flag(facts, k) for k in _BOOL_FACTS)
        steps = out["steps"]

        # 1. the overall label
        raw = labels.get("overall_risk")
        tier = raw.upper() if isinstance(raw, str) and raw.upper() in ORDER else None
        if tier is None:
            steps.append("overall_risk label is missing or is not one of LOW, MEDIUM, HIGH, CRITICAL: no tier")
            if report:
                steps.append(f"a published report names this listing: shown as {REPORTED_TIER}")
                tier = REPORTED_TIER
        else:
            steps.append(f"overall_risk label read as {tier}")
            first = tier
            # 2. publisher cap
            maint = labels.get("maintainer_trust")
            maint = maint.upper() if isinstance(maint, str) else ""
            basis = None
            if not squat:
                if verified:
                    basis = "publisher is on the verified list"
                elif maint in CAPPING_MAINTAINER_LABELS:
                    basis = f"maintainer_trust label is {maint}"
            elif verified or maint in CAPPING_MAINTAINER_LABELS:
                steps.append("possible-impersonation flag is set: publisher cap not applied")
            if basis and ORDER[tier] > ORDER[CAP_TIER]:
                steps.append(f"publisher cap ({basis}): {tier} shown as {CAP_TIER}")
                tier = CAP_TIER
            # 3. named report
            if report:
                steps.append(f"a published report names this listing: shown as {REPORTED_TIER}")
                tier = REPORTED_TIER
            # 4. unrated bar
            if unrated_display:
                n, of = axes_checked(labels, facts)
                if n / of >= MIN_SHARE_CHECKED:
                    steps.append(f"{n} of {of} axes that apply could be checked: tier kept")
                elif tier not in WITHHOLDABLE or first not in WITHHOLDABLE:
                    steps.append(f"{n} of {of} axes could be checked, but a {first} estimate is a warning and is never withheld: tier kept")
                elif report:
                    steps.append(f"{n} of {of} axes could be checked, but a report names the listing: tier kept")
                elif squat:
                    steps.append(f"{n} of {of} axes could be checked, but the possible-impersonation flag is set: tier kept")
                elif fault or on_file:
                    steps.append(f"{n} of {of} axes could be checked, but an advisory or threat record is on file: tier kept")
                else:
                    steps.append(f"{n} of {of} axes that apply could be checked (under 60%): shown as {UNRATED}")
                    tier = UNRATED
            else:
                steps.append("unrated display is off: the count of checked axes was not applied")
        out.update(status=RECOMPUTED, tier=tier)

        if "served_tier" in record:
            served = record["served_tier"]
            if served is not None and not isinstance(served, str):
                raise _Bad("served_tier must be text or null")
            out["served_tier"] = served
            out["comparison"] = SAME if served == tier else DIFFERENT
    except _Bad as e:
        out.update(status=INCOMPLETE, tier=None, comparison=NOT_COMPARED, reason=str(e))
    except Exception as e:  # noqa: BLE001 -- an unreadable record is reported, never given a tier
        out.update(status=INCOMPLETE, tier=None, comparison=NOT_COMPARED,
                   reason=f"could not read the record ({type(e).__name__})")
    return out


def read_records(text: str) -> tuple:
    """(records, unreadable_line_count). A JSON list, one JSON object, or one object per line."""
    try:
        data = json.loads(text, object_pairs_hook=_no_repeats)
        return (data if isinstance(data, list) else [data]), 0
    except (ValueError, RecursionError):
        pass
    records, bad = [], 0
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            records.append(json.loads(line, object_pairs_hook=_no_repeats))
        except (ValueError, RecursionError):
            records.append(None)   # kept, so it is counted and reported as incomplete
            bad += 1
    return records, bad


def build_report(records: list, unrated_display: bool, source: str, today: str) -> dict:
    results = [recompute(r, unrated_display) for r in records]

    def count(key, value):
        return sum(1 for r in results if r[key] == value)

    done, inc = count("status", RECOMPUTED), count("status", INCOMPLETE)
    same, diff, nc = count("comparison", SAME), count("comparison", DIFFERENT), count("comparison", NOT_COMPARED)
    if not results:
        summary = f"No records were read from {source} on {today}. Nothing was recomputed, so this says nothing about any rating."
    else:
        summary = (f"Read {len(results)} record(s) from {source} on {today}: {done} recomputed, {inc} could not be "
                   f"read (incomplete). Of the recomputed, {same} gave the same tier as the served one, {diff} gave a "
                   f"different one, {nc - inc} carried no served tier to compare.")
    return {
        "report": "recompute_tier",
        "generated_on": today,
        "rule_read_on": RULE_READ_ON,
        "source": source,
        "unrated_display_default": unrated_display,
        "summary": summary,
        "limits": ("This recomputes the rule only. The axis labels and the stated facts were taken as given: "
                   "no listing was re-read, no model was re-run, and no publisher list, report or advisory "
                   "was looked up. 'same' means the rule gives the served tier from these labels, nothing more."),
        "counts": {"records": len(results), "recomputed": done, "incomplete": inc,
                   "same": same, "different": diff, "not_compared": nc},
        "results": results,
    }


def vectors() -> list:
    """Record -> tier test vectors over a grid of label and fact combinations (unrated display on)."""
    out = []
    grid = itertools.product(TIERS + ("UNKNOWN", None), ("UNKNOWN_AUTHOR", "ESTABLISHED"),
                             (False, True), (False, True), (False, True), (False, True), ((2, 6), (4, 6)))
    for overall, maint, verified, squat, report, fault, (n, of) in grid:
        rec = {"labels": {"overall_risk": overall, "maintainer_trust": maint},
               "facts": {"verified_publisher": verified, "impersonation_flag": squat, "named_report": report,
                         "confirmed_critical_advisory": fault, "axes_checked": n, "axes_that_apply": of},
               "unrated_display": True}
        out.append({"record": rec, "tier": recompute(rec)["tier"]})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Recompute published risk tiers from published axis labels (report only).")
    ap.add_argument("--in", dest="src", help="records file: a JSON list, or one JSON object per line")
    ap.add_argument("--out", help="where to write the JSON report")
    ap.add_argument("--unrated-display", choices=("on", "off"), default="off",
                    help="apply the unrated bar to records that do not say (default: off)")
    ap.add_argument("--vectors", help="write record -> tier test vectors to this path and stop")
    ap.add_argument("--date", help="report date, YYYY-MM-DD (default: today, UTC)")
    a = ap.parse_args(argv)
    today = a.date or datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    if a.vectors:
        v = vectors()
        with open(a.vectors, "w", encoding="utf-8") as f:
            json.dump({"report": "recompute_tier_vectors", "generated_on": today, "rule_read_on": RULE_READ_ON,
                       "vectors": v}, f, indent=1)
        print(f"wrote {len(v)} vectors to {a.vectors}")
        return 0
    if not a.src or not a.out:
        ap.error("--in and --out are required (or use --vectors)")
    try:
        with open(a.src, encoding="utf-8") as f:
            records, _ = read_records(f.read())
    except (OSError, UnicodeDecodeError) as e:
        print(f"could not read {a.src}: {e}", file=sys.stderr)
        return 2
    rep = build_report(records, a.unrated_display == "on", a.src, today)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1)
    print(rep["summary"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
