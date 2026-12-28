"""Lookup-miss tripwire: pure functions, report-only, switched off.

What it does
    When someone asks about a name that is not held, the caller may pass that
    name here. This module keeps only a keyed hash (HMAC-SHA256) of the
    normalised name plus per-day counts, in a dict the caller supplies. Later,
    the caller can hash the names of newly seen public listings and join: a
    name that was asked about on several days *before* it was first listed is
    returned as a dated lead for a person to look at.

What it does not do
    It stores no raw names, no addresses and no query text. It reads no
    environment by itself except through ``load_key`` (one variable, no default
    key: with no key, or a short or repetitive one, nothing is recorded). It opens no file, no socket and no
    database, and it does not touch ratings, tiers or scores. A lead is a dated
    observation, not a judgement about the listing or its author: most names
    asked about and then listed are an author checking their own name.

Implements: ideas finding I-089, tripwire T1 (hashed lookup-miss log) only.

Status: not imported by anything. Undo: delete this file and
``tests/test_lookup_miss.py``; nothing else refers to it.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import hmac
import os
import re
import unicodedata
from typing import Any, Iterable, Mapping, MutableMapping, Optional

KEY_ENV_VAR = "LOOKUP_MISS_HMAC_KEY"
MIN_KEY_BYTES = 16
MIN_KEY_DISTINCT_BYTES = 8
MAX_NAME_CHARS = 200
MAX_STORE_KEYS = 50_000
EXPIRE_AFTER_DAYS = 180
MIN_TIMES_ASKED = 3
MIN_DISTINCT_DAYS = 2
KNOWN_SOURCES = ("mcp", "page", "api")

# record_miss outcomes
RECORDED = "recorded"
SKIPPED_NO_KEY = "skipped_no_key"
SKIPPED_OWN = "skipped_own"
SKIPPED_BAD_NAME = "skipped_bad_name"
SKIPPED_BAD_DAY = "skipped_bad_day"
SKIPPED_STORE_FULL = "skipped_store_full"
SKIPPED_BAD_STORE = "skipped_bad_store"

# report statuses
STATUS_NOT_RUN = "not_run"
STATUS_INCOMPLETE = "incomplete"
STATUS_COMPLETE = "complete"

_SEPARATORS = re.compile(r"[-_.\s]+")


def _usable_key(key: Any) -> bool:
    """True for bytes of 16+ length that are not one or a few repeated characters."""
    return (
        isinstance(key, (bytes, bytearray))
        and len(key) >= MIN_KEY_BYTES
        and len(set(bytes(key))) >= MIN_KEY_DISTINCT_BYTES
    )


def load_key(env: Optional[Mapping[str, str]] = None, var: str = KEY_ENV_VAR) -> Optional[bytes]:
    """Return the HMAC key from the environment, or None.

    There is no default key. A missing, blank, short (< 16 bytes) or
    repetitive (< 8 different bytes, such as one character repeated) value
    gives None, and with None nothing is ever recorded or joined.
    """
    source = os.environ if env is None else env
    try:
        raw = source.get(var)
    except Exception:
        return None
    if not isinstance(raw, str):
        return None
    try:
        key = raw.strip().encode("utf-8")
    except UnicodeError:
        return None
    return key if _usable_key(key) else None


def normalise(name: Any) -> Optional[str]:
    """Lower-case the name and collapse runs of ``-``, ``_``, ``.`` and spaces.

    Returns None for anything that is not a usable name (not a string, empty,
    over 200 characters, or containing control characters).
    """
    if not isinstance(name, str) or len(name) > MAX_NAME_CHARS:
        return None
    text = unicodedata.normalize("NFKC", name).casefold()
    if any(unicodedata.category(ch).startswith("C") for ch in text):
        return None
    text = _SEPARATORS.sub("-", text).strip("-")
    return text or None


def miss_key(name: Any, key: Optional[bytes]) -> Optional[str]:
    """Keyed hash of the normalised name (hex), or None if there is no key or no usable name."""
    if not _usable_key(key):
        return None
    norm = normalise(name)
    if norm is None:
        return None
    return hmac.new(bytes(key), norm.encode("utf-8"), hashlib.sha256).hexdigest()


def _day(value: Any) -> Optional[_dt.date]:
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    if isinstance(value, str):
        try:
            return _dt.date.fromisoformat(value.strip()[:10])
        except ValueError:
            return None
    return None


def _count(value: Any) -> Optional[int]:
    """A stored count: a whole number of zero or more, else None."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _sources(value: Any) -> list:
    """Only the fixed source words ever leave or enter a row; anything else becomes ``other``."""
    if not isinstance(value, (list, tuple, set, frozenset)):
        return []
    out = set()
    for item in value:
        out.add(item if isinstance(item, str) and item in KNOWN_SOURCES else "other")
    return sorted(out)


