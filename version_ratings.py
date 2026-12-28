"""version_ratings.py -- a rating for each release of a package.

A rating is read from a listing's public text. Release code is not read. So a per-version rating
is the listing's rating plus what public advisories say about that exact release, and nothing
more. Each release gets a standing (STANDINGS):

  reported_compromised   a public advisory of the compromised-package kind names this version
  reported_vulnerable    a vulnerability advisory affects this version
  unclear                an advisory covers the whole package without naming this version, or
                         could not be evaluated for it
  no_report              no advisory we read names it. That is not a finding that it is safe.

Rules:

  * Only reported_compromised changes the tier shown for a version (CRITICAL). A vulnerability
    is a dated, attributed fact and leaves the listing's tier alone. unclear shows no tier.
  * A withdrawn advisory names nothing.
  * A claim against the whole package outranks a vulnerability hit on one version: that version
    is unclear, never shown at the listing's tier.
  * An open-ended range ("from 1.0.16 on") in a compromised-package advisory speaks for the
    releases that existed when it was published. A release made after that date is unclear
    (published_after_advisory): the advisory could not have looked at it.
  * An advisory filed as embedded harmful code (CWE-506) without a compromised-package id is
    not read as an ordinary vulnerability: the version is unclear.
  * Every unclear entry carries the advisory that made it so.
  * The claim is the advisory's, carried with its id and date. It is never ours.

Pure functions: no network, no DB, no file, no app import. The advisory rules themselves live in
version_status.py and are reused here, not repeated. The records built here are written by
tools/evidence/version_ratings_refresh.py and read back by app/version_ratings_store.py.
Nothing is shown anywhere unless VERSION_RATINGS=1 (enabled()); the callers that read the data
file gate on it.
"""
from __future__ import annotations

import os
import re
from typing import Any, Iterable, Mapping, Optional, Sequence

import version_status as VS

ENV_SWITCH = "VERSION_RATINGS"
SCHEMA = "version_ratings/1"

REPORTED_COMPROMISED = "reported_compromised"
REPORTED_VULNERABLE = "reported_vulnerable"
UNCLEAR = "unclear"
NO_REPORT = "no_report"
STANDINGS = (REPORTED_COMPROMISED, REPORTED_VULNERABLE, UNCLEAR, NO_REPORT)

COMPROMISED_TIER = "CRITICAL"
KEEP_NEWEST = 30
KEEP_VULNERABLE = 30      # older releases a vulnerability advisory covers, beyond the newest kept
NO_REPORT_NOTE = "No public advisory we read names this version. That is not a finding that it is safe."
ADVISORY_URL = "https://osv.dev/vulnerability/"

AFTER_ADVISORY = "published_after_advisory"
NO_MAL_ID = "malware_advisory_without_mal_id"
EMBEDDED_CODE_CWE = "CWE-506"

# Always used with fullmatch: "$" would let a trailing newline through.
_SAFE_VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+_-]{0,40}")
_SAFE_ID = re.compile(r"[A-Za-z0-9-]{4,40}")
_SAFE_REASON = re.compile(r"[a-z_]{3,40}")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_KINDS = (VS.MALICIOUS, VS.VULNERABILITY)
_UNSETTLED = ("whole_package_claim", "cannot_tell")


def enabled() -> bool:
    """Per-version ratings are shown only when VERSION_RATINGS=1."""
    return os.getenv(ENV_SWITCH, "0").strip() == "1"


def advisory_url(advisory_id: str) -> Optional[str]:
    """The public page of an advisory, or None for an id that is not safe to put in a link."""
    if isinstance(advisory_id, str) and _SAFE_ID.fullmatch(advisory_id):
        return ADVISORY_URL + advisory_id
    return None


def _date(value: Any) -> Optional[str]:
    text = value[:10] if isinstance(value, str) else ""
    return text if _DATE.fullmatch(text) else None


def _refs(advisories: Iterable[Mapping], ids: Optional[Iterable[Any]] = None) -> list:
    """Advisories as {"id","kind","published"}: compromised-package records first, then by id."""
    wanted = None if ids is None else set(ids)
    out: dict = {}
    for adv in advisories:
        aid = adv.get("id")
        if not isinstance(aid, str) or not _SAFE_ID.fullmatch(aid) or (wanted is not None and aid not in wanted):
            continue
        kind = adv.get("kind") if adv.get("kind") in _KINDS else VS.advisory_kind(adv)
        out.setdefault(aid, {"id": aid, "kind": kind, "published": _date(adv.get("published"))})
    return sorted(out.values(), key=lambda r: (r["kind"] != VS.MALICIOUS, r["id"]))


