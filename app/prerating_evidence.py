"""Public wording for a pre-rating look at a listing's repository. Pure functions, report-only.

What it does
    Before a listing is rated, a separate offline step may look at the repository the listing points
    to and write one `prerating_decision/1` record per listing. Given one such record this module
    returns the words a public page could show:

    (a) for a listing that step recommends holding, one dated sentence, e.g.
        "Not rated: when we looked on 2026-12-24 the repository was empty. Its listing text alone is
        not enough to rate it."
    (b) for a listing with repository evidence, one dated line per axis in the style of the strings
        in app/axis_evidence.py, e.g.
        "From the repository's README, read on 2026-12-24: clients sign in with an API key."

Rules
    * Closed vocabulary. Every word of every sentence comes from the tables in this file. The only
      things taken from the record are a validated calendar date and, for one code, a bounded whole
      number. Names, links, quotes and any other text in a record are never copied into a sentence.
    * Allow-list. Only the record keys and decision values named below are read. Any other decision
      value produces no sentence at all, and any other key is ignored.
    * Dated observations. A sentence says what was seen on a stated day. A record with no valid date
      gets no observation sentence.
    * No verdict words. Sentences describe the repository as read; they do not judge it or its author.
    * Nothing read is never good news. A record that is missing, broken, off-contract or undated
      yields kind UNREADABLE, whose sentence says that nothing is stated. A repository that could
      not be read yields its own "could not read" sentence, not silence.
    * Never raises. Any input, including a hostile mapping, comes back as a plain dict.

Report-only
    Nothing imports this file. It reads no database, no network, no clock and no environment, it
    imports nothing from this repository, and it does not change, feed or propose any rating, tier
    or label: the returned dict always carries `changes_published_rating: False`. The site's
    heuristics disclaimer is separate fixed text and is neither repeated nor reworded here.

Undo
    Delete this file and tests/test_prerating_evidence.py; nothing else refers to them.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Optional

SCHEMA_IN = "prerating_decision/1"
SCHEMA_OUT = "prerating_public_text/1"

# ----------------------------------------------------------------------------- vocabulary
HELD, EVIDENCE, NONE, UNREADABLE = "HELD", "EVIDENCE", "NONE", "UNREADABLE"
KINDS = (HELD, EVIDENCE, NONE, UNREADABLE)

# Decision -> what was seen. "{d}" is the only slot and takes a validated YYYY-MM-DD date.
_HELD_SEEN = {
    "hold_empty": "when we looked on {d} the repository was empty",
    "hold_gone": "when we looked on {d} the repository could not be found",
    "hold_not_a_server": "when we looked on {d} the repository did not contain a server we could identify",
    "not_read": "when we looked on {d} we could not read the repository, "
                "so nothing is stated here about what it contains",
}
HELD_DECISIONS = tuple(_HELD_SEEN)
_HELD_TAIL = "Its listing text alone is not enough to rate it."

DECISION_EVIDENCE = "rate_with_evidence"
DECISION_PLAIN = "rate"

UNREADABLE_SENTENCE = ("We hold no readable, dated record of a look at this listing's repository, "
                       "so nothing is stated about it here.")

AXES = ("auth_strength", "capability_breadth", "data_sensitivity", "network_egress",
        "maintainer_trust", "exploit_surface")

# Where in the repository a fact was read.
BASIS_WORDS = {
    "readme": "the repository's README",
    "manifest": "the repository's package manifest",
    "doc_file": "a documentation file in the repository",
    "tool_definition": "the repository's tool definitions",
    "file_list": "the repository's file list",
}

# Fact code -> what it says. Codes whose value is free text (names of any kind) are deliberately
# absent, and so are the "not stated" codes: the absence of a statement is not evidence.
FACT_WORDS = {
    "auth_stated:api_key": "clients sign in with an API key",
    "auth_stated:bearer_token": "clients sign in with a bearer token",
    "auth_stated:basic": "clients sign in with a user name and password (basic sign-in)",
    "auth_stated:oauth": "clients sign in with OAuth",
    "auth_stated:oauth_pkce": "clients sign in with OAuth using PKCE",
    "auth_stated:mtls": "clients sign in with a client certificate (mutual TLS)",
    "auth_stated:none_remote": "the remote endpoint is described as needing no sign-in",
    "local_stdio_no_network_auth": "the server is described as running locally over standard "
                                   "input and output, with no network sign-in",
    "transport:stdio": "the server is described as running locally over standard input and output",
    "transport:http": "the server is described as reached over HTTP",
    "transport:both": "the server is described as running locally or over HTTP",
    "tool_surface:read_only": "the tools described only read data",
    "tool_surface:writes": "the tools described can change data",
    "tool_surface:executes_commands": "the tools described can run commands",
    "declared_read_only": "the server is described as read-only",
    "binds_all_interfaces": "the server is set up to listen on all network interfaces",
}
# The one code that carries a number: "tool_count:<whole number>".
_TOOL_COUNT_RE = re.compile(r"tool_count:(0|[1-9][0-9]{0,3})\Z")
FACT_CODES = tuple(FACT_WORDS) + ("tool_count",)

_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
_EARLIEST = date(2020, 1, 1)
MAX_LINES = len(AXES)


# ----------------------------------------------------------------------------- small helpers
def _plain_str(v: Any, limit: int = 80) -> Optional[str]:
    """v itself when it is an exact, short `str`; None for subclasses, bytes, over-long text, etc."""
    return v if type(v) is str and len(v) <= limit else None


def _as_date(v: Any) -> Optional[date]:
    """A calendar date from a date, a datetime or an exact 'YYYY-MM-DD' string; else None."""
    if type(v) is datetime:
        return v.date()
    if type(v) is date:
        return v
    s = _plain_str(v, 10)
    if s is None or not _DATE_RE.match(s) or not s.isascii():
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def _record_date(record: Any, not_after: Any) -> Optional[date]:
    """The record's `as_of` as a date, or None when absent, malformed, implausibly old, or later
    than `not_after` (the caller's "today", when given; this module reads no clock)."""
    d = _as_date(record.get("as_of"))
    if d is None or d < _EARLIEST:
        return None
    if not_after is not None:
        limit = _as_date(not_after)
        if limit is None or d > limit:
            return None
    return d


def _fact_words(code: Any) -> Optional[tuple]:
    """(code family, words) for a known fact code, else None."""
    s = _plain_str(code)
    if s is None:
        return None
    if s in FACT_WORDS:
        return s, FACT_WORDS[s]
    m = _TOOL_COUNT_RE.match(s)
    if m and s.isascii():
        n = int(m.group(1))
        return "tool_count", ("one tool is defined" if n == 1 else f"{n} tools are defined")
    return None


def _out(kind: str, d: Optional[date] = None, sentence: Optional[str] = None,
         lines: Optional[list] = None) -> dict:
    return {"schema": SCHEMA_OUT, "kind": kind, "as_of": d.isoformat() if d else None,
            "sentence": sentence, "lines": lines or [], "changes_published_rating": False}


def _lines(record: dict, d: date) -> list:
    ev = record.get("evidence_for_axes")
    if type(ev) is not dict:
        return []
    out = []
    for axis in AXES:  # fixed order and a fixed upper bound, whatever the record holds
        item = ev.get(axis)
        if type(item) is not dict:
            continue
        basis = _plain_str(item.get("basis"))
        got = _fact_words(item.get("because"))
        if basis not in BASIS_WORDS or got is None:
            continue
        code, words = got
        out.append({"axis": axis, "basis": basis, "code": code,
                    "line": f"From {BASIS_WORDS[basis]}, read on {d.isoformat()}: {words}."})
    return out[:MAX_LINES]


def _describe(record: Any, not_after: Any) -> dict:
    if type(record) is not dict:
        return _out(UNREADABLE, sentence=UNREADABLE_SENTENCE)
    if record.get("schema") != SCHEMA_IN or record.get("changes_published_rating") is not False:
        return _out(UNREADABLE, sentence=UNREADABLE_SENTENCE)
    decision = _plain_str(record.get("decision"))
    d = _record_date(record, not_after)
    if decision is None or d is None:
        return _out(UNREADABLE, sentence=UNREADABLE_SENTENCE)
    if decision in _HELD_SEEN:
        seen = _HELD_SEEN[decision].format(d=d.isoformat())
        return _out(HELD, d, f"Not rated: {seen}. {_HELD_TAIL}")
    if decision == DECISION_EVIDENCE:
        lines = _lines(record, d)
        return _out(EVIDENCE if lines else NONE, d, lines=lines)
    # DECISION_PLAIN and every decision value this module does not name: nothing to say.
    return _out(NONE, d)


# ----------------------------------------------------------------------------- public functions
def describe(record: Any, not_after: Any = None) -> dict:
    """Public wording for one prerating_decision/1 record. Never raises.

    Returns {"schema", "kind", "as_of", "sentence", "lines", "changes_published_rating": False}:
      HELD        `sentence` is the dated "Not rated: ..." sentence
      EVIDENCE    `lines` holds one {"axis", "basis", "code", "line"} per axis with usable evidence
      NONE        a readable record this module has nothing to say about (no sentence, no lines)
      UNREADABLE  the record is missing, broken, off-contract or undated; `sentence` says so

    NONE is not a statement about the repository; a caller should show nothing for it.
    `not_after`: optional date (or 'YYYY-MM-DD'); a record dated later than it is UNREADABLE.
    """
    try:
        return _describe(record, not_after)
    except Exception:  # noqa: BLE001 - hostile input must not break a page
        return _out(UNREADABLE, sentence=UNREADABLE_SENTENCE)


def held_sentence(record: Any, not_after: Any = None) -> Optional[str]:
    """The dated "Not rated: ..." sentence for a held listing, else None."""
    r = describe(record, not_after)
    return r["sentence"] if r["kind"] == HELD else None


def evidence_lines(record: Any, not_after: Any = None) -> dict:
    """{axis: line} for a listing with repository evidence, else {}."""
    r = describe(record, not_after)
    return {x["axis"]: x["line"] for x in r["lines"]} if r["kind"] == EVIDENCE else {}