def _row_days(row: Any) -> Optional[dict]:
    """Per-day counts of a stored row as {iso_day: count}, or None if any part cannot be read."""
    days = row.get("days") if isinstance(row, dict) else None
    if not isinstance(days, dict):
        return None
    out = {}
    for iso, times in days.items():
        d, n = _day(iso), _count(times)
        if d is None or n is None:
            return None
        out[d.isoformat()] = out.get(d.isoformat(), 0) + n
    return out


def record_miss(
    store: MutableMapping[str, dict],
    name: Any,
    key: Optional[bytes],
    day: Any,
    source: str = "other",
    is_own: bool = False,
    max_keys: int = MAX_STORE_KEYS,
) -> str:
    """Count one lookup miss in ``store``. Returns one of the outcome strings.

    ``store`` maps hex hash -> {"days": {iso_day: times}, "sources": [..]}.
    The raw name is never written. ``source`` is reduced to a fixed short
    list so free text cannot leak into the store. ``is_own`` marks our own
    jobs, which are not counted. A store, or an existing row, that cannot be
    read is left as it is and ``skipped_bad_store`` is returned.
    """
    if is_own:
        return SKIPPED_OWN
    if not _usable_key(key):
        return SKIPPED_NO_KEY
    digest = miss_key(name, key)
    if digest is None:
        return SKIPPED_BAD_NAME
    when = _day(day)
    if when is None:
        return SKIPPED_BAD_DAY
    if not isinstance(store, MutableMapping):
        return SKIPPED_BAD_STORE
    if _count(max_keys) is None:
        max_keys = MAX_STORE_KEYS
    row = store.get(digest)
    if row is None:
        if len(store) >= max_keys:
            return SKIPPED_STORE_FULL
        row = {"days": {}, "sources": []}
        store[digest] = row
    elif _row_days(row) is None:
        return SKIPPED_BAD_STORE
    iso = when.isoformat()
    row["days"][iso] = row["days"].get(iso, 0) + 1
    src = source if isinstance(source, str) and source in KNOWN_SOURCES else "other"
    row["sources"] = sorted(set(_sources(row.get("sources"))) | {src})
    return RECORDED


def summarise(row: Mapping[str, Any]) -> dict:
    """first_day / last_day / count / distinct_days for one stored row.

    A row that cannot be read gives ``readable: False`` and empty figures.
    """
    counts = _row_days(row)
    days = sorted(counts or {})
    return {
        "readable": counts is not None,
        "first_day": days[0] if days else None,
        "last_day": days[-1] if days else None,
        "count": sum((counts or {}).values()),
        "distinct_days": len(days),
        "sources": _sources(row.get("sources")) if isinstance(row, dict) else [],
    }


def expire(store: MutableMapping[str, dict], today: Any, max_age_days: int = EXPIRE_AFTER_DAYS) -> int:
    """Drop per-day counts older than ``max_age_days`` and rows left empty.

    Returns how many rows were removed. A ``today``, store or age that cannot
    be read removes nothing.
    """
    now = _day(today)
    if now is None or not isinstance(store, MutableMapping) or _count(max_age_days) is None:
        return 0
    try:
        cutoff = now - _dt.timedelta(days=max_age_days)
    except OverflowError:
        return 0
    removed = 0
    for digest in list(store):
        row = store[digest]
        days = row.get("days") if isinstance(row, dict) else None
        if not isinstance(days, dict):
            del store[digest]
            removed += 1
            continue
        for iso in list(days):
            d = _day(iso)
            if d is None or d < cutoff:
                del days[iso]
        if not days:
            del store[digest]
            removed += 1
    return removed