def _unsettled(check: Mapping, advisories: Sequence[Mapping]) -> tuple:
    """(reason, advisory refs) for a check_version answer that is neither a hit nor a clean read."""
    reason = check.get("reason") or check["answer"]
    if check["whole_package_advisories"]:
        return reason, _refs(check["whole_package_advisories"])
    if check.get("first_release_advisories"):
        return reason, _refs(check["first_release_advisories"])
    return reason, _refs(advisories, check["could_not_evaluate"])


def _cwes(advisory: Mapping) -> set:
    """The weakness ids an advisory files itself under (GitHub: database_specific.cwe_ids)."""
    found: list = []
    specific = advisory.get("database_specific")
    if isinstance(specific, Mapping) and isinstance(specific.get("cwe_ids"), list):
        found += specific["cwe_ids"]
    for affected in advisory.get("affected") or []:
        specific = affected.get("database_specific") if isinstance(affected, Mapping) else None
        for cwe in (specific.get("cwes") if isinstance(specific, Mapping) else None) or []:
            found.append(cwe.get("cweId") if isinstance(cwe, Mapping) else cwe)
    return {c.strip().upper() for c in found if isinstance(c, str)}


def _embedded_code_without_id(advisory: Mapping) -> bool:
    """Filed as embedded harmful code, yet without a compromised-package id or alias."""
    return VS.advisory_kind(advisory) != VS.MALICIOUS and EMBEDDED_CODE_CWE in _cwes(advisory)


def _after_advisory(advisory: Mapping, ecosystem: str, package: str, version: str, released: Optional[str]) -> bool:
    """The advisory covers this release only by an open-ended range, and the release was made
    after the advisory was published. False when either date is not known."""
    told = _date(advisory.get("published"))
    if not released or not told or released <= told:
        return False
    return VS.open_range_only(advisory, ecosystem, package, version)


def _read(ecosystem: str, package: str, version: str, advisories: Sequence[Mapping],
          ever: Optional[list], released: Optional[str] = None, facts: Optional[Mapping] = None) -> tuple:
    """(standing, reason, advisory refs) for one version. released is its publication date."""
    check = VS.check_version(ecosystem, package, version, advisories, ever, facts=facts)
    answer = check["answer"]
    if answer == "named":
        asked = check["version"]
        named = [a for a in advisories if VS.affects(a, ecosystem, package, asked) is True]
        mal = [a for a in named if VS.advisory_kind(a) == VS.MALICIOUS]
        late = [a for a in mal if _after_advisory(a, ecosystem, package, asked, released)]
        firm = [a for a in mal if not any(a is other for other in late)]
        flaws = [a for a in named if VS.advisory_kind(a) != VS.MALICIOUS]
        if firm:
            return REPORTED_COMPROMISED, None, _refs(firm + flaws)
        if late:
            return UNCLEAR, AFTER_ADVISORY, _refs(late + flaws)
        # A vulnerability names it. If the compromised-package records, read alone, leave it
        # unsettled, that doubt stands: the version is not shown at the listing's tier.
        mal = [a for a in advisories if VS.advisory_kind(a) == VS.MALICIOUS]
        alone = VS.check_version(ecosystem, package, version, mal, ever, facts=facts) if mal else None
        if alone is not None and alone["answer"] in _UNSETTLED:
            reason, refs = _unsettled(alone, mal)
            return UNCLEAR, reason, _refs(refs + check["advisories"])
        if any(_embedded_code_without_id(a) for a in flaws):
            return UNCLEAR, NO_MAL_ID, _refs(flaws)
        return REPORTED_VULNERABLE, None, _refs(flaws)
    if answer in _UNSETTLED:
        return (UNCLEAR, *_unsettled(check, advisories))
    if answer == "not_named":
        return NO_REPORT, None, []
    if answer == "no_such_version":
        return UNCLEAR, answer, []
    # not_a_version: a string with no order in its ecosystem. It can still be named by spelling,
    # or covered by a whole-package claim; a range cannot be evaluated for it.
    live = [a for a in advisories if not a.get("withdrawn")]
    hits = [(a, VS.affects(a, ecosystem, package, version)) for a in live]
    named = [a for a, hit in hits if hit is True]
    if any(VS.advisory_kind(a) == VS.MALICIOUS for a in named):
        return REPORTED_COMPROMISED, None, _refs(named)
    whole = [a for a, hit in hits if hit == VS.WHOLE_PACKAGE]
    if whole:
        return UNCLEAR, "whole_package_claim", _refs(whole + named)
    unsure = [a for a, hit in hits if hit is None]
    if any(VS.advisory_kind(a) == VS.MALICIOUS for a in unsure) or (unsure and not named):
        return UNCLEAR, "cannot_tell", _refs(unsure + named)
    if any(_embedded_code_without_id(a) for a in named):
        return UNCLEAR, NO_MAL_ID, _refs(named)
    if named:
        return REPORTED_VULNERABLE, None, _refs(named)
    return NO_REPORT, None, []


