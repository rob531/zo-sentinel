#!/usr/bin/env python3
"""Load a passive-sweep results file into mcp_auth_observations (migration 0019).

Rule: docs/prereg/AUTH_OBSERVED_LABELS_20261217.md. Dry run by default (prints outcome counts).
  python tools/auth_obs/load_auth_observations.py RESULTS.jsonl --observed-at 2026-12-17T00:21:00Z \
      --sweep mcpsec_20261217 [--dsn-file F --apply]
Upsert on endpoint (this table is ours; the registry is never touched).
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.axis_evidence import classify_probe, norm_endpoint  # noqa: E402


def rows_from(path, observed_at, sweep):
    out, bad = {}, 0
    for line in open(path, encoding="utf-8"):
        try:
            r = json.loads(line)
        except ValueError:
            bad += 1
            continue
        ep = norm_endpoint(r.get("url"))
        if not ep:
            bad += 1
            continue
        outcome, pkce = classify_probe(r)
        out[ep] = (ep, r.get("sid"), outcome, pkce, observed_at, sweep)
    return list(out.values()), bad


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("--observed-at", required=True)
    ap.add_argument("--sweep", required=True)
    ap.add_argument("--dsn-file")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=15432)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--replaced-file", help="where the rows this load overwrites are saved (default: "
                    "<results>.replaced.<sweep>.jsonl); --undo reads it")
    ap.add_argument("--undo", action="store_true", help="remove this sweep's rows and put back the rows "
                    "it overwrote, from the replaced file; with --apply")
    a = ap.parse_args(argv)
    rows, bad = rows_from(a.results, a.observed_at, a.sweep)
    c = collections.Counter((r[2], r[3]) for r in rows)
    print(json.dumps({"rows": len(rows), "bad": bad,
                      "outcomes": {f"{k[0]}{'+s256' if k[1] else ''}": n for k, n in sorted(c.items())}}))
    if not a.apply:
        print("DRY RUN")
        return 0
    import psycopg2
    from psycopg2.extras import execute_values
    dsn = open(a.dsn_file).read().strip()
    m = re.match(r"postgres(?:ql)?://([^:]+):([^@]+)@[^/]+/(\w+)", dsn)
    if a.host in ("127.0.0.1", "localhost"):
        sys.path.insert(0, os.environ.get("FLY_TOKEN_TOOLS", r"D:\zo\_wt_tier_tasks\tools"))
        from fly_token import ensure_live_proxy
        a.port, _ = ensure_live_proxy(a.port, "mcplookup-db", os.path.join(os.environ.get("TEMP", "/tmp"),
                                      "_flyctl_proxy_authobs.err"), log=lambda s: print("[proxy]", s), host=a.host)
    conn = psycopg2.connect(host=a.host, port=a.port, dbname=m.group(3), user=m.group(1),
                            password=m.group(2), connect_timeout=15)
    cur = conn.cursor()
    replaced_path = a.replaced_file or f"{a.results}.replaced.{a.sweep}.jsonl"
    if a.undo:
        return undo(conn, cur, a.sweep, replaced_path)
    # What this load is about to overwrite, saved BEFORE the write: deleting a sweep by its name
    # cannot bring back a row the upsert replaced, so the undo needs them.
    cur.execute("SELECT endpoint, server_id, outcome, pkce_s256, observed_at, sweep FROM mcp_auth_observations "
                "WHERE endpoint = ANY(%s) AND sweep <> %s", ([r[0] for r in rows], a.sweep))
    with open(replaced_path, "a", encoding="utf-8") as f:
        for ep, sid, outcome, pkce, at, sweep in cur.fetchall():
            f.write(json.dumps({"endpoint": ep, "server_id": sid, "outcome": outcome, "pkce_s256": pkce,
                                "observed_at": at.isoformat() if hasattr(at, "isoformat") else at,
                                "sweep": sweep}) + "\n")
    print("saved rows that may be overwritten to", replaced_path)
    execute_values(cur, "INSERT INTO mcp_auth_observations (endpoint, server_id, outcome, pkce_s256, "
                   "observed_at, sweep) VALUES %s ON CONFLICT (endpoint) DO UPDATE SET "
                   "server_id=EXCLUDED.server_id, outcome=EXCLUDED.outcome, pkce_s256=EXCLUDED.pkce_s256, "
                   "observed_at=EXCLUDED.observed_at, sweep=EXCLUDED.sweep "
                   "WHERE mcp_auth_observations.observed_at <= EXCLUDED.observed_at "
                   # a later probe that got no clear answer does not erase what was observed before it
                   "AND NOT (EXCLUDED.outcome = 'unclear' AND mcp_auth_observations.outcome <> 'unclear')",
                   rows, page_size=1000)
    conn.commit()
    print("upserted", len(rows))
    return 0


def undo(conn, cur, sweep, replaced_path):
    """Delete the sweep's rows, then put back every row it overwrote (newest saved copy per endpoint
    wins, and only where the endpoint is now empty)."""
    from psycopg2.extras import execute_values
    back = {}
    if os.path.exists(replaced_path):
        for line in open(replaced_path, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                back[r["endpoint"]] = (r["endpoint"], r["server_id"], r["outcome"], r["pkce_s256"],
                                       r["observed_at"], r["sweep"])
    cur.execute("DELETE FROM mcp_auth_observations WHERE sweep = %s", (sweep,))
    removed = cur.rowcount
    if back:
        execute_values(cur, "INSERT INTO mcp_auth_observations (endpoint, server_id, outcome, pkce_s256, "
                       "observed_at, sweep) VALUES %s ON CONFLICT (endpoint) DO NOTHING", list(back.values()),
                       page_size=1000)
    conn.commit()
    print(json.dumps({"removed": removed, "put_back_from_file": len(back)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
