#!/usr/bin/env python3
"""One-shot repair: restore signal_analyser verdicts that trust_synthesiser
overwrote with INSUFFICIENT.

Background (measured on Zo 2026-12-30): trust_synthesiser reads six signal
names, four of which have not been written since 2026-06-11. With only
domain_trust + supply_chain present it stamped `INSUFFICIENT` (~27.75) over
the composite verdict signal_analyser had written to mcp_server_registry
(2,991 of 5,354 rows). signal_analyser does not rewrite a row whose inputs are
unchanged, so the overwritten rows do not heal on their own.

What it does, for each registry row whose verdict is INSUFFICIENT and which
has a `composite` row in mcp_signal_scores: set trust_score to the latest
composite, verdict to the analyser's mapping of it, clear the synthesiser's
verdict_reasoning/confidence. Rows with no composite are left untouched.

DRY RUN IS THE DEFAULT. Nothing is written without --apply.

  python3 tools/repair_synthesiser_overwrites.py                  # dry run, prints the plan
  python3 tools/repair_synthesiser_overwrites.py --apply          # backup, then write
  python3 tools/repair_synthesiser_overwrites.py --undo <backup>  # restore from backup

--apply refuses unless the synthesiser's skip switch is ON, because otherwise
the synthesiser would overwrite the repair within 13 hours. All access goes
through write_service (:8772); no direct DuckDB import.
"""
import argparse
import datetime
import json
import os
import sys
from collections import Counter
from typing import Any, Dict, List, Optional

import requests

QUERY_URL = os.environ.get('WS_QUERY_URL', 'http://127.0.0.1:8772/query')
EXECUTE_URL = os.environ.get('WS_EXECUTE_URL', 'http://127.0.0.1:8772/execute')
SKIP_FLAG = os.environ.get(
    'SYNTH_SKIP_FLAG',
    '/home/workspace/zo_sentinel/data/trust_synthesiser.skip_low_input.on')
BACKUP_DIR = os.environ.get('REPAIR_BACKUP_DIR', '/home/workspace/zo_sentinel/data')
PAGE = 500
TIMEOUT = 35


def q(value: Any) -> str:
    return str(value).replace("'", "''")


def score_to_verdict(score: float) -> str:
    """Same mapping as signal_analyser.score_to_verdict (kept in step by test)."""
    if score >= 85:
        return 'TRUSTED'
    elif score >= 70:
        return 'TRUSTED_RESEARCH'
    elif score >= 50:
        return 'REVIEW'
    elif score >= 30:
        return 'HIGH_RISK'
    return 'BLOCKED'


def ws_query(sql: str) -> List[Dict[str, Any]]:
    r = requests.post(QUERY_URL, json={'sql': sql}, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json().get('rows', [])


def ws_execute(sql: str) -> None:
    r = requests.post(EXECUTE_URL, json={'sql': sql}, timeout=TIMEOUT)
    r.raise_for_status()


def fetch_overwritten() -> List[Dict[str, Any]]:
    """INSUFFICIENT registry rows, paged with an explicit LIMIT (write_service
    injects LIMIT 200 into un-limited queries)."""
    out: List[Dict[str, Any]] = []
    offset = 0
    while True:
        rows = ws_query(f"""
            SELECT server_id, trust_score, verdict, verdict_reasoning,
                   confidence, last_assessed
            FROM mcp_server_registry
            WHERE verdict = 'INSUFFICIENT'
            ORDER BY server_id
            LIMIT {PAGE} OFFSET {offset}
        """)
        out.extend(rows)
        if len(rows) < PAGE:
            return out
        offset += PAGE


def latest_composite(server_id: str) -> Optional[float]:
    rows = ws_query(f"""
        SELECT score FROM mcp_signal_scores
        WHERE server_id = '{q(server_id)}' AND signal_name = 'composite'
        ORDER BY scored_at DESC
        LIMIT 1
    """)
    if not rows or rows[0].get('score') is None:
        return None
    return float(rows[0]['score'])


def plan() -> List[Dict[str, Any]]:
    changes = []
    for row in fetch_overwritten():
        comp = latest_composite(row['server_id'])
        if comp is None:
            continue
        changes.append({'before': row, 'new_trust_score': comp,
                        'new_verdict': score_to_verdict(comp)})
    return changes


def sql_lit(value: Any) -> str:
    if value is None:
        return 'NULL'
    if isinstance(value, (int, float)):
        return repr(value)
    return f"'{q(value)}'"


def apply(changes: List[Dict[str, Any]], backup_path: str) -> int:
    with open(backup_path, 'w', encoding='utf-8') as fh:
        for c in changes:
            fh.write(json.dumps(c['before'], default=str) + '\n')
        fh.flush()
        os.fsync(fh.fileno())
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    done = 0
    for c in changes:
        sid = c['before']['server_id']
        # The WHERE re-checks the verdict so a row another writer has already
        # fixed since the plan was made is not touched.
        ws_execute(f"""
            UPDATE mcp_server_registry
            SET trust_score = {c['new_trust_score']!r},
                verdict = '{q(c['new_verdict'])}',
                verdict_reasoning = NULL, confidence = NULL,
                last_assessed = '{now}'
            WHERE server_id = '{q(sid)}' AND verdict = 'INSUFFICIENT'
        """)
        done += 1
    return done


def undo(backup_path: str) -> int:
    done = 0
    with open(backup_path, encoding='utf-8') as fh:
        for line in fh:
            if not line.strip():
                continue
            b = json.loads(line)
            ws_execute(f"""
                UPDATE mcp_server_registry
                SET trust_score = {sql_lit(b.get('trust_score'))},
                    verdict = {sql_lit(b.get('verdict'))},
                    verdict_reasoning = {sql_lit(b.get('verdict_reasoning'))},
                    confidence = {sql_lit(b.get('confidence'))},
                    last_assessed = {sql_lit(b.get('last_assessed'))}
                WHERE server_id = '{q(b['server_id'])}'
            """)
            done += 1
    return done


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--apply', action='store_true', help='write the repair (default: dry run)')
    ap.add_argument('--undo', metavar='BACKUP', help='restore rows from a backup file')
    ap.add_argument('--json', metavar='PATH', help='also write the full plan as JSON lines')
    args = ap.parse_args(argv)

    if args.undo:
        n = undo(args.undo)
        print(f"UNDO: restored {n} rows from {args.undo}")
        return 0

    changes = plan()
    moves = Counter(c['new_verdict'] for c in changes)
    print(f"rows currently INSUFFICIENT with an analyser composite: {len(changes)}")
    for verdict, n in moves.most_common():
        print(f"  INSUFFICIENT -> {verdict}: {n}")
    if args.json:
        with open(args.json, 'w', encoding='utf-8') as fh:
            for c in changes:
                fh.write(json.dumps(c, default=str) + '\n')
        print(f"plan written to {args.json}")

    if not args.apply:
        print("DRY RUN: nothing written. Re-run with --apply to write.")
        return 0

    if not os.path.exists(SKIP_FLAG):
        print(f"REFUSED: synthesiser skip switch is off ({SKIP_FLAG} missing); "
              "the synthesiser would overwrite this repair. Turn it on first.",
              file=sys.stderr)
        return 3

    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup_path = os.path.join(BACKUP_DIR, f'synthesiser_overwrite_repair.bak.{stamp}.jsonl')
    n = apply(changes, backup_path)
    print(f"APPLIED: {n} rows updated. Backup: {backup_path}")
    print(f"Undo: python3 tools/repair_synthesiser_overwrites.py --undo {backup_path}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
