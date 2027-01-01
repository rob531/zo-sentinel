"""One answer for a lookup that names a version: the listing's rating plus what advisories say.

Used by MCP `get_assessment(server_id, version=...)` and
`GET /versions/{server_id}?version=<exact release>`.

Rules:

* The rating is read from the public listing. Release code is not read. A version's answer is the
  listing's rating plus what public advisories say about that exact release.
* A claim about a release is the advisory's: it is given with the advisory id, its date and its
  link, never in our own voice.
* "No advisory names it" is never reassurance, and "we hold no record of it" is not a statement
  that the release is safe or that it does not exist: the file keeps recent releases and the
  releases named in the advisories we read.
* A release an advisory may concern, where that could not be settled, gets no rating and the
  answer `not_settled`; the advisory is cited so the reader can judge.
* A release that could not be installed when checked, and that no advisory names, gets no rating.
* What the registry showed is always given with the date it was checked.
* A listing whose rating is not shown (held back, unassessed, unrated) gets no tier here either;
  the standing and the advisories are still given.
* What the caller typed is echoed only after a strict character check.
* Nothing is looked up at request time. Off unless VERSION_RATINGS=1.
"""
from __future__ import annotations

import re
from typing import Any, Optional

import version_ratings as VR
import version_status as VS

from . import version_ratings_page as _page
from . import version_ratings_store as _store

ANSWERS = ("rated", "not_settled", "version_not_found", "not_a_version", "no_version_data")
NO_REPORT_NOTE = "That is not a finding that it is safe."
METHOD_NOTE = "We rate the listing and do not read each release's code."
MAX_VERSION_CHARS = 64
# Same characters as _SAFE_VERSION in app/compromised_versions.py, plus the leading "v" / "="
# people type, up to MAX_VERSION_CHARS in all. Always used with fullmatch.
_SAFE_REQUEST = re.compile(r"={0,2}[0-9A-Za-z][0-9A-Za-z.+_-]*")
# The same leading marks version_ratings.find reads past ("v1.2.3", "=1.2.3", "==1.2.3").
_LEAD = re.compile(r"\A={0,2}[vV]?(?=\d)")
_SAFE_ID = re.compile(r"[A-Za-z0-9-]{4,40}")
_REASON = re.compile(r"[a-z_]{3,40}")
_TIERS = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
# Never the advisory database's own word for the kind: it reads as our verdict.
_KINDS = {VS.MALICIOUS: "compromise_report", VS.VULNERABILITY: "vulnerability",
          VS.WHOLE_PACKAGE: "whole_package_claim"}
_SHOWN_ADVISORIES = 3


def enabled() -> bool:
    return VR.enabled()


def safe_request(version_text: Any) -> Optional[str]:
    """What the caller typed, trimmed, when it is short and made of version characters, else None."""
    if not isinstance(version_text, str):
        return None
    v = version_text.strip()
    if not v or len(v) > MAX_VERSION_CHARS or not _SAFE_REQUEST.fullmatch(v):
        return None
    return v


def _day(value: Any) -> Optional[str]:
    return _page.day(value)


def _listing_tier(view: dict) -> Optional[str]:
    """The listing's tier as the public page shows it; None when the page shows none."""
    if view.get("held_back") or view.get("status") != "scored":
        return None
    tier = view.get("tier")
    return tier if tier in _TIERS else None


def _advisories(entry: dict) -> list:
    out = []
    for a in entry.get("advisories") or []:
        if not isinstance(a, dict) or not isinstance(a.get("id"), str) or not _SAFE_ID.fullmatch(a["id"]):
            continue
        out.append({"id": a["id"], "kind": _KINDS.get(a.get("kind"), "advisory"),
                    "published": _day(a.get("published")),
                    "url": f"https://osv.dev/vulnerability/{a['id']}"})
    return out


def _cited(advisories: list, kind: Optional[str] = None) -> str:
    """'MAL-1 (published 2025-09-26, https://…)' for the first few, then how many more."""
    picked = [a for a in advisories if kind is None or a["kind"] == kind] or advisories
    parts = [f"{a['id']} ({'published ' + a['published'] + ', ' if a['published'] else ''}{a['url']})"
             for a in picked[:_SHOWN_ADVISORIES]]
    more = len(picked) - len(parts)
    listed = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    return listed + (f" and {more} more" if more > 0 else "")


def _what(rec: dict, version: str) -> str:
    return f"version {version} of the {rec['registry']} package {rec['package']}"


def _registry_line(rec: dict, entry: dict, is_current: bool) -> str:
    when = _page.checked_words(rec)
    if entry.get("installable") is False:
        return f"This version was not on {rec['registry']} when we checked {when}."
    return f"It was the current release when we checked {when}." if is_current else ""


def _listing_line(listing_tier: Optional[str], unchanged: bool) -> str:
    if listing_tier is None:
        return f"This listing has no published rating at present. {METHOD_NOTE}"
    tail = ", and applies to this version unchanged" if unchanged else ""
    return f"The rating {listing_tier} is for the listing as a whole{tail}. {METHOD_NOTE}"


