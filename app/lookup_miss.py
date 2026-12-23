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
    key: with no key nothing is recorded). It opens no file, no socket and no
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

# report statuses
STATUS_NOT_RUN = "not_run"
STATUS_INCOMPLETE = "incomplete"
STATUS_COMPLETE = "complete"

_SEPARATORS = re.compile(r"[-_.\s]+")


def load_key(env: Optional[Mapping[str, str]] = None, var: str = KEY_ENV_VAR) -> Optional[bytes]:
    """Return the HMAC key from the environment, or None.

    There is no default key. A missing, blank or short (< 16 bytes) value
    gives None, and with None nothing is ever recorded or joined.
    """
    raw = (os.environ if env is None else env).get(var)
    if not isinstance(raw, str):
        return None
    key = raw.strip().encode("utf-8")
    return key if len(key) >= MIN_KEY_BYTES else None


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
    if not isinstance(key, (bytes, bytearray)) or len(key) < MIN_KEY_BYTES:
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
    jobs, which are not counted.
    """
    if is_own:
        return SKIPPED_OWN
    if not isinstance(key, (bytes, bytearray)) or len(key) < MIN_KEY_BYTES:
        return SKIPPED_NO_KEY
    digest = miss_key(name, key)
    if digest is None:
        return SKIPPED_BAD_NAME
    when = _day(day)
    if when is None:
        return SKIPPED_BAD_DAY
    row = store.get(digest)
    if row is None:
        if len(store) >= max_keys:
            return SKIPPED_STORE_FULL
        row = {"days": {}, "sources": []}
        store[digest] = row
    iso = when.isoformat()
    row["days"][iso] = int(row["days"].get(iso, 0)) + 1
    src = source if source in KNOWN_SOURCES else "other"
    if src not in row["sources"]:
        row["sources"] = sorted(row["sources"] + [src])
    return RECORDED


def summarise(row: Mapping[str, Any]) -> dict:
    """first_day / last_day / count / distinct_days for one stored row."""
    days = sorted(d for d in row.get("days", {}) if _day(d) is not None)
    return {
        "first_day": days[0] if days else None,
        "last_day": days[-1] if days else None,
        "count": sum(int(row["days"][d]) for d in days),
        "distinct_days": len(days),
        "sources": list(row.get("sources", [])),
    }


def expire(store: MutableMapping[str, dict], today: Any, max_age_days: int = EXPIRE_AFTER_DAYS) -> int:
    """Drop per-day counts older than ``max_age_days`` and rows left empty.

    Returns how many rows were removed. A ``today`` that cannot be read
    removes nothing.
    """
    now = _day(today)
    if now is None:
        return 0
    cutoff = now - _dt.timedelta(days=max_age_days)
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
    that was asked about and never listed stays unreadable.

    A lead needs the name to have been asked about at least ``min_times``
    times on at least ``min_days`` different days, all strictly before the day
    it was first listed. Status is ``not_run`` with no key, ``incomplete`` if
    no listing was read or any listing could not be read, else ``complete``.
    ``complete`` with no leads only means no listing in this batch matched; it
    says nothing about names outside the batch or misses not recorded.
    """
    report = {
        "generated": (_day(today).isoformat() if _day(today) else None),
        "status": STATUS_NOT_RUN,
        "leads": [],
        "listings_read": 0,
        "listings_unreadable": 0,
        "hashes_held": len(store) if hasattr(store, "__len__") else None,
        "thresholds": {"min_times": min_times, "min_days": min_days},
        "not_read": "",
    }
    if not isinstance(key, (bytes, bytearray)) or len(key) < MIN_KEY_BYTES:
        report["not_read"] = "No key was set, so nothing was compared."
        return report

    seen = set()
    for item in listings:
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
        if digest in seen:
            continue
        seen.add(digest)
        row = store.get(digest)
        if not isinstance(row, dict) or not isinstance(row.get("days"), dict):
            continue
        before = {}
        for iso, times in row["days"].items():
            d = _day(iso)
            if d is not None and d < listed:
                try:
                    before[d.isoformat()] = int(times)
                except (TypeError, ValueError):
                    continue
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
            "first_listed": listed.isoformat(),
            "sources": list(row.get("sources", [])),
            "note": (
                f"Asked about {times_asked} times on {len(before)} days from {first}; "
                f"first listed {listed.isoformat()}. A lead for a person to look at, "
                "not a finding about the listing."
            ),
        })

    report["leads"].sort(key=lambda lead: (lead["first_listed"], lead["name"]))
    parts = []
    if report["listings_read"] == 0:
        parts.append("No listing was read, so nothing was compared.")
    if report["listings_unreadable"]:
        parts.append(f"{report['listings_unreadable']} listing(s) could not be read (name or date missing or malformed).")
    report["status"] = STATUS_INCOMPLETE if parts else STATUS_COMPLETE
    parts.append(
        "Only the listings passed in were compared, against misses recorded while a key was set "
        f"and within the last {EXPIRE_AFTER_DAYS} days. No leads is not evidence that no name was taken."
    )
    report["not_read"] = " ".join(parts)
    return report