def find_leads(
    store: Mapping[str, dict],
    listings: Iterable[Any],
    key: Optional[bytes],
    today: Any,
    min_times: int = MIN_TIMES_ASKED,
    min_days: int = MIN_DISTINCT_DAYS,
) -> dict:
    """Join newly seen public listings against the store. Returns a report dict.

    ``listings`` is an iterable of ``(name, first_listed_day)`` pairs taken
    from public listings; the name in a lead comes only from there, so a name
    that was asked about and never listed stays unreadable. If one name is
    listed more than once, its earliest day is used.

    A lead needs the name to have been asked about at least ``min_times``
    times on at least ``min_days`` different days, all strictly before the day
    it was first listed. A threshold that is not a whole number of 1 or more
    is replaced by the default.

    Status is ``not_run`` with no key. It is ``incomplete`` if the store,
    the listings, any one listing, any stored row or ``today`` could not be
    read, if no listing was read, or if the store is at its size limit (so
    some misses were not recorded). Otherwise it is ``complete``. ``complete``
    with no leads only means no listing in this batch matched; it says nothing
    about names outside the batch or misses not recorded.
    """
    generated = _day(today)
    if _count(min_times) is None or min_times < 1:
        min_times = MIN_TIMES_ASKED
    if _count(min_days) is None or min_days < 1:
        min_days = MIN_DISTINCT_DAYS
    store_ok = isinstance(store, Mapping)
    report = {
        "generated": generated.isoformat() if generated else None,
        "status": STATUS_NOT_RUN,
        "leads": [],
        "listings_read": 0,
        "listings_unreadable": 0,
        "store_rows_unreadable": 0,
        "hashes_held": len(store) if store_ok else None,
        "thresholds": {"min_times": min_times, "min_days": min_days},
        "not_read": "",
    }
    if not _usable_key(key):
        report["not_read"] = "No key was set, so nothing was compared."
        return report

    rows = {}
    if store_ok:
        for digest, row in store.items():
            counts = _row_days(row)
            if counts is None:
                report["store_rows_unreadable"] += 1
            else:
                rows[digest] = (counts, _sources(row.get("sources")))

    first_listed = {}  # digest -> (earliest listed day, name as listed that day)
    listings_broke = False
    try:
        iterator = iter(listings)
    except TypeError:
        iterator, listings_broke = iter(()), True
    while True:
        try:
            item = next(iterator)
        except StopIteration:
            break
        except Exception:
            listings_broke = True
            break
        try:
            name, created = item
        except (TypeError, ValueError):
            report["listings_unreadable"] += 1
            continue
        digest = miss_key(name, key)
        listed = _day(created)
        if digest is None or listed is None:
            report["listings_unreadable"] += 1
            continue
        report["listings_read"] += 1
        if digest not in first_listed or listed < first_listed[digest][0]:
            first_listed[digest] = (listed, name)

    for digest, (listed, name) in first_listed.items():
        if digest not in rows:
            continue
        counts, sources = rows[digest]
        cutoff = listed.isoformat()
        before = {iso: n for iso, n in counts.items() if iso < cutoff and n > 0}
        times_asked = sum(before.values())
        if times_asked < min_times or len(before) < min_days:
            continue
        first, last = min(before), max(before)
        report["leads"].append({
            "name": name,
            "first_asked": first,
            "last_asked_before_listing": last,
            "times_asked_before_listing": times_asked,
            "days_asked_before_listing": len(before),
            "first_listed": cutoff,
            "sources": sources,
            "note": (
                f"Asked about {times_asked} times on {len(before)} days from {first}; "
                f"first listed {cutoff}. A lead for a person to look at, "
                "not a finding about the listing."
            ),
        })

    report["leads"].sort(key=lambda lead: (lead["first_listed"], lead["name"]))
    parts = []
    if not store_ok:
        parts.append("The store could not be read, so nothing was compared.")
    if listings_broke:
        parts.append("The listings could not be read to the end.")
    if report["listings_read"] == 0:
        parts.append("No listing was read, so nothing was compared.")
    if report["listings_unreadable"]:
        parts.append(f"{report['listings_unreadable']} listing(s) could not be read (name or date missing or malformed).")
    if report["store_rows_unreadable"]:
        parts.append(f"{report['store_rows_unreadable']} stored row(s) could not be read and were left out.")
    if store_ok and len(store) >= MAX_STORE_KEYS:
        parts.append("The store is at its size limit, so some misses were not recorded.")
    if generated is None:
        parts.append("The date of this report could not be read.")
    report["status"] = STATUS_INCOMPLETE if parts else STATUS_COMPLETE
    parts.append(
        "Only the listings passed in were compared, against misses recorded while a key was set "
        f"and within the last {EXPIRE_AFTER_DAYS} days. No leads is not evidence that no name was taken."
    )
    report["not_read"] = " ".join(parts)
    return report