def _found_text(rec: dict, entry: dict, advisories: list, tier: Optional[str],
                listing_tier: Optional[str], is_current: bool) -> str:
    what, standing = _what(rec, entry["version"]), entry["standing"]
    day = _day(rec.get("checked"))
    read = f"Advisories read on {day}." if day else "The date the advisories were read is not recorded."
    where = _registry_line(rec, entry, is_current)
    if standing == "reported_compromised":
        many = len([a for a in advisories if a["kind"] == "compromise_report"]) > 1
        shown = (f"Because of {'those advisories' if many else 'that advisory'} the rating for "
                 f"this version is {tier}." if tier else
                 "This listing has no published rating at present, so none is given for this version.")
        lines = [f"{what[0].upper()}{what[1:]} is reported as compromised in public "
                 f"{'advisories' if many else 'advisory'} {_cited(advisories, 'compromise_report')}.",
                 f"That is the {'advisories' if many else 'advisory'}'s report, not our own finding: "
                 "we do not read each release's code.", shown, where, read]
    elif standing == "reported_vulnerable":
        many = len(advisories) > 1
        lines = [f"Public {'advisories' if many else 'advisory'} {_cited(advisories)} "
                 f"{'report vulnerabilities' if many else 'reports a vulnerability'} affecting {what}.",
                 f"That is the {'advisories' if many else 'advisory'}'s report, not our own finding.",
                 _listing_line(listing_tier, unchanged=True), where, read]
    elif standing == "no_report" and _page.unrated(rec, entry):
        # Nothing to install: no rating, and the registry's state comes first, dated.
        first = (f"{what[0].upper()}{what[1:]} was no longer on {rec['registry']} when we checked "
                 f"{_page.checked_words(rec)}." if _page.gone(rec, entry) else "")
        lines = [first, _page.registry_note(rec) or "",
                 f"No public advisory we read names {'this version' if first else what}.",
                 NO_REPORT_NOTE,
                 "We give no rating for a release that could not be installed when we checked.",
                 METHOD_NOTE, read]
    elif standing == "no_report":
        lines = [f"No public advisory we read names {what}.", NO_REPORT_NOTE,
                 _listing_line(listing_tier, unchanged=False), where, read]
    else:
        # Not settled: the advisory's own reach, in one sentence, with the advisory cited.
        said = _page.standing_text("unclear", entry.get("reason"), cited=bool(advisories))
        if len(advisories) > 1:
            cite = f"The advisories are {_cited(advisories)}."
        else:
            cite = f"The advisory is {_cited(advisories)}." if advisories else ""
        lines = [f"About {what}: {said[0].lower()}{said[1:]}.", cite,
                 "We give no rating for this version. That is not a finding either way.",
                 where, read]
    return " ".join(x for x in lines if x)


def answer(view: dict, version_text: str) -> Optional[dict]:
    """What we can say about one named version of the package a listing links to. None when off.

    Always carries `requested_version` (None when it could not be echoed), `answer`, `text`,
    `listing_tier`. With a package record also `package`, `registry`, `checked`. With a matched
    release also `version`, `standing`, `reason`, `tier`, `installable`, `published`, `current`,
    `advisories`.
    """
    if not enabled():
        return None
    requested = safe_request(version_text)
    listing_tier = _listing_tier(view)
    out: dict[str, Any] = {"requested_version": requested, "answer": "not_a_version",
                           "listing_tier": listing_tier}
    not_one = ("That is not a single version number such as 1.2.3, so there is no version-specific "
               "answer. Ranges and tags such as \"latest\" are not looked up. Any rating shown is "
               "for the listing as a whole.")
    if requested is None:
        return {**out, "text": not_one}
    # The first package this server is listed under: the listing that was asked for, when it is one.
    rec = next((r for r in map(_store.for_url, _page.package_urls(view)) if r), None)
    if not rec:
        return {**out, "answer": "no_version_data",
                "text": ("We hold no per-version record for this listing. Any rating shown is for "
                         f"the listing as a whole and is not specific to version {requested}. "
                         f"{METHOD_NOTE}")}
    out.update(package=rec["package"], registry=rec["registry"], checked=_day(rec.get("checked")))
    eco = rec.get("ecosystem") or rec["registry"]
    entry = VR.find(rec, eco, requested)
    if entry is None:
        if VS.clean_query(eco, _LEAD.sub("", requested)) is None:
            return {**out, "text": not_one}
        return {**out, "answer": "version_not_found",
                "text": (f"We hold no record of {_what(rec, requested)}. Our file keeps recent "
                         "releases and the releases a public advisory we read reports as compromised, so "
                         "this says nothing about whether that release exists or whether it is "
                         "safe. Any rating shown is for the listing as a whole.")}
    advisories = _advisories(entry)
    standing = entry.get("standing")
    if standing != "no_report" and (standing not in VR.STANDINGS or not advisories):
        standing = "unclear"      # a report we cannot cite is not repeated
    reason = entry.get("reason") if standing == "unclear" else None
    reason = reason if isinstance(reason, str) and _REASON.fullmatch(reason) else None
    # A hidden listing rating stays hidden for every version, whatever the standing; and a
    # release nobody could install, which no advisory names, gets none.
    tier = VR.version_tier(standing, listing_tier) if listing_tier else None
    if tier not in _TIERS or (standing == "no_report" and _page.unrated(rec, entry)):
        tier = None
    is_current = bool(rec.get("current")) and entry["version"] == rec.get("current")
    shown = {**entry, "standing": standing, "reason": reason}
    out.update(
        answer="not_settled" if standing == "unclear" else "rated",
        version=entry["version"], standing=standing, reason=reason, tier=tier,
        installable=entry.get("installable") is True, published=_day(entry.get("published")),
        current=is_current, advisories=advisories,
        text=_found_text(rec, shown, advisories, tier, listing_tier, is_current))
    return out