def _entry(ecosystem: str, package: str, version: Any, published: Any, installable: Any,
           advisories: list, ever: Optional[list], facts: Optional[Mapping] = None) -> dict:
    version = version.strip() if isinstance(version, str) else ""
    released = _date(published)
    standing, reason, refs = _read(ecosystem, package, version, advisories, ever, released, facts)
    return {"version": version, "published": released, "installable": bool(installable),
            "standing": standing, "reason": reason if standing == UNCLEAR else None, "advisories": refs}


def version_record(ecosystem: str, package: str, version: str, *, published: Optional[str],
                   installable: bool, advisories: Sequence[Mapping],
                   ever_published: Optional[Iterable[str]]) -> dict:
    """One entry of a package record's "versions": the standing of one release.

    advisories are OSV records (any package; only the ones for this package count).
    ever_published is every version the registry remembers, or None when that is not known.
    A version the registry never published reads unclear (no_such_version) with no advisory: it
    is an answer to a question, and never part of a package record."""
    ever = None if ever_published is None else [v for v in ever_published if isinstance(v, str)]
    return _entry(ecosystem, package, version, published, installable, list(advisories or []), ever)


def _newest_first(ecosystem: str, entries: Iterable[dict]) -> list:
    """Versions that parse in their ecosystem's order, newest first. One that does not parse goes
    in by its published date, and last when it has none."""
    known, rest = [], []
    for entry in entries:
        key = VS.parse_version(ecosystem, entry["version"])
        (known if key is not None else rest).append((key, entry))
    ordered = [e for _, e in sorted(known, key=lambda pair: pair[0], reverse=True)]
    undated = sorted((e for _, e in rest if not e["published"]), key=lambda e: e["version"], reverse=True)
    for entry in sorted((e for _, e in rest if e["published"]), key=lambda e: (e["published"], e["version"])):
        at = next((i for i, other in enumerate(ordered)
                   if other["published"] and other["published"] <= entry["published"]), len(ordered))
        ordered.insert(at, entry)
    return ordered + undated


def _named_elsewhere(advisories: Iterable[Mapping]) -> list:
    """Every version any live advisory spells out, for any package. The caller keeps the ones a
    record names for its own package: a registry forgets a release once it is deleted."""
    out: dict = {}
    for adv in advisories:
        if adv.get("withdrawn"):
            continue
        for affected in adv.get("affected") or []:
            for v in (affected.get("versions") or []) if isinstance(affected, Mapping) else []:
                if isinstance(v, str) and v.strip():
                    out.setdefault(v.strip())
    return list(out)


def package_record(ecosystem: str, package: str, *, current: Optional[str], registry_removed: bool,
                   releases: Iterable[Mapping], advisories: Sequence[Mapping],
                   keep_newest: int = KEEP_NEWEST) -> dict:
    """The record of one package: {"current", "registry_removed", "versions", "left_out"}.

    releases are {"version", "published", "installable"} as the registry reports them. "versions"
    (newest first) keeps every release reported as compromised or left unclear, the newest
    keep_newest of all, and the current release wherever it falls. A vulnerability range can cover
    hundreds of old releases, so beyond the newest and the current one only the newest
    KEEP_VULNERABLE of those are kept; "vulnerable_not_listed" counts the rest. A version an advisory names that the registry
    no longer lists is kept too, as not installable, spelled as the registry would spell it.
    "left_out" lists release strings too long or too odd to show safely (a PyPI epoch, "1!2.0").
    One reported as compromised stays, and sound() then refuses the record, so such a release is
    never silently dropped."""
    advisories = list(advisories or [])
    seen: dict = {}
    for rel in releases or []:
        v = rel.get("version") if isinstance(rel, Mapping) else None
        if isinstance(v, str) and v.strip():
            seen.setdefault(v.strip(), rel)
    ever = list(seen)
    facts = VS.package_facts(ecosystem, package, ever, advisories)        # once, not once per release
    entries = [_entry(ecosystem, package, v, rel.get("published"), rel.get("installable"), advisories, ever, facts)
               for v, rel in seen.items()]
    known = {VS.version_key(ecosystem, v) for v in ever}
    for named in _named_elsewhere(advisories):
        v = VS.canonical(ecosystem, named)
        if not v or VS.version_key(ecosystem, v) in known:
            continue
        entry = version_record(ecosystem, package, v, published=None, installable=False,
                               advisories=advisories, ever_published=None)
        if entry["standing"] in (REPORTED_COMPROMISED, REPORTED_VULNERABLE):
            entries.append(entry)
            known.add(VS.version_key(ecosystem, v))
    keep = max(int(keep_newest), 0)
    current = current.strip() if isinstance(current, str) and current.strip() else None
    current_key = VS.version_key(ecosystem, current) if current else None
    versions, left_out = [], []
    shown = flaws = flaws_not_listed = 0
    for entry in _newest_first(ecosystem, entries):
        if (not _SAFE_VERSION.fullmatch(entry["version"])
                and entry["standing"] != REPORTED_COMPROMISED):
            left_out.append(entry["version"])
            continue
        shown += 1
        is_current = current_key is not None and VS.version_key(ecosystem, entry["version"]) == current_key
        if shown <= keep or is_current or entry["standing"] in (REPORTED_COMPROMISED, UNCLEAR):
            versions.append(entry)
        elif entry["standing"] == REPORTED_VULNERABLE and flaws < KEEP_VULNERABLE:
            flaws += 1
            versions.append(entry)
        elif entry["standing"] == REPORTED_VULNERABLE:
            flaws_not_listed += 1
    return {"current": current, "registry_removed": bool(registry_removed), "versions": versions,
            "left_out": sorted(left_out), "vulnerable_not_listed": flaws_not_listed}


