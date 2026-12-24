"""Wrap one lookup answer in a dated, fixed-vocabulary envelope.

Since 2026-12-23 one helper here is in use: dated() gives the lookup answer (app/mcp_endpoint.py) and the
server page (app/public_pages.py) their as_of / valid_until pair. envelope() itself is still not called
by anything.

What it does
    envelope(answer, ...) is a pure function. It takes an answer the caller already built and returns
    a new dict around it with five things a reader, human or machine, needs in order not to over-read it:

      * as_of              when the thing was last looked at (UTC, ISO 8601);
      * valid_until        the date we re-check by. A promise about our attention, not about the subject;
      * basis              what the answer rests on, from a closed list;
      * what_was_not_read  what was not looked at, from a closed list. It is never empty;
      * dispute_url        where to contest the answer.

    Every value the envelope itself adds comes from the closed vocabularies below, from a date, or from
    the validated dispute link. The envelope never copies text from the answer into its own fields. The
    answer travels unchanged under "answer".

    It does not read a clock, a database, the network or a file. It does not set, change or interpret a
    rating: the answer is opaque to it. The same inputs always give the same output.

Rules it keeps
    * Broken input lands on INCOMPLETE, with the reasons named. It never lands on a rated status.
    * Past valid_until a reassuring answer is returned as EXPIRED and its body is withheld. It is never
      returned as current.
    * A REPORTED_COMPROMISED answer does not lapse by timeout. Only the caller can end it, by passing a
      different status after a recorded clean read.
    * NOT_IN_REGISTER says nothing was checked. It is not a good mark and not a bad one.
    * No envelope field uses verdict wording. The sentence carries its own date and its own limits, so a
      reader who quotes only that sentence cannot make it say more than was seen.

Implements findings T-026, T-050, T-061, T-097, T-064, T-024 and I-075 (envelope fields only: no signing,
no lookup by locator, no feed, no new route). The lifetimes below are working figures for discussion,
not a published commitment.

Undo: delete this file and its test (tests/test_answer_envelope.py); nothing else refers to it.
"""
from __future__ import annotations

import copy
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping, Optional
from urllib.parse import urlsplit

ENVELOPE_VERSION = "draft-1"
LABEL_KIND = "automated_estimate"

# What the answer is. Four come from the caller; two are only ever set here.
RATED = "RATED"
UNRATED = "UNRATED"
NOT_IN_REGISTER = "NOT_IN_REGISTER"
REPORTED_COMPROMISED = "REPORTED_COMPROMISED"
EXPIRED = "EXPIRED"          # set here: the answer is past valid_until
INCOMPLETE = "INCOMPLETE"    # set here: the envelope could not be built from the input
CALLER_STATUSES = (RATED, UNRATED, NOT_IN_REGISTER, REPORTED_COMPROMISED)
STATUSES = CALLER_STATUSES + (EXPIRED, INCOMPLETE)

# What the answer rests on.
BASIS_PUBLIC_LISTING = "public_listing"
BASIS_PACKAGE_CODE_READ = "package_code_read"
BASIS_OBSERVED_ENDPOINT = "observed_endpoint"
BASIS_PUBLIC_REPORT = "public_report"
BASIS_NONE = "none"
BASES = (BASIS_PUBLIC_LISTING, BASIS_PACKAGE_CODE_READ, BASIS_OBSERVED_ENDPOINT,
         BASIS_PUBLIC_REPORT, BASIS_NONE)

# What may be named as not read. Order here is the order in the output.
NOT_READ = ("package_code", "tool_list", "live_endpoint", "dependencies", "publisher_identity",
            "version_asked_about", "public_listing", "public_reports")

# What each basis leaves unread by definition. The caller can add to this but cannot remove from it.
_ALWAYS_NOT_READ = {
    BASIS_PUBLIC_LISTING: ("package_code", "tool_list", "live_endpoint"),
    BASIS_PACKAGE_CODE_READ: ("live_endpoint",),
    BASIS_OBSERVED_ENDPOINT: ("package_code",),
    BASIS_PUBLIC_REPORT: ("package_code", "tool_list", "live_endpoint"),
    BASIS_NONE: NOT_READ,
}

