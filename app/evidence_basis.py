"""Evidence basis per axis label, and four kinds of "unknown". Pure functions, report-only.

What it does
    For one axis label it says what the label rests on, from a closed list:

        LISTING   read from the public listing text (whoever wrote that text)
        DECLARED  stated in a machine-readable field of the listing record
        OBSERVED  seen by our own passive check on a stated date
        VERIFIED  backed by a proof a third party checked (e.g. a registry's domain proof)
        NOT_SEEN  no answer is held

    and, where no answer is held, which of four different things that means:

        NOT_APPLICABLE     the axis does not apply to this kind of server
        NOT_YET_EXPECTED   the item has a published "expected from" date that is still ahead
        COULD_NOT_SEE      nothing to read, no clear reply, an out-of-date reading, or broken input
        LOOKED_AND_ABSENT  a readable listing was read and it does not state this

    A basis is not a quality mark: it says where a statement came from, not whether the server is
    good or bad. LOOKED_AND_ABSENT means "absent from what we read", never "the server lacks it".
    Anything this module cannot make sense of lands on NOT_SEEN / COULD_NOT_SEE, never on an answer.

Findings implemented
    P-088 (silence is not one thing; a declared weakness must not read worse than silence),
    P-089 (closed basis vocabulary beside each axis), P-098 (applicable / expected-from date;
    observed-absent vs could-not-observe), P-031, P-092, P-096 (no new axes: evidence lines sit
    under the existing six), T-051 (a summary never claims more than its weakest basis),
    T-079 (what a reading rests on is its own line, separate from the reading).

Report-only
    Since 2026-12-23 app/public_pages.py calls page_record, only when LABEL_BASIS=1 (off by default).
    It reads no database, no network, no clock (the caller passes
    `as_of`), and it does not change, feed or import any rating, tier or score. It returns plain
    dicts for a caller to print or store. It was written beside app/axis_evidence.py and
    rating_evidence.py and accepts the shapes they return, but does not import them.

Undo
    Delete this file and tests/test_evidence_basis.py; nothing else refers to it.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Iterable, Mapping, Optional

# ----------------------------------------------------------------------------- vocabulary
LISTING, DECLARED, OBSERVED, VERIFIED, NOT_SEEN = "LISTING", "DECLARED", "OBSERVED", "VERIFIED", "NOT_SEEN"
BASES = (NOT_SEEN, LISTING, DECLARED, OBSERVED, VERIFIED)
# Order used ONLY to pick the weakest basis for a summary line. LISTING and DECLARED are both
# written by or about the subject and are not ranked against each other beyond this tie-break.
_ORDER = {b: i for i, b in enumerate(BASES)}

NOT_APPLICABLE = "NOT_APPLICABLE"
NOT_YET_EXPECTED = "NOT_YET_EXPECTED"
COULD_NOT_SEE = "COULD_NOT_SEE"
LOOKED_AND_ABSENT = "LOOKED_AND_ABSENT"
UNKNOWN_REASONS = (NOT_APPLICABLE, NOT_YET_EXPECTED, COULD_NOT_SEE, LOOKED_AND_ABSENT)

ANSWERED, UNKNOWN = "ANSWERED", "UNKNOWN"

# The six rated axes and the label each uses for "cannot tell" (same markers as rating_evidence).
NO_ANSWER = {
    "auth_strength": "UNKNOWN",
    "capability_breadth": "UNKNOWN",
    "data_sensitivity": "UNKNOWN",
    "network_egress": "UNKNOWN",
    "maintainer_trust": "UNKNOWN_AUTHOR",
    "exploit_surface": "UNKNOWN",
}
AXES = tuple(NO_ANSWER)

# Where an answered label came from, as the caller knows it.
SRC_LISTING_TEXT = "listing_text"        # the model's reading of name / description
SRC_LISTING_FIELD = "listing_field"      # a machine-readable field in the listing record
SRC_OWN_CHECK = "own_check"              # our passive check (e.g. the unauthenticated handshake)
SRC_THIRD_PARTY = "third_party_proof"    # a proof someone other than the subject checked
_SOURCE_BASIS = {SRC_LISTING_TEXT: LISTING, SRC_LISTING_FIELD: DECLARED,
                 SRC_OWN_CHECK: OBSERVED, SRC_THIRD_PARTY: VERIFIED}

# Why rating_evidence.assess left an axis unchecked -> which kind of unknown that is.
_MISSING_REASON = {
    "not_stated": LOOKED_AND_ABSENT,     # a readable listing was read and does not say
    "no_description": COULD_NOT_SEE,     # nothing to read
    "no_reply": COULD_NOT_SEE,           # asked, no clear answer
}

# Opening words of the evidence strings app/axis_evidence.py attaches to a filled-in label.
# If those strings are reworded this falls back to the weakest basis (LISTING), never a stronger one.
_EVIDENCE_PREFIX = (
    ("Observed", SRC_OWN_CHECK),
    ("Publisher proved control of", SRC_THIRD_PARTY),
    ("From the listing's stated sign-in method", SRC_LISTING_FIELD),
)

BASIS_WORDS = {
    LISTING: "read from the public listing text",
    DECLARED: "stated in a field of the listing record",
    OBSERVED: "seen by our own passive check",
    VERIFIED: "backed by a proof a third party checked",
    NOT_SEEN: "not seen",
}
REASON_WORDS = {
    NOT_APPLICABLE: "does not apply to this kind of server",
    NOT_YET_EXPECTED: "not yet expected",
    COULD_NOT_SEE: "could not be seen",
    LOOKED_AND_ABSENT: "the listing we read does not state this",
}


# ----------------------------------------------------------------------------- small helpers
def _as_date(v: Any) -> Optional[date]:
    """A date from a date, datetime or 'YYYY-MM-DD...' string; None for anything else."""
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str):
        try:
            return date.fromisoformat(v.strip()[:10])
        except ValueError:
            return None
    return None


_LABEL_RE = re.compile(r"[A-Z][A-Z0-9_]{0,39}\Z")
_AXIS_RE = re.compile(r"[a-z0-9_]{1,60}\Z")


def _label(axis: str, label: Any) -> Optional[str]:
    """The committed label in upper case, or None when it is missing, the axis's no-answer mark,
    or not a plain label token (free text, markup, non-ASCII or over-long strings are not labels).

    "NONE" is a real label on two axes (no sign-in; no outbound traffic), so it is an answer."""
    if not isinstance(label, str):
        return None
    lab = label.strip().upper()
    if lab in ("UNKNOWN", "UNKNOWN_AUTHOR", "NULL") or lab == NO_ANSWER.get(axis):
        return None
    return lab if _LABEL_RE.match(lab) else None


def _hashable_str(v: Any) -> Optional[str]:
    return v if isinstance(v, str) else None


def source_from_evidence(evidence_text: Any) -> Optional[str]:
    """The source kind for one app/axis_evidence.py evidence string, or None if not recognised."""
    if not isinstance(evidence_text, str):
        return None
    t = evidence_text.strip()
    return next((src for prefix, src in _EVIDENCE_PREFIX if t.startswith(prefix)), None)


def _unknown(axis: str, reason: str, note: str, as_of: Optional[date]) -> dict:
    return {"axis": axis, "state": UNKNOWN, "label": None, "basis": NOT_SEEN,
            "unknown_reason": reason, "source_date": None,
            "as_of": as_of.isoformat() if as_of else None, "note": note,
            "wording": wording(axis, NOT_SEEN, reason, None, as_of, note)}


def wording(axis: str, basis: str, reason: Optional[str], source_date: Optional[date],
            as_of: Optional[date], note: str = "") -> str:
    """One dated sentence. States where a reading came from; makes no claim about the server."""
    when = f" (as of {as_of.isoformat()})" if as_of else " (date of reading not given)"
    if basis == NOT_SEEN:
        tail = f": {note}" if note else ""
        return f"{axis}: no answer held, {REASON_WORDS.get(reason, REASON_WORDS[COULD_NOT_SEE])}{tail}{when}."
    seen = f" on {source_date.isoformat()}" if source_date else ""
    tail = f" {note}" if note else ""
    return f"{axis}: label {BASIS_WORDS[basis]}{seen}{when}.{tail}"


# ----------------------------------------------------------------------------- one axis
def axis_record(axis: Any, label: Any, *, as_of: Any = None, source: Optional[str] = None,
                source_date: Any = None, max_age_days: Optional[int] = None,
                applies: bool = True, missing_reason: Optional[str] = None,
                expected_from: Any = None, channel_exists: bool = True) -> dict:
    """What one axis label rests on, or which kind of unknown it is.

    axis            one of AXES (anything else -> COULD_NOT_SEE).
    label           the label shown for the axis, after any fill-in.
    as_of           the date the caller is reporting for (no clock is read here).
    source          one of the SRC_* values; None means the model's reading of the listing text.
    source_date     when the reading / check / proof was made, if known.
    max_age_days    if given with source_date and as_of, an older reading is treated as not seen.
    applies         False when the axis does not apply to this kind of server.
    missing_reason  rating_evidence's reason for an unchecked axis (not_stated / no_description /
                    no_reply). When given, the axis is unknown even if a label string exists: the
                    label then rests on nothing readable.
    expected_from   date from which the item is expected; before it an unknown is NOT_YET_EXPECTED.
    channel_exists  False when there is no standard public place where this could be stated.
    """
    when = _as_date(as_of)
    if not isinstance(axis, str) or axis not in NO_ANSWER:
        shown = axis if isinstance(axis, str) and _AXIS_RE.match(axis) else "unrecognised axis"
        return _unknown(shown, COULD_NOT_SEE, "not one of the six rated axes", when)
    if applies is False:
        return _unknown(axis, NOT_APPLICABLE, "", when)

    lab = _label(axis, label)
    if lab is not None and missing_reason is None:
        if source is None:
            source = SRC_LISTING_TEXT
        basis = _SOURCE_BASIS.get(source) if isinstance(source, str) else None
        note = ""
        if basis is None:       # unrecognised source: claim the least, never the most
            basis, note = LISTING, "Source not recognised; treated as the weakest basis."
        seen = _as_date(source_date)
        if source_date is not None and seen is None:
            return _unknown(axis, COULD_NOT_SEE, "the date of the reading could not be read", when)
        if seen is not None and when is not None and seen > when:
            return _unknown(axis, COULD_NOT_SEE,
                            f"the reading is dated {seen.isoformat()}, after the report date", when)
        if max_age_days is not None and basis in (OBSERVED, VERIFIED):
            if (isinstance(max_age_days, bool) or not isinstance(max_age_days, int)
                    or max_age_days < 0):
                return _unknown(axis, COULD_NOT_SEE,
                                "the age limit given could not be read, so the reading's age "
                                "cannot be checked", when)
            if seen is None or when is None:
                return _unknown(axis, COULD_NOT_SEE,
                                "a reading exists but its date or the report date is missing, "
                                "so its age cannot be checked", when)
            if (when - seen).days > max_age_days or seen > when:
                return _unknown(axis, COULD_NOT_SEE,
                                f"our last reading is dated {seen.isoformat()}, outside the "
                                f"{max_age_days}-day window", when)
        return {"axis": axis, "state": ANSWERED, "label": lab, "basis": basis,
                "unknown_reason": None, "source_date": seen.isoformat() if seen else None,
                "as_of": when.isoformat() if when else None, "note": note,
                "wording": wording(axis, basis, None, seen, when, note)}

    # No usable answer. Order: not yet expected, then how hard we were able to look.
    exp = _as_date(expected_from)
    if expected_from is not None and exp is None:
        return _unknown(axis, COULD_NOT_SEE, "the expected-from date could not be read", when)
    if exp is not None:
        if when is None:
            return _unknown(axis, COULD_NOT_SEE,
                            "an expected-from date is set but the report date is missing", when)
        if when < exp:
            return _unknown(axis, NOT_YET_EXPECTED, f"expected from {exp.isoformat()}", when)
    if channel_exists is False:
        return _unknown(axis, COULD_NOT_SEE,
                        "there is no standard public place where this could be stated", when)
    missing_reason = _hashable_str(missing_reason)
    reason = _MISSING_REASON.get(missing_reason) if missing_reason is not None else None
    if reason == LOOKED_AND_ABSENT:
        return _unknown(axis, LOOKED_AND_ABSENT,
                        "this is about the listing text, not about the server itself", when)
    notes = {"no_description": "we hold no description to read",
             "no_reply": "its endpoint gave no clear answer when we checked"}
    return _unknown(axis, COULD_NOT_SEE,
                    notes.get(missing_reason, "what was read, and how, was not recorded"), when)


# ----------------------------------------------------------------------------- all six axes
def page_record(labels: Any, *, as_of: Any = None, evidence: Any = None, overlay_evidence: Any = None,
                source_dates: Any = None, expected_from: Any = None,
                max_age_days: Optional[int] = None) -> dict:
    """axis_record for each of the six axes, from the shapes the app already produces.

    labels            {axis: label}, after any fill-in.
    evidence          the dict rating_evidence.assess returns (uses "missing" and "not_applicable"),
                      or None. Without it an unanswered axis is COULD_NOT_SEE, because this module
                      then does not know whether anything was read.
    overlay_evidence  {axis: evidence string} from app/axis_evidence.overlay, or None.
    source_dates      {axis: date} of the check or proof, if known.
    expected_from     {axis: date} for items not yet expected.
    """
    labels = labels if isinstance(labels, Mapping) else {}
    ev = evidence if isinstance(evidence, Mapping) else {}
    missing = ev.get("missing") if isinstance(ev.get("missing"), Mapping) else {}
    skip = ev.get("not_applicable")
    skip = set(a for a in skip if isinstance(a, str)) if isinstance(skip, (list, tuple, set)) else set()
    over = overlay_evidence if isinstance(overlay_evidence, Mapping) else {}
    dates = source_dates if isinstance(source_dates, Mapping) else {}
    exp = expected_from if isinstance(expected_from, Mapping) else {}

    axes = {}
    for axis in AXES:
        source = None
        if axis in over:
            # An unrecognised evidence string yields "?" -> weakest basis with a note.
            source = source_from_evidence(over[axis]) or "?"
        axes[axis] = axis_record(
            axis, labels.get(axis), as_of=as_of, source=source, source_date=dates.get(axis),
            max_age_days=max_age_days, applies=axis not in skip,
            missing_reason=missing.get(axis), expected_from=exp.get(axis))
    return {"as_of": axes[AXES[0]]["as_of"], "axes": axes, "summary": summarise(axes.values()),
            "not_read": "This record covers the six axis labels only. It says where each label "
                        "came from; it does not say the server was tested, and an empty or short "
                        "list is not an all-clear."}


def _records(records: Any) -> list:
    """The mapping items of a list / tuple / other iterable; an empty list for anything else."""
    if isinstance(records, (str, bytes, Mapping)):
        return []
    try:
        return [r for r in records if isinstance(r, Mapping)]
    except TypeError:
        return []


def weakest_basis(records: Iterable[Mapping]) -> str:
    """The weakest basis among ANSWERED records; NOT_SEEN when none is answered."""
    held = [r.get("basis") for r in _records(records)
            if r.get("state") == ANSWERED and _hashable_str(r.get("basis")) in _ORDER]
    return min(held, key=_ORDER.get) if held else NOT_SEEN


def summarise(records: Iterable[Mapping]) -> dict:
    """Counts by basis and by kind of unknown, plus the weakest basis any answer rests on."""
    recs = _records(records)
    by_basis = {b: 0 for b in BASES}
    by_reason = {r: 0 for r in UNKNOWN_REASONS}
    for r in recs:
        basis = _hashable_str(r.get("basis"))
        if r.get("state") == ANSWERED and basis in _SOURCE_BASIS.values():
            by_basis[basis] += 1
        else:
            by_basis[NOT_SEEN] += 1
            reason = _hashable_str(r.get("unknown_reason"))
            by_reason[reason if reason in by_reason else COULD_NOT_SEE] += 1
    answered = len(recs) - by_basis[NOT_SEEN]
    weakest = weakest_basis(recs)
    if answered:
        line = (f"{answered} of {len(recs)} axis labels held; the weakest of them is "
                f"{BASIS_WORDS[weakest]}. {by_basis[NOT_SEEN]} not seen.")
    else:
        line = f"No axis label held ({len(recs)} looked at). This is not a finding about the server."
    return {"answered": answered, "of": len(recs), "by_basis": by_basis,
            "unknown_by_reason": by_reason, "weakest_basis": weakest, "line": line}