def version_tier(standing: str, listing_tier: Optional[str]) -> Optional[str]:
    """The tier to show for one version: CRITICAL when reported compromised, none when unclear,
    else the listing's own tier."""
    if standing == REPORTED_COMPROMISED:
        return COMPROMISED_TIER
    if standing in (REPORTED_VULNERABLE, NO_REPORT):
        return listing_tier
    return None


def find(record: Mapping, ecosystem: str, version_text: str) -> Optional[dict]:
    """The entry for a version a person typed ("v1.2.3", "1.2.3 ", "=1.2.3"), or None when the
    record does not hold it or the text is not one version (a range, a tag, a typo)."""
    if not isinstance(version_text, str) or not isinstance(record, Mapping):
        return None
    versions = [e for e in record.get("versions") or []
                if isinstance(e, Mapping) and isinstance(e.get("version"), str)]
    typed = version_text.strip()
    if not _SAFE_VERSION.fullmatch(typed.lstrip("=")):
        return None
    for entry in versions:                                   # as spelled, orderable or not
        if entry["version"] == typed:
            return dict(entry)
    asked = VS.clean_query(ecosystem, re.sub(r"^(?:==?)?\s*[vV]?(?=\d)", "", typed))
    if asked is None:
        return None
    for entry in versions:
        if VS.same_version(ecosystem, asked, entry["version"]):
            return dict(entry)
    return None


def _sound_advisory(ref: Any) -> bool:
    return (isinstance(ref, dict) and isinstance(ref.get("id"), str) and bool(_SAFE_ID.fullmatch(ref["id"]))
            and ref.get("kind") in _KINDS and "published" in ref
            and (ref["published"] is None or (isinstance(ref["published"], str)
                                              and bool(_DATE.fullmatch(ref["published"])))))


def _sound_entry(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    version, standing, refs = entry["version"], entry["standing"], entry["advisories"]
    published, reason = entry["published"], entry["reason"]
    if not (isinstance(version, str) and _SAFE_VERSION.fullmatch(version)):
        return False
    if not (published is None or (isinstance(published, str) and _DATE.fullmatch(published))):
        return False
    if not isinstance(entry["installable"], bool) or not isinstance(standing, str) or standing not in STANDINGS:
        return False
    if not isinstance(refs, list) or not all(_sound_advisory(r) for r in refs):
        return False
    if standing == UNCLEAR:
        if not (isinstance(reason, str) and _SAFE_REASON.fullmatch(reason)) or not refs:
            return False                                    # unclear always says because of what
    elif reason is not None:
        return False
    kinds = [r["kind"] for r in refs]
    if standing == REPORTED_COMPROMISED:
        return VS.MALICIOUS in kinds
    if standing == REPORTED_VULNERABLE:
        return bool(kinds) and VS.MALICIOUS not in kinds
    return standing == UNCLEAR or not kinds                 # no_report carries no advisory


def sound(record: dict) -> bool:
    """A strict check of one package record's shape. A record that fails is not shown at all.
    "checked" (YYYY-MM-DD) and "left_out" (a list of strings) are optional, and checked when there."""
    try:
        if not isinstance(record, dict) or not isinstance(record["registry_removed"], bool):
            return False
        current, versions = record["current"], record["versions"]
        if not (current is None or (isinstance(current, str) and _SAFE_VERSION.fullmatch(current))):
            return False
        if "checked" in record and not (isinstance(record["checked"], str) and _DATE.fullmatch(record["checked"])):
            return False
        if "left_out" in record and not (isinstance(record["left_out"], list)
                                         and all(isinstance(v, str) for v in record["left_out"])):
            return False
        if not isinstance(versions, list) or not versions or not all(_sound_entry(e) for e in versions):
            return False
        return len({e["version"] for e in versions}) == len(versions)
    except (KeyError, TypeError):
        return False