# Days we stand behind an answer, by basis. Working figures. None means "does not lapse by timeout".
LIFETIME_DAYS: dict[str, Optional[int]] = {
    BASIS_OBSERVED_ENDPOINT: 7,
    BASIS_PUBLIC_LISTING: 30,
    BASIS_PACKAGE_CODE_READ: 30,
    BASIS_PUBLIC_REPORT: None,
    BASIS_NONE: 1,
}

# Which basis a status may rest on. A rating cannot rest on nothing; "not in register" rests on nothing.
_ALLOWED_BASIS = {
    RATED: (BASIS_PUBLIC_LISTING, BASIS_PACKAGE_CODE_READ, BASIS_OBSERVED_ENDPOINT),
    UNRATED: BASES,
    NOT_IN_REGISTER: (BASIS_NONE,),
    REPORTED_COMPROMISED: (BASIS_PUBLIC_REPORT,),
}

_STATUS_WORDS = {
    RATED: "an automated risk-tier estimate is on record",
    UNRATED: "the item is on record without a rating",
    NOT_IN_REGISTER: "there is no record of the item, and nothing was checked",
    REPORTED_COMPROMISED: "a public report of compromise is on record",
}
_BASIS_WORDS = {
    BASIS_PUBLIC_LISTING: "its public listing",
    BASIS_PACKAGE_CODE_READ: "a read of its package code",
    BASIS_OBSERVED_ENDPOINT: "an observation of its endpoint",
    BASIS_PUBLIC_REPORT: "a public report",
    BASIS_NONE: "nothing",
}
_NOT_READ_WORDS = {
    "package_code": "package code", "tool_list": "tool list", "live_endpoint": "live endpoint",
    "dependencies": "dependencies", "publisher_identity": "publisher identity",
    "version_asked_about": "the version asked about", "public_listing": "public listing",
    "public_reports": "public reports",
}

# Problem codes, also a closed list, so a reader can branch on them.
PROBLEMS = ("answer_not_a_mapping", "status_not_recognised", "basis_not_recognised",
            "basis_does_not_fit_status", "as_of_missing_or_unreadable", "as_of_has_no_timezone",
            "as_of_is_in_the_future", "now_missing_or_unreadable", "not_read_item_not_recognised",
            "dispute_url_not_usable", "lifetime_not_usable", "input_not_usable")

_CLOCK_SKEW = timedelta(minutes=5)
_URL_OK = re.compile(r"^[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+$")


