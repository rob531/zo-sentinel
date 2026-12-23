#!/usr/bin/env python3
"""registry_tier_drift_guard.py -- READ-ONLY alarm: does mcp_server_registry.risk_tier still equal
the served tier? (REGISTRY-TIER-RESYNC, 2026-12-13)

Two independent instruments, so the guard cannot share a blind spot with the writer it watches:
  1. FULL DB RECOMPUTE: runs apply_risk_tier_backfill's planner in dry-run over every registry row
     (served_tier.registry_target over the newest model_version) and counts rows that would change.
  2. LIVE SAMPLE: asks the PUBLIC site (MCP get_assessment, the same view /s/{id} renders) for N
     random registry rows and compares the tier it serves with the registry value. This catches
     anything the recompute cannot see from the tower (a serving allowlist armed only on Fly,
     a deploy whose derivation changed).

Exit codes: 0 = no drift, 2 = drift found (ALERT), 3 = could not measure (UNKNOWN, never "0").
The full pass holds the tier lock it shares with the sync (B.TIER_LOCK_KEY); if that stays busy for
--lock-wait-s the guard gives up with 3.
With --alert, a drift result opens or comments on one GitHub issue
"[ALERT] registry tier drift" in rob531/zo-sentinel (deduplicated by title).
Writes nothing to the database.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import random
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))

import served_tier as ST  # noqa: E402
import apply_risk_tier_backfill as B  # noqa: E402

ISSUE_TITLE = "[ALERT] registry tier drift"
REPO = "rob531/zo-sentinel"


LIVE_PACE_S = 0.6          # between live lookups: unpaced, ~40% of calls failed (2026-12-13)
LIVE_RETRIES = 3           # extra attempts per server, backing off 2s, 4s, 6s


def live_tier_paced(origin: str, server_id: str, sleep=time.sleep):
    """live_tier() with pacing and retries. The public MCP endpoint throttles bursts: an unpaced
    120-server sample lost 61 lookups, a paced one lost 0 of 220. Raises the last error."""
    for attempt in range(LIVE_RETRIES + 1):
        sleep(LIVE_PACE_S + 2 * attempt)
        try:
            return live_tier(origin, server_id)
        except Exception:  # noqa: BLE001
            if attempt == LIVE_RETRIES:
                raise


def live_tier(origin: str, server_id: str, timeout: float = 15.0):
    """(served tier or 'unassessed' or None-for-hidden, ok). Uses the public MCP endpoint."""
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": "get_assessment", "arguments": {"server_id": server_id}}}).encode()
    req = urllib.request.Request(origin.rstrip("/") + "/mcp", data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Accept": "application/json, text/event-stream",
                                          "User-Agent": "registry-tier-drift-guard/1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "replace")
    if raw.lstrip().startswith("event:") or "\ndata:" in raw:
        raw = next(l[5:].strip() for l in raw.splitlines() if l.startswith("data:"))
    res = json.loads(raw).get("result", {})
    sc = res.get("structuredContent") or {}
    status = sc.get("status")
    if status == "under_recalibration":
        return None, True
    if status == "unassessed":
        return ST.UNASSESSED, True
    if status == "unrated":
        return B.R.UNRATED, True
    if status == "assessed":
        return (sc.get("tier") or ST.UNASSESSED), True
    return None, False


def canonical_map(cur, server_ids) -> dict:
    """{server_id: canonical server_id} via app/identity (migration 0018), on this psycopg2 cursor.

    Same rules as the live site: honours IDENTITY_RESOLVE=0, only counts a canonical whose registry
    row exists, and fails open to the id itself when server_identity is empty, missing or unreadable
    (a SAVEPOINT keeps an error from poisoning the guard's transaction)."""
    ids = sorted({s for s in server_ids if s})
    m = {s: s for s in ids}
    if not ids:
        return m
    try:
        from app import identity as ID
    except ImportError:
        return m
    if not ID.enabled():
        return m
    try:
        cur.execute("SAVEPOINT guard_identity")
        cur.execute(ID._CANON_SQL.format(pred="= ANY(%s)"), (ids,))
        rows = cur.fetchall()
        cur.execute("RELEASE SAVEPOINT guard_identity")
    except Exception:  # noqa: BLE001 -- fail open, exactly like the site
        try:
            cur.execute("ROLLBACK TO SAVEPOINT guard_identity")
        except Exception:  # noqa: BLE001
            pass
        return m
    m.update({a: (c or a) for a, c, _ in rows})
    return m


def compare_live(live: dict, cmap: dict, registry: dict, planned: dict) -> dict:
    """Pure core of the live sample. live = {sampled id: served tier, None = hidden}; cmap = {sampled
    id: canonical}; registry / planned = {canonical id: stored risk_tier / planner target}.

    The live site answers for an alias with its canonical's assessment, so each sampled id is judged
    against its CANONICAL's registry tier and planner target. Alias rows keep their own tier in the
    registry (identity never writes risk_tier); the full recompute still checks every row on its own."""
    mism, planner_mism, hidden, aliases = 0, 0, 0, 0
    examples, planner_examples = [], []
    for sid, t in live.items():
        canon = cmap.get(sid, sid)
        if canon != sid:
            aliases += 1
        if t is None:
            hidden += 1
            continue
        reg = registry.get(canon)
        if reg != t:                   # exact, as registry readers compare
            mism += 1
            if len(examples) < 5:
                examples.append({"server_id": sid, "canonical": canon, "registry": reg, "served": t})
        target = planned.get(canon)
        if target is not None and target != t:
            planner_mism += 1
            if len(planner_examples) < 5:
                planner_examples.append({"server_id": sid, "canonical": canon, "planner": target,
                                         "served": t})
    return {"mismatch": mism, "hidden_skipped": hidden, "aliases_resolved": aliases,
            "examples": examples, "planner_vs_live_mismatch": planner_mism,
            "planner_examples": planner_examples}


def sample(conn, n: int, origin: str) -> dict:
    cur = conn.cursor()
    cur.execute("SELECT server_id FROM mcp_server_registry TABLESAMPLE SYSTEM (0.5) LIMIT %s", (n * 3,))
    rows = [r[0] for r in cur.fetchall()]
    random.shuffle(rows)
    errors, live = 0, {}
    for sid in rows:
        if len(live) >= n:
            break
        try:
            t, ok = live_tier_paced(origin, sid)
        except Exception:  # noqa: BLE001 -- counted, never silent
            errors += 1
            if errors > n // 2:
                break
            continue
        if not ok:
            errors += 1
            continue
        live[sid] = t
    # Resolve aliases first (the live lookup already did), then judge against the canonical.
    cmap = canonical_map(cur, live)
    canon_ids = sorted(set(cmap.values()))
    registry, planned = {}, {}
    if canon_ids:
        # Planner parity (Argon cond. 2): does the tower's derivation give what Fly serves? A mismatch
        # here means the derivations differ (e.g. the serving allowlist differs between Fly and the
        # tower), which a registry-vs-live check alone would not separate from drift.
        mv_filter, mv_params = ("", [])
        allow = B._allowlist()
        if allow:
            mv_filter, mv_params = ("WHERE s.model_version = ANY(%s)", [allow])
        cur.execute(B._SELECT.format(where="server_id = ANY(%s)", mv_filter=mv_filter),
                    [canon_ids] + mv_params)
        rows = cur.fetchall()
        held = B.withheld(cur, rows)
        for r in rows:
            registry[r[0]] = r[4]
            target, _ = B.plan_row(*r, withhold=r[0] in held)
            planned[r[0]] = target
    out = {"checked": len(live), "errors": errors}
    out.update(compare_live(live, cmap, registry, planned))
    return out


def alert(summary: dict) -> None:
    body = "```json\n" + json.dumps(summary, indent=1, default=str) + "\n```"
    found = subprocess.run(["gh", "issue", "list", "-R", REPO, "--state", "open", "--search",
                            f'"{ISSUE_TITLE}" in:title', "--json", "number", "-q", ".[0].number"],
                           capture_output=True, text=True, timeout=60).stdout.strip()
    if found:
        subprocess.run(["gh", "issue", "comment", found, "-R", REPO, "--body", body],
                       capture_output=True, text=True, timeout=60)
    else:
        subprocess.run(["gh", "issue", "create", "-R", REPO, "--title", ISSUE_TITLE, "--body",
                        "registry_tier_drift_guard found mcp_server_registry.risk_tier differing from the "
                        "served tier. Fix: `python tools/rescore/apply_risk_tier_backfill.py --dsn-file "
                        "<dsn> --apply` (idempotent, writes a rollback SQL first).\n\n" + body],
                       capture_output=True, text=True, timeout=60)


def bucket_by_age(rows, cutoff):
    """PURE core (unit-tested). rows: iterable of (server_id, newest_scored_at|None); cutoff:
    naive-UTC datetime. A drifted row whose newest score is STRICTLY NEWER than cutoff is
    TRANSIENT -- the hourly `apply_risk_tier_backfill --since-hours N` sync still selects it
    (its prefilter is `SELECT server_id ... WHERE scored_at > now()-N`), so it heals on the next
    tick. An older or score-less row is STRANDED: that same prefilter never selects it again, so
    it is drift the hourly cure structurally CANNOT reach. Returns (transient, [stranded_id, ...])."""
    transient, stranded = 0, []
    for sid, newest in rows:
        n = newest
        if n is not None and n.tzinfo is not None:      # aware -> naive UTC (never just strip the tz)
            n = n.astimezone(_dt.timezone.utc).replace(tzinfo=None)
        if n is not None and n > cutoff:
            transient += 1
        else:
            stranded.append(sid)
    return transient, stranded


def transient_cutoff(now, window_hours, cadence_hours):
    """PURE. Newest-score age below which the NEXT sync is GUARANTEED to still select a row.
    The sync re-runs within cadence_hours and selects scored_at > its-now - window_hours, so a row
    is only guaranteed reachable if it is younger than window - cadence (Argon-4 hole 1,
    2026-12-22: with the bare window a 2.5h-old row read TRANSIENT yet is 3.5h old at the next
    tick and strands). Clamped at 0: a cadence >= window means nothing is guaranteed."""
    return now - _dt.timedelta(hours=max(0.0, window_hours - cadence_hours))


def age_split(cur, drifted_ids, window_hours, cadence_hours=1.0, now=None):
    """Split the drifted set into sync-reachable (transient lag) vs stranded (a leak the hourly
    cure cannot reach, or will not reach before the row leaves its window). Report-only.
    Newest score is taken over ANY axis, the same prefilter the sync uses (_iter_rows), not one axis."""
    out = {"window_hours": window_hours, "cadence_hours": cadence_hours,
           "transient": 0, "stranded": 0, "stranded_examples": []}
    ids = list(drifted_ids)
    if not ids:
        return out
    newest = {}
    for i in range(0, len(ids), 5000):        # same chunking as _iter_rows
        cur.execute("SELECT server_id, max(scored_at) FROM mcp_llm_axis_scores "
                    "WHERE server_id = ANY(%s) GROUP BY server_id", (ids[i:i + 5000],))
        newest.update(dict(cur.fetchall()))
    cutoff = transient_cutoff(now or _dt.datetime.utcnow(), window_hours, cadence_hours)
    transient, stranded = bucket_by_age([(sid, newest.get(sid)) for sid in ids], cutoff)
    out["transient"], out["stranded"] = transient, len(stranded)
    out["stranded_examples"] = [{"server_id": s, "newest_score": str(newest.get(s))} for s in stranded[:10]]
    return out


def _parse_utc(s):
    """'2026-12-23T11:17:11Z' (runs.jsonl) or ISO with offset -> naive UTC; None if unparsable."""
    try:
        d = _dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d.astimezone(_dt.timezone.utc).replace(tzinfo=None) if d.tzinfo else d


def read_last_sync_run(path):
    """Last JSON row of the hourly sync's runs.jsonl (#17356), or None if absent/unreadable.
    None is UNKNOWN, and page_decision treats UNKNOWN as 'page' (never as a healthy cure)."""
    try:
        lines = [ln for ln in Path(path).read_text(encoding="utf-8").splitlines() if ln.strip()]
        return json.loads(lines[-1]) if lines else None
    except (OSError, ValueError, IndexError):
        return None


def page_decision(summary, mode, sync_last=None, now=None, cadence_hours=1.0):
    """PURE core (self-tested). Should a DRIFT verdict open/comment the alert issue?

    mode 'any' (default) = page on any drift: byte-identical to the behaviour before this flag.
    mode 'stranded' = page only when a human is actually owed: stranded drift (the hourly cure can
    never reach it), any live-sample mismatch, no age_split basis, or the cure itself not proven
    alive (its last runs.jsonl row missing, rc != 0, or older than 2 cadences). Transient-only
    drift with a live cure is lag the next hourly tick heals -- 5 such pages in 8 days to 12-22,
    every one cured with no human act (#17086..#17220, #17739). The VERDICT and rc stay DRIFT/2
    in both modes; only the page is gated. Returns (page: bool, reason: str)."""
    if mode == "any":
        return True, "page-on=any"
    ls = summary.get("live_sample") or {}
    if ls.get("mismatch") or ls.get("planner_vs_live_mismatch"):
        return True, "live sample mismatch"
    asp = (summary.get("full") or {}).get("age_split")
    if not isinstance(asp, dict) or "stranded" not in asp:
        return True, "no age_split basis (fail-safe)"
    if asp["stranded"] > 0:
        return True, f"stranded={asp['stranded']}: the hourly cure cannot reach these rows"
    if not isinstance(sync_last, dict):
        return True, "hourly cure liveness UNKNOWN (no readable runs.jsonl row)"
    if sync_last.get("rc") != 0:
        return True, f"hourly cure last run rc={sync_last.get('rc')}"
    at, now = _parse_utc(sync_last.get("at")), (now or _dt.datetime.utcnow())
    if at is None or (now - at) > _dt.timedelta(hours=2 * cadence_hours):
        return True, f"hourly cure last run stale ({sync_last.get('at')})"
    return False, (f"transient-only ({asp.get('transient')} rows, stranded 0, live mismatch 0); "
                   f"hourly cure alive (last {sync_last.get('at')} rc=0) heals it next tick")


def _self_test_page() -> None:
    """NEGATIVE CONTROL for page_decision: each fail-safe branch must PAGE, and only the one
    fully-proven transient case may stay silent."""
    now = _dt.datetime(2026, 12, 23, 11, 50)
    ok_run = {"at": "2026-12-23T11:17:11Z", "rc": 0}
    base = {"full": {"age_split": {"transient": 1877, "stranded": 0}},
            "live_sample": {"mismatch": 0, "planner_vs_live_mismatch": 0}}
    assert page_decision(base, "any", ok_run, now)[0] is True
    assert page_decision(base, "stranded", ok_run, now)[0] is False          # the one silent case
    s = json.loads(json.dumps(base)); s["full"]["age_split"]["stranded"] = 1
    assert page_decision(s, "stranded", ok_run, now)[0] is True
    s = json.loads(json.dumps(base)); s["live_sample"]["mismatch"] = 1
    assert page_decision(s, "stranded", ok_run, now)[0] is True
    s = json.loads(json.dumps(base)); s["live_sample"]["planner_vs_live_mismatch"] = 1
    assert page_decision(s, "stranded", ok_run, now)[0] is True
    s = json.loads(json.dumps(base)); del s["full"]["age_split"]
    assert page_decision(s, "stranded", ok_run, now)[0] is True
    assert page_decision(base, "stranded", None, now)[0] is True             # liveness unknown
    assert page_decision(base, "stranded", {"at": ok_run["at"], "rc": 1}, now)[0] is True
    assert page_decision(base, "stranded", {"at": "2026-12-23T08:24:26Z", "rc": 0}, now)[0] is True
    assert page_decision(base, "stranded", {"at": "garbage", "rc": 0}, now)[0] is True


def _self_test() -> int:
    """NEGATIVE CONTROL for the age split: a fresh row must bucket TRANSIENT and an old/absent row
    STRANDED; shifting the cutoff earlier must FLIP a row (something observed going red if broken)."""
    c = _dt.datetime(2026, 1, 1, 12, 0, 0)
    rows = [("fresh", _dt.datetime(2026, 1, 1, 13, 0, 0)),
            ("old", _dt.datetime(2026, 1, 1, 9, 0, 0)),
            ("none", None)]
    tr, st = bucket_by_age(rows, c)
    assert tr == 1 and set(st) == {"old", "none"}, (tr, st)
    tr2, st2 = bucket_by_age(rows, _dt.datetime(2026, 1, 1, 8, 0, 0))   # cutoff before 'old'
    assert tr2 == 2 and set(st2) == {"none"}, (tr2, st2)                # 'old' must FLIP to transient
    _, st3 = bucket_by_age([("none", None)], _dt.datetime(1970, 1, 1))  # score-less: stranded always
    assert st3 == ["none"], st3
    aware = _dt.datetime(2026, 1, 1, 8, 30, tzinfo=_dt.timezone(_dt.timedelta(hours=-5)))  # = 13:30 UTC
    tr4, _ = bucket_by_age([("aware", aware)], c)                       # stripping tz would read 08:30
    assert tr4 == 1, "aware timestamp must be converted to UTC, not stripped"
    now = _dt.datetime(2026, 1, 1, 12, 0, 0)
    cut = transient_cutoff(now, 3.0, 1.0)                               # guaranteed-reachable bound
    assert cut == _dt.datetime(2026, 1, 1, 10, 0, 0), cut
    tr5, st5 = bucket_by_age([("2.5h", _dt.datetime(2026, 1, 1, 9, 30))], cut)
    assert tr5 == 0 and st5 == ["2.5h"], "a 2.5h-old row is NOT guaranteed reachable by a 3h/1h sync"
    assert transient_cutoff(now, 1.0, 2.0) == now                       # cadence >= window: clamp
    _self_test_page()
    print("self-test OK: fresh->transient, old/none->stranded, cutoff-shift flips 'old', "
          "aware->UTC, window-minus-cadence margin (control); page-on=stranded pages on every "
          "fail-safe branch and is silent only for proven transient + live cure")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn-file")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=15432)
    ap.add_argument("--no-proxy-check", action="store_true",
                    help="connect to --port as is (no live-proxy check, never starts a proxy)")
    ap.add_argument("--origin", default="https://ai-assaymark.ai")
    ap.add_argument("--sample", type=int, default=60)
    ap.add_argument("--skip-full", action="store_true", help="live sample only (fast)")
    ap.add_argument("--status-out", default=None, help="write the JSON summary here")
    ap.add_argument("--alert", action="store_true")
    ap.add_argument("--full-timeout-s", type=float, default=600.0,
                    help="statement_timeout for the guard's read-only queries (default 600s)")
    ap.add_argument("--lock-wait-s", type=float, default=900.0,
                    help="how long to wait for a running tier sync or backfill to finish (default 900s)")
    ap.add_argument("--sync-window-hours", type=float, default=3.0,
                    help="the hourly sync's --since-hours; drift whose newest score is older than "
                         "this is STRANDED -- unreachable by that cure. Report-only split, verdict unchanged.")
    ap.add_argument("--sync-cadence-hours", type=float, default=1.0,
                    help="how often the sync re-runs (hourly task); transient = younger than "
                         "window - cadence, the age the next tick is guaranteed to still select")
    ap.add_argument("--page-on", choices=("any", "stranded"), default="any",
                    help="with --alert: 'any' (default, unchanged) pages on every DRIFT; 'stranded' "
                         "pages only when stranded>0, a live mismatch, no age_split basis, or the "
                         "hourly cure is not proven alive via --sync-runs. Verdict/rc unchanged.")
    ap.add_argument("--sync-runs", default=None,
                    help="the hourly sync's runs.jsonl (#17356); --page-on stranded reads its last "
                         "row to prove the cure is alive (missing/unreadable => page)")
    ap.add_argument("--self-test", action="store_true",
                    help="run the age-split negative control offline (no DB) and exit")
    a = ap.parse_args(argv)
    if a.self_test:
        return _self_test()
    if not a.dsn_file:
        ap.error("--dsn-file is required")

    summary = {"at": _dt.datetime.utcnow().isoformat() + "Z", "guard": "registry_tier_drift_guard"}
    rc = 0
    try:
        ba = B.parse_args(["--dsn-file", a.dsn_file, "--host", a.host, "--port", str(a.port)]
                          + (["--no-proxy-check"] if a.no_proxy_check else []))
        conn = B._connect(ba)            # read-only session (no --apply); follows a live proxy
        summary["db_port"] = ba.port
        cur = conn.cursor()
        # The full pass is read-only and runs once a day, so it gets a longer bound than the sync's
        # 120s: on 2026-12-13 the live app's own count(*) scans held the DB IO-bound and one chunk of
        # the recompute (which the same day's dry-run finished) blew 120s twice -> verdict UNKNOWN.
        B.prepare_session(conn, a.full_timeout_s)
        if not a.skip_full:
            B.take_tier_lock(conn, a.lock_wait_s)
            from collections import Counter
            st = Counter()
            drifted_ids = []
            for batch in B.iter_rows(cur, None):
                ch, s = B.plan(batch, B.withheld(cur, batch))
                st.update(s)
                drifted_ids.extend(sid for sid, _old, _new in ch)
            summary["full"] = {"drift_rows": st["changed"], "unchanged": st["unchanged"],
                               "held_back_untouched": st["held_back_untouched"],
                               "transitions": {k[2:]: v for k, v in sorted(st.items()) if k.startswith("t:")}}
            B.release_tier_lock(conn)      # the paced live sample is light: do not hold up the sync
            # Report-only: is the drift normal sub-sync-interval lag, or a stranded tail the hourly
            # --since-hours cure can never reach? (verdict/alert below are unchanged.)
            summary["full"]["age_split"] = age_split(cur, drifted_ids, a.sync_window_hours,
                                                   a.sync_cadence_hours)
        summary["live_sample"] = sample(conn, a.sample, a.origin)
        conn.close()
    except Exception as e:  # noqa: BLE001
        summary["error"] = f"{type(e).__name__}: {e}"[:400]
        rc = 3
    if rc == 0:
        ls = summary["live_sample"]
        if ls["checked"] < max(10, a.sample // 3):
            summary["verdict"] = "UNKNOWN (live sample too small)"
            rc = 3
        drift = (summary.get("full", {}).get("drift_rows", 0) + ls["mismatch"]
                 + ls["planner_vs_live_mismatch"])
        if drift:
            summary["verdict"] = "DRIFT"
            rc = 2
        elif rc == 0:
            summary["verdict"] = "OK"
    else:
        summary["verdict"] = "UNKNOWN (measurement failed)"
    page = False
    if rc == 2 and a.alert:
        sync_last = read_last_sync_run(a.sync_runs) if a.sync_runs else None
        page, why = page_decision(summary, a.page_on, sync_last, cadence_hours=a.sync_cadence_hours)
        summary["page"] = {"mode": a.page_on, "paged": page, "reason": why}
    if a.status_out:
        Path(a.status_out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.status_out).write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    print(json.dumps(summary, indent=1, default=str))
    if page:
        alert(summary)
    return rc


if __name__ == "__main__":
    sys.exit(main())
