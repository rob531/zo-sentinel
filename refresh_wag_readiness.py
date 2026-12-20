#!/usr/bin/env python3
r"""
refresh_wag_readiness.py
------------------------

Regenerate the committed WAG / agent-authorization grant-readiness snapshot
(``app/wag_readiness.json``) from the LATEST row of a ``wag_history.jsonl`` that
the weekly passive sweep (``ZoProtocolSweepWeekly`` -> ``protocol_sweep_weekly.py``)
appends to on the Tower.

Why this exists (FU-1653 follow-up, autopoietic-spiral r10-58): the snapshot is a
COMMITTED file read at request time by ``app.public_pages._wag_readiness`` and
rendered onto ``/llms.txt`` and the server pages. Its own ``_source`` note used to
claim it was "refreshed per weekly ZoProtocolSweepWeekly fire by replacing this
snapshot from the latest history row" -- but nothing implemented that: the weekly
sweep only appends to the Tower-side ``wag_history.jsonl``; no code ever rewrote
``app/wag_readiness.json``. So the public counts silently froze at the first-pass
week while newer history rows accumulated. This script IS that missing mapping,
made deterministic and testable; run it and PR the result.

Control-a (anti-vanity), mirroring the renderer's own guard: a history file that is
missing/empty/malformed, or whose latest row has a non-positive AS-metadata or
host denominator, is DEGENERATE -- the script REFUSES (rc != 0) and writes nothing,
leaving the prior sound snapshot in place. It never fabricates a "0 adopters" row.
A WAG count of 0 is honest ONLY alongside a positive AS-metadata denominator, which
is exactly what the loader requires.

  python refresh_wag_readiness.py --history D:\zo\protocol_probes\wag_sweep\wag_history.jsonl
  python refresh_wag_readiness.py --history <path> --dry-run     # preview, write nothing
  python refresh_wag_readiness.py --selftest                     # hermetic two-pole; no I/O to canon
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

# The committed snapshot the app renders from. Resolved __file__-relative so the
# script works from a Tower checkout or a Windows worktree without a hardcoded root.
SNAPSHOT = Path(__file__).resolve().parent / "app" / "wag_readiness.json"

# Static provenance/documentation fields (not read by the renderer; carried for honesty).
# Kept verbatim from the original FU-1653 snapshot so a regeneration is a pure data refresh.
_NOTE = ("Passive, periodic read of remote MCP servers' OAuth authorization-server metadata "
         "(RFC 8414 / OIDC) and RFC 9728 protected-resource metadata. No authentication, no token "
         "calls. Observed-metadata counts only, never an input to any score, label, badge or feed. "
         "No per-tier split and no host names in public copy. Grant-profile counts are against the "
         "AS-metadata denominator (as_meta), not n_remote.")
_KEYS = ("as_of=sweep date; n_remote=remote MCP hosts read; as_meta=hosts publishing an "
         "authorization-server metadata document; wag_profile=draft-carleton Workload "
         "Authorization Grant profile; id_jag=draft-ietf-oauth Identity-Assertion JWT "
         "Authorization Grant; jwt_bearer=RFC 7523; token_exchange=RFC 8693.")

# The exact count keys the renderer (app.public_pages._wag_readiness) reads, sourced from
# the history row's `totals`. n_remote is handled separately (top-level or totals.n).
_COUNT_KEYS = ("as_meta", "wag_profile", "id_jag", "jwt_bearer", "token_exchange")


# A history row dated further than this into the future is clock skew or a typo, never a real
# sweep. Without this bound one such row would win "latest" FOREVER (every honest later row
# compares older), silently freezing the public snapshot again -- the exact r10-58 failure.
MAX_FUTURE_SKEW = timedelta(hours=36)


class Degenerate(Exception):
    """A history input that must NOT produce a snapshot (Control-a: refuse, never fabricate)."""


def _parse_as_of(value) -> Optional[datetime]:
    """Parse an ISO-8601 as_of to an aware UTC datetime, or None if it is not a real timestamp.

    Ordering must be chronological, not lexicographic: as a raw string "unknown" sorts after
    every "2026-..." date and would be selected as the newest row and published verbatim.
    A naive timestamp (no offset) is read as UTC, the sweep's own convention.
    """
    if isinstance(value, bool) or not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _latest_row(history_path: Path, now: Optional[datetime] = None) -> dict:
    """Return the most recent well-formed row (max parsed as_of), or raise Degenerate.

    Rows whose as_of is not a parseable timestamp, or lies more than MAX_FUTURE_SKEW past
    ``now``, are skipped (reported on stderr) rather than allowed to win.
    """
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:  # a naive `now` would TypeError against the aware row times
        now = now.replace(tzinfo=timezone.utc)
    try:
        text = history_path.read_text(encoding="utf-8")
    except OSError as ex:
        raise Degenerate(f"history unreadable: {ex}")
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue  # skip a corrupt line rather than crash; a run with zero good rows still refuses
        if not (isinstance(r, dict) and r.get("as_of")):
            continue
        dt = _parse_as_of(r.get("as_of"))
        if dt is None:
            print(f"skipping history row with unparseable as_of: {r.get('as_of')!r}", file=sys.stderr)
            continue
        if dt > now + MAX_FUTURE_SKEW:
            print(f"skipping future-dated history row as_of={r.get('as_of')!r} (now {now.isoformat()})",
                  file=sys.stderr)
            continue
        rows.append((dt, r))
    if not rows:
        raise Degenerate("no well-formed history rows")
    # One row per iso_week in canonical files; pick the newest by parsed as_of regardless of
    # order. Break an as_of tie in favour of the later-appended row (append index), so a
    # duplicated timestamp never silently returns the stale first copy.
    _, (_, row) = max(enumerate(rows), key=lambda t: (t[1][0], t[0]))
    return row


def snapshot_from_row(row: dict) -> dict:
    """Map a wag_history row -> the committed snapshot dict, applying Control-a.

    Raises Degenerate when the row cannot yield an honest snapshot.
    """
    totals = row.get("totals")
    if not isinstance(totals, dict):
        raise Degenerate("row has no totals object")
    as_of_full = str(row.get("as_of") or "").strip()
    if not as_of_full:
        raise Degenerate("row has no as_of")
    parsed = _parse_as_of(as_of_full)
    if parsed is None:
        raise Degenerate(f"row as_of is not an ISO-8601 timestamp: {as_of_full!r}")
    # Canonical UTC date (YYYY-MM-DD), matching the committed snapshot format. Derived from the
    # parsed time, not by splitting the raw string, so a space-separated / compact ISO form or a
    # cross-midnight offset can never leak a non-date or a local date (Argon r10-70 nit 1).
    as_of = parsed.date().isoformat()

    n_remote = row.get("n_remote")
    if n_remote is None:
        n_remote = totals.get("n")

    def _count(v):
        # bool is an int subclass: int(True)==1 would silently launder a boolean into a count.
        if isinstance(v, bool):
            raise Degenerate(f"boolean where a count was expected: {v!r}")
        iv = int(v)  # TypeError/ValueError (None/str) -> caught and reclassed as Degenerate below
        if iv < 0:
            raise Degenerate(f"negative count: {iv}")
        return iv

    try:
        n_remote = _count(n_remote)
        counts = {k: _count(totals[k]) for k in _COUNT_KEYS}
    except (KeyError, TypeError, ValueError) as ex:
        raise Degenerate(f"row missing/invalid count field: {ex}")

    # Mirror app.public_pages._wag_readiness: a non-positive AS-metadata or host denominator is
    # degenerate (a WAG=0 is honest only against a real denominator), so refuse rather than publish.
    if counts["as_meta"] <= 0 or n_remote <= 0:
        raise Degenerate(f"non-positive denominator (as_meta={counts['as_meta']}, n_remote={n_remote})")

    iso_week = str(row.get("iso_week") or "?")
    src = (f"Regenerated from the latest wag_history.jsonl row (iso_week {iso_week}, as_of {as_of_full}) "
           f"by refresh_wag_readiness.py. The weekly ZoProtocolSweepWeekly fire appends the history row; "
           f"this script maps the latest row into this committed snapshot and is run + PR'd (the weekly "
           f"auto-invocation into the gated deploy is not yet wired).")

    # Fixed key order (minimises the committed diff; the renderer is order-agnostic).
    return {
        "as_of": as_of,
        "n_remote": n_remote,
        "as_meta": counts["as_meta"],
        "wag_profile": counts["wag_profile"],
        "id_jag": counts["id_jag"],
        "jwt_bearer": counts["jwt_bearer"],
        "token_exchange": counts["token_exchange"],
        "_note": _NOTE,
        "_source": src,
        "_keys": _KEYS,
    }


def _render(snap: dict) -> str:
    return json.dumps(snap, indent=2, ensure_ascii=False) + "\n"


def refresh(history_path: Path, snapshot_path: Path, dry_run: bool) -> dict:
    """Build the snapshot from the latest history row; write it unless dry_run. Returns the snapshot."""
    snap = snapshot_from_row(_latest_row(history_path))
    if not dry_run:
        snapshot_path.write_text(_render(snap), encoding="utf-8")
    return snap


# ---------------------------------------------------------------------------
# hermetic two-pole self-test (no network, isolated temp dir, never touches canon)
# ---------------------------------------------------------------------------

def selftest() -> int:
    fails = []

    def check(name, cond):
        print(f"  [{'PASS' if cond else 'FAIL'}] {name}")
        if not cond:
            fails.append(name)

    tmp = Path(tempfile.mkdtemp(prefix="wagrefresh_selftest_"))
    try:
        hist = tmp / "wag_history.jsonl"
        snap = tmp / "wag_readiness.json"

        def row(as_of, week, as_meta, id_jag=1, n_remote=100, extra=None):
            t = {"n": n_remote, "reachable": n_remote, "as_meta": as_meta, "wag_profile": 0,
                 "id_jag": id_jag, "jwt_bearer": 2, "token_exchange": 1}
            if extra:
                t.update(extra)
            return {"as_of": as_of, "iso_week": week, "n_remote": n_remote, "totals": t}

        # ---- Pole A: a sound history -> a correct snapshot, LATEST row wins (not file order) ----
        hist.write_text("\n".join(json.dumps(r) for r in [
            row("2026-12-09T18:20:52+00:00", "2026-W50", as_meta=1714, id_jag=43),
            row("2026-12-14T02:47:59+00:00", "2026-W51", as_meta=1711, id_jag=45),
        ]) + "\n", encoding="utf-8")
        s = refresh(hist, snap, dry_run=False)
        check("A as_of date-only, newest row", s["as_of"] == "2026-12-14")
        check("A id_jag from newest row (45 not 43)", s["id_jag"] == 45)
        check("A as_meta from newest row", s["as_meta"] == 1711)
        check("A _source names the script + iso_week, not a phantom auto-refresh",
              "refresh_wag_readiness.py" in s["_source"] and "2026-W51" in s["_source"])
        # order-independence: shuffle so the W51 row is NOT last
        hist.write_text("\n".join(json.dumps(r) for r in [
            row("2026-12-14T02:47:59+00:00", "2026-W51", as_meta=1711, id_jag=45),
            row("2026-12-09T18:20:52+00:00", "2026-W50", as_meta=1714, id_jag=43),
        ]) + "\n", encoding="utf-8")
        check("A newest picked by as_of regardless of file order",
              refresh(hist, snap, dry_run=False)["as_of"] == "2026-12-14")
        # the written file is valid JSON carrying exactly the renderer's keys
        on_disk = json.loads(snap.read_text(encoding="utf-8"))
        check("A written snapshot has the 6 count/date keys the renderer reads",
              all(k in on_disk for k in ("as_of", "n_remote", "as_meta", "wag_profile",
                                         "id_jag", "jwt_bearer", "token_exchange")))

        # ---- Pole B: as_meta == 0 in the latest row -> REFUSE, write nothing, keep prior ----
        prior = snap.read_text(encoding="utf-8")
        histb = tmp / "wag_history_b.jsonl"
        histb.write_text(json.dumps(row("2026-12-21T00:00:00+00:00", "2026-W52", as_meta=0, id_jag=0)) + "\n",
                         encoding="utf-8")
        try:
            refresh(histb, snap, dry_run=False)
            check("B zero-denominator refused", False)
        except Degenerate:
            check("B zero-denominator refused", True)
        check("B prior snapshot untouched on refusal", snap.read_text(encoding="utf-8") == prior)

        # ---- Control: empty / missing / all-corrupt history -> Degenerate, never a fabricated row ----
        empty = tmp / "empty.jsonl"
        empty.write_text("", encoding="utf-8")
        try:
            _latest_row(empty); check("C empty history refused", False)
        except Degenerate:
            check("C empty history refused", True)
        try:
            _latest_row(tmp / "nope.jsonl"); check("C missing history refused", False)
        except Degenerate:
            check("C missing history refused", True)
        corrupt = tmp / "corrupt.jsonl"
        corrupt.write_text("{not json\n\nalso not json\n", encoding="utf-8")
        try:
            _latest_row(corrupt); check("C all-corrupt history refused", False)
        except Degenerate:
            check("C all-corrupt history refused", True)

        # ---- Control: a row with no totals object -> refuse (not a KeyError crash) ----
        notot = tmp / "notot.jsonl"
        notot.write_text(json.dumps({"as_of": "2026-12-21T00:00:00+00:00", "iso_week": "2026-W52",
                                     "n_remote": 100}) + "\n", encoding="utf-8")
        try:
            snapshot_from_row(_latest_row(notot)); check("C row without totals refused", False)
        except Degenerate:
            check("C row without totals refused", True)

        # ---- Control (Argon r10-58 nit): a boolean / negative count is NOT laundered into a snapshot ----
        try:
            snapshot_from_row(row("2026-12-14T00:00:00+00:00", "2026-W51", as_meta=True))
            check("C boolean count refused", False)
        except Degenerate:
            check("C boolean count refused", True)
        try:
            snapshot_from_row(row("2026-12-14T00:00:00+00:00", "2026-W51", as_meta=1711, id_jag=-3))
            check("C negative count refused", False)
        except Degenerate:
            check("C negative count refused", True)

        # ---- tie-break: same as_of, later-appended row wins (not the stale first copy) ----
        tie = tmp / "tie.jsonl"
        tie.write_text("\n".join(json.dumps(r) for r in [
            row("2026-12-14T00:00:00+00:00", "2026-W51", as_meta=1, id_jag=11),
            row("2026-12-14T00:00:00+00:00", "2026-W51", as_meta=2, id_jag=22),
        ]) + "\n", encoding="utf-8")
        check("tie-break keeps later-appended row", _latest_row(tie)["totals"]["id_jag"] == 22)

        # ---- Control (r10-70): as_of must order CHRONOLOGICALLY and be a real, non-future time ----
        def hist_of(name, rows_):
            f = tmp / name
            f.write_text("\n".join(json.dumps(r) for r in rows_) + "\n", encoding="utf-8")
            return f
        good = row("2026-12-14T02:47:59+00:00", "2026-W51", as_meta=1711, id_jag=45)
        fixed_now = datetime(2026, 12, 20, 20, 0, tzinfo=timezone.utc)
        g = hist_of("garbage.jsonl", [good, row("unknown", "2026-W52", as_meta=1711, id_jag=999)])
        check("D garbage as_of skipped (would sort after every date as a string)",
              _latest_row(g, now=fixed_now)["totals"]["id_jag"] == 45)
        fut = hist_of("future.jsonl", [good, row("2099-01-01T00:00:00+00:00", "2099-W01", as_meta=1711, id_jag=777)])
        check("D far-future as_of skipped (would freeze 'latest' forever)",
              _latest_row(fut, now=fixed_now)["totals"]["id_jag"] == 45)
        near = hist_of("near.jsonl", [good, row("2026-12-21T02:00:00+00:00", "2026-W52", as_meta=1711, id_jag=46)])
        check("D within-skew next-week row still accepted (no over-rejection)",
              _latest_row(near, now=fixed_now)["totals"]["id_jag"] == 46)
        # offsets: 2026-12-14T01:00-05:00 == 06:00Z is LATER than 02:47Z, though it sorts EARLIER as a string
        off = hist_of("offset.jsonl", [good, row("2026-12-14T01:00:00-05:00", "2026-W51", as_meta=1711, id_jag=50)])
        check("D mixed UTC offsets ordered by real time, not string",
              _latest_row(off, now=fixed_now)["totals"]["id_jag"] == 50)
        onlybad = hist_of("onlybad.jsonl", [row("unknown", "2026-W52", as_meta=1711),
                                            row("2099-01-01T00:00:00+00:00", "2099-W01", as_meta=1711)])
        try:
            _latest_row(onlybad, now=fixed_now); check("D only-bad-timestamp history refused", False)
        except Degenerate:
            check("D only-bad-timestamp history refused", True)
        try:
            snapshot_from_row(row("unknown", "2026-W52", as_meta=1711)); check("D direct unparseable as_of refused", False)
        except Degenerate:
            check("D direct unparseable as_of refused", True)

        check("D space-separated / offset as_of emits canonical UTC date",
              snapshot_from_row(row("2026-12-14 22:00:00-05:00", "2026-W51", as_meta=1711))["as_of"] == "2026-12-15")
        check("D naive `now` accepted (read as UTC), no TypeError",
              _latest_row(near, now=datetime(2026, 12, 20, 20, 0))["totals"]["id_jag"] == 46)

        # ---- dry-run writes nothing ----
        dr = tmp / "dryrun.json"
        refresh(hist, dr, dry_run=True)
        check("dry-run writes no file", not dr.exists())
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\nselftest: {'ALL PASS' if not fails else 'FAILED: ' + ', '.join(fails)}")
    return 0 if not fails else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--history", help="path to wag_history.jsonl (the weekly sweep's append log)")
    ap.add_argument("--snapshot", default=str(SNAPSHOT), help="snapshot path to (re)write")
    ap.add_argument("--dry-run", action="store_true", help="print the snapshot; write nothing")
    ap.add_argument("--selftest", action="store_true", help="hermetic two-pole logic test; no network")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.history:
        print("--history is required (or pass --selftest)", file=sys.stderr)
        return 2
    try:
        snap = refresh(Path(a.history), Path(a.snapshot), dry_run=a.dry_run)
    except Degenerate as ex:
        print(f"REFUSED (degenerate history, snapshot left unchanged): {ex}", file=sys.stderr)
        return 1
    print(_render(snap))
    if not a.dry_run:
        print(f"wrote {a.snapshot}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