def _instant(value: Any) -> tuple[Optional[datetime], Optional[str]]:
    """Return (UTC datetime, None) or (None, 'missing' | 'naive')."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None, "missing"
    if not isinstance(value, datetime):
        return None, "missing"
    if value.tzinfo is None or value.utcoffset() is None:
        return None, "naive"
    try:
        return value.astimezone(timezone.utc).replace(microsecond=0), None
    except (OverflowError, ValueError):      # at the edge of the calendar: not a usable instant
        return None, "missing"


def _iso(ts: Optional[datetime]) -> Optional[str]:
    if not ts:
        return None
    return f"{ts.year:04d}-{ts.month:02d}-{ts.day:02d}T{ts.hour:02d}:{ts.minute:02d}:{ts.second:02d}Z"


def dated(as_of: Any, *, lifetime_days: Any, now: Any) -> dict:
    """The dated pair for an answer: {"as_of", "valid_until", "in_date"}, or {} when it cannot be built.

    valid_until is as_of plus lifetime_days: the day after which the answer should be treated as out of
    date. It says when we stop standing behind the reading, nothing about the subject. A date without a
    zone is read as UTC, as the page's own staleness rule does. No clock is read: pass now.
    """
    if isinstance(as_of, datetime) and as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    ts, bad = _instant(as_of)
    now_ts, bad_now = _instant(now)
    if bad or bad_now or isinstance(lifetime_days, bool) or not isinstance(lifetime_days, int) or lifetime_days <= 0:
        return {}
    try:
        until = ts + timedelta(days=lifetime_days)
    except OverflowError:
        return {}
    return {"as_of": _iso(ts), "valid_until": _iso(until), "in_date": now_ts <= until}


def usable_dispute_url(url: Any) -> bool:
    """True for a plain http(s) link with a host, no user:password part and '/dispute' in its path."""
    if not isinstance(url, str) or not url or len(url) > 500 or not _URL_OK.match(url):
        return False
    try:
        parts = urlsplit(url)
        host = parts.hostname
        parts.port                           # raises ValueError on a port that is not a number in range
    except ValueError:
        return False
    if parts.scheme not in ("https", "http") or not host:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    return parts.path == "/dispute" or parts.path.startswith("/dispute/") or parts.path.endswith("/dispute")


def sentence(status: str, basis: Optional[str], as_of: Optional[str], valid_until: Optional[str],
             not_read: Iterable[str], last_as_of: Optional[str] = None) -> str:
    """One sentence built only from the closed vocabularies and dates. Safe to quote alone."""
    if status == INCOMPLETE:
        return ("INCOMPLETE: this answer could not be put together, so nothing can be read from it. "
                "It is not a good mark and not a bad one.")
    if status == EXPIRED:
        return (f"EXPIRED: an earlier answer, last checked {(last_as_of or as_of or 'unknown')[:10]}, is past "
                f"its re-check date of {(valid_until or 'unknown')[:10]} and is no longer stood behind. "
                "Treat the item as unrated. It is not a good mark and not a bad one.")
    day = (as_of or "unknown")[:10]
    unread = ", ".join(_NOT_READ_WORDS[x] for x in not_read)
    if status == NOT_IN_REGISTER:
        return (f"NOT_IN_REGISTER: as of {day}, {_STATUS_WORDS[status]}. "
                "It is not a good mark and not a bad one.")
    due = (f"re-check due by {valid_until[:10]}" if valid_until
           else "this does not lapse with time; it ends only on a recorded later read")
    return (f"{status}: as of {day}, {_STATUS_WORDS[status]}, based on {_BASIS_WORDS[basis]}; "
            f"not read: {unread}; {due}. Automated estimate, not a finding of fault or of its absence.")


def envelope(answer: Any, *, status: Any = None, basis: Any = None, as_of: Any = None, now: Any = None,
             dispute_url: Any = None, not_read: Any = (), disputed: Any = False,
             lifetime_days: Any = None) -> dict:
    """Return the envelope around `answer`. Never raises on bad input: it returns INCOMPLETE instead.

    Anything the checks in _envelope do not foresee (an answer that cannot be copied, an input object
    that raises when read) also lands on INCOMPLETE, with the problem "input_not_usable".
    """
    try:
        return _envelope(answer, status=status, basis=basis, as_of=as_of, now=now, dispute_url=dispute_url,
                         not_read=not_read, disputed=disputed, lifetime_days=lifetime_days)
    except Exception:  # noqa: BLE001 - the contract is "never raises"; the reason is named, not hidden
        return {"envelope_version": ENVELOPE_VERSION, "label_kind": LABEL_KIND, "dispute_url": None,
                "disputed": False, "status": INCOMPLETE, "in_date": False, "as_of": None,
                "valid_until": None, "lapses_by_timeout": True, "max_cache_seconds": 0, "basis": None,
                "what_was_not_read": list(NOT_READ), "problems": ["input_not_usable"],
                "sentence": sentence(INCOMPLETE, None, None, None, ()), "answer": None}


def _envelope(answer: Any, *, status: Any, basis: Any, as_of: Any, now: Any, dispute_url: Any,
              not_read: Iterable[Any] = (), disputed: bool = False,
              lifetime_days: Optional[Mapping[str, Optional[int]]] = None) -> dict:
    """The checks behind envelope().

    answer        a mapping the caller built; carried unchanged under "answer" (deep copy)
    status        one of CALLER_STATUSES
    basis         one of BASES
    as_of         when the subject was last looked at: aware datetime or ISO 8601 string with an offset
    now           the caller's clock, same forms. Passed in so the function stays pure
    dispute_url   link to the dispute form for this subject
    not_read      extra items from NOT_READ; the basis adds its own
    disputed      True while a dispute on this answer is open
    lifetime_days optional replacement for LIFETIME_DAYS (same keys)
    """
    problems: list[str] = []

    def bad(code: str) -> None:
        if code not in problems:
            problems.append(code)

    if not isinstance(answer, Mapping):
        bad("answer_not_a_mapping")
    if not isinstance(status, str) or status not in CALLER_STATUSES:
        bad("status_not_recognised")
        status = None
    if not isinstance(basis, str) or basis not in BASES:
        bad("basis_not_recognised")
        basis = None
    if status and basis and basis not in _ALLOWED_BASIS[status]:
        bad("basis_does_not_fit_status")

    now_ts, err = _instant(now)
    if err:
        bad("now_missing_or_unreadable")
    as_of_ts, err = _instant(as_of)
    if err:
        bad("as_of_has_no_timezone" if err == "naive" else "as_of_missing_or_unreadable")
    if as_of_ts and now_ts and as_of_ts - now_ts > _CLOCK_SKEW:
        bad("as_of_is_in_the_future")

    if isinstance(not_read, (str, bytes)) or not isinstance(not_read, Iterable):
        bad("not_read_item_not_recognised")
        extra: list[Any] = []
    else:
        extra = list(not_read)
    named = set(_ALWAYS_NOT_READ[basis] if basis else NOT_READ)
    for item in extra:
        if isinstance(item, str) and item in NOT_READ:
            named.add(item)
        else:
            bad("not_read_item_not_recognised")
    unread = [x for x in NOT_READ if x in named]

    table = LIFETIME_DAYS if lifetime_days is None else lifetime_days
    valid_until_ts: Optional[datetime] = None
    lapses = True
    if basis:
        days = table.get(basis, 0) if isinstance(table, Mapping) else 0
        if status == REPORTED_COMPROMISED:
            days = None                      # a warning never ends by silence, whatever the table says
        if days is None:
            if status == RATED:
                bad("lifetime_not_usable")   # a rating must carry a re-check date
            lapses = False
        elif isinstance(days, bool) or not isinstance(days, int) or days <= 0:
            bad("lifetime_not_usable")
        elif as_of_ts:
            try:
                valid_until_ts = as_of_ts + timedelta(days=days)
            except OverflowError:
                bad("lifetime_not_usable")

    link_ok = usable_dispute_url(dispute_url)
    if not link_ok:
        bad("dispute_url_not_usable")

    base = {
        "envelope_version": ENVELOPE_VERSION,
        "label_kind": LABEL_KIND,
        "dispute_url": dispute_url if link_ok else None,
        "disputed": disputed is True,
    }

    if problems:
        return {**base, "status": INCOMPLETE, "in_date": False, "as_of": _iso(as_of_ts),
                "valid_until": None, "lapses_by_timeout": True, "max_cache_seconds": 0, "basis": None,
                "what_was_not_read": list(NOT_READ), "problems": problems,
                "sentence": sentence(INCOMPLETE, None, None, None, ()), "answer": None}

    as_of_s, until_s = _iso(as_of_ts), _iso(valid_until_ts)
    if lapses and now_ts >= valid_until_ts:
        return {**base, "status": EXPIRED, "in_date": False, "as_of": as_of_s, "valid_until": until_s,
                "lapses_by_timeout": True, "max_cache_seconds": 0, "basis": basis,
                "what_was_not_read": list(NOT_READ), "problems": [],
                "sentence": sentence(EXPIRED, basis, as_of_s, until_s, ()), "answer": None}

    cache = int((valid_until_ts - now_ts).total_seconds()) if lapses else 0
    return {**base, "status": status, "in_date": True, "as_of": as_of_s, "valid_until": until_s,
            "lapses_by_timeout": lapses, "max_cache_seconds": max(cache, 0), "basis": basis,
            "what_was_not_read": unread, "problems": [],
            "sentence": sentence(status, basis, as_of_s, until_s, unread),
            "answer": copy.deepcopy(dict(answer))}
