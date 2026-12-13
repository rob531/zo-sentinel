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
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))

import served_tier as ST  # noqa: E402
import apply_risk_tier_backfill as B  # noqa: E402

ISSUE_TITLE = "[ALERT] registry tier drift"
REPO = "rob531/zo-sentinel"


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
    if status == "assessed":
        return (sc.get("tier") or ST.UNASSESSED), True
    return None, False


def sample(conn, n: int, origin: str) -> dict:
    cur = conn.cursor()
    cur.execute("SELECT server_id, risk_tier FROM mcp_server_registry TABLESAMPLE SYSTEM (0.5) LIMIT %s",
                (n * 3,))
    rows = cur.fetchall()
    random.shuffle(rows)
    checked, mism, errors, hidden, examples = 0, 0, 0, 0, []
    live = {}
    for sid, reg in rows:
        if checked >= n:
            break
        try:
            t, ok = live_tier(origin, sid)
        except Exception:  # noqa: BLE001 -- counted, never silent
            errors += 1
            if errors > n // 2:
                break
            continue
        if not ok:
            errors += 1
            continue
        checked += 1
        live[sid] = t
        if t is None:
            hidden += 1
            continue
        if reg != t:                   # exact, as registry readers compare
            mism += 1
            if len(examples) < 5:
                examples.append({"server_id": sid, "registry": reg, "served": t})
    # Planner parity (Argon cond. 2): does the tower's derivation give what Fly serves for the same
    # servers? A mismatch here means the derivations differ (e.g. SERVING_FULL_MODEL_ALLOWLIST armed on
    # Fly but not on the tower), which a registry-vs-live check alone would not separate from drift.
    planner_mism, planner_examples = 0, []
    ids = [s for s, t in live.items() if t is not None]
    if ids:
        mv_filter, mv_params = ("", [])
        allow = B._allowlist()
        if allow:
            mv_filter, mv_params = ("WHERE s.model_version = ANY(%s)", [allow])
        cur.execute(B._SELECT.format(where="server_id = ANY(%s)", mv_filter=mv_filter), [ids] + mv_params)
        for r in cur.fetchall():
            target, _ = B.plan_row(*r)
            if target is not None and target != live[r[0]]:
                planner_mism += 1
                if len(planner_examples) < 5:
                    planner_examples.append({"server_id": r[0], "planner": target, "served": live[r[0]]})
    return {"checked": checked, "mismatch": mism, "hidden_skipped": hidden, "errors": errors,
            "examples": examples, "planner_vs_live_mismatch": planner_mism,
            "planner_examples": planner_examples}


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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn-file", required=True)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=15432)
    ap.add_argument("--origin", default="https://ai-assaymark.ai")
    ap.add_argument("--sample", type=int, default=60)
    ap.add_argument("--skip-full", action="store_true", help="live sample only (fast)")
    ap.add_argument("--status-out", default=None, help="write the JSON summary here")
    ap.add_argument("--alert", action="store_true")
    a = ap.parse_args(argv)

    summary = {"at": _dt.datetime.utcnow().isoformat() + "Z", "guard": "registry_tier_drift_guard"}
    rc = 0
    try:
        ba = B.parse_args(["--dsn-file", a.dsn_file, "--host", a.host, "--port", str(a.port)])
        conn = B._connect(ba)            # read-only session (no --apply)
        cur = conn.cursor()
        cur.execute(f"SET statement_timeout = {B.STATEMENT_TIMEOUT_MS}")
        if not a.skip_full:
            from collections import Counter
            st = Counter()
            for batch in B.iter_rows(cur, None):
                _, s = B.plan(batch)
                st.update(s)
            summary["full"] = {"drift_rows": st["changed"], "unchanged": st["unchanged"],
                               "held_back_untouched": st["held_back_untouched"],
                               "transitions": {k[2:]: v for k, v in sorted(st.items()) if k.startswith("t:")}}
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
    if a.status_out:
        Path(a.status_out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.status_out).write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    print(json.dumps(summary, indent=1, default=str))
    if rc == 2 and a.alert:
        alert(summary)
    return rc


if __name__ == "__main__":
    sys.exit(main())
