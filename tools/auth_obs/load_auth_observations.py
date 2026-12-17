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
    execute_values(cur, "INSERT INTO mcp_auth_observations (endpoint, server_id, outcome, pkce_s256, "
                   "observed_at, sweep) VALUES %s ON CONFLICT (endpoint) DO UPDATE SET "
                   "server_id=EXCLUDED.server_id, outcome=EXCLUDED.outcome, pkce_s256=EXCLUDED.pkce_s256, "
                   "observed_at=EXCLUDED.observed_at, sweep=EXCLUDED.sweep "
                   "WHERE mcp_auth_observations.observed_at <= EXCLUDED.observed_at", rows, page_size=1000)
    conn.commit()
    print("upserted", len(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
