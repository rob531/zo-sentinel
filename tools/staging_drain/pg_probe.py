#!/usr/bin/env python3
"""Probe staged routers on Postgres at production scale, before promotion.

The promoter's contract and census.mount_probe both run on an empty in-memory SQLite, so
they pass routers that cannot work in production. On 2026-12-22, 50 services had passed
both; on a migrated Postgres holding 657,864 servers, 5 of them returned 500 (max(boolean),
age(integer), a model with no migration, a datetime where the response wants a string) and
two needed over 2 GB of memory for one request.

    createdb probe && export DATABASE_URL=postgresql://postgres@127.0.0.1:5432/probe
    python -m alembic upgrade head
    python tools/staging_drain/pg_probe.py --seed                  # about a minute
    python tools/staging_drain/pg_probe.py NAME [NAME ...]         # exit 1 if any fails

--seed writes synthetic rows, so only a database on this machine is accepted. The response
bodies still need reading: this does not notice a public route that shows private data.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MAX_SECONDS = 1.0
MAX_MB = 100
SERVERS = 657864

SEED = f"""
insert into mcp_server_registry(server_id, name, registry_source, url, description, trust_score,
    verdict, confidence, last_assessed, first_seen, last_seen, last_scanned, scan_count, risk_tier)
select 'srv-'||i, 'server '||(i%400000), 'src'||(i%12), 'https://h'||i||'.example/mcp',
    repeat('d', 120), (i*7)%100,
    (array['unknown','TRUSTED_RESEARCH','CAUTION_LIMITED',null])[1+i%4], 0.5,
    now()-(i%90)*interval '1 day', now()-(i%200)*interval '1 day', now()-(i%30)*interval '1 day',
    now()-(i%60)*interval '1 day', i%5, (array['LOW','MEDIUM','HIGH','CRITICAL','unassessed'])[1+i%5]
from generate_series(1, {SERVERS}) i;
insert into mcp_llm_axis_scores(server_id, axis_name, label, label_index, p_top, p_critical,
    p_danger, escalated, decision_rule_version, model_version, scored_at)
select 'srv-'||i, a, 'LOW', 0, 0.8, 0.1, 0.1, i%9=0, 'r1', 'v5', now()-(i%60)*interval '1 day'
from generate_series(1, {SERVERS}) i, unnest(array['overall_risk','auth_strength',
    'capability_breadth','data_sensitivity','network_egress','maintainer_trust','exploit_surface']) a;
insert into vuln_advisories(id, feed, summary, severity, ecosystem, package, source_url, published_at)
select 'GHSA-'||i, 'osv', 's', (array['LOW','MODERATE','HIGH','CRITICAL'])[1+i%4], 'npm', 'p'||i,
    'https://a.example', now()-(i%700)*interval '1 day' from generate_series(0, 19999) i;
insert into vuln_links(advisory_id, server_id, match_basis, match_value, match_confidence, linked_at)
select 'GHSA-'||(i%20000), 'srv-'||i, (array['package','repo','name'])[1+i%3], 'p', 0.8,
    now()-(i%60)*interval '1 day' from generate_series(1, 100000) i;
insert into threat_intel_refs(indicator_type, indicator_value, pulse_id, pulse_name, pulse_created,
    is_aggregator, source, source_url, fetched_at)
select (array['domain','IPv4','hostname'])[1+i%3], 'v'||i, 'p'||(i%3000), 'Pulse', now(), i%5=0,
    'otx', 'https://a.example', now()-(i%60)*interval '1 day' from generate_series(1, 50000) i;
insert into cadence_job_runs(job, status, started_at, finished_at, rows_affected)
select 'job'||(i%25), (array['ok','ok','ok','error'])[1+i%4], now()-i*interval '10 min',
    now()-i*interval '10 min'+interval '40 s', i%100 from generate_series(1, 20000) i;
insert into mcp_score_disputes(server_id, submitted_by, proposed_overall_risk, reason_category,
    explanation, status, created_at)
select 'srv-'||i, 'user_'||i, 'LOW', 'wrong_axis', 'text', 'pending', now()-i*interval '1 day'
from generate_series(1, 40) i;
analyze;
"""

# One interpreter per service, so peak memory is that service's own.
_CHILD = r"""
import importlib, json, re, resource, sys, time
from fastapi import FastAPI
from fastapi.testclient import TestClient
router = importlib.import_module(sys.argv[1]).router
app = FastAPI()
app.include_router(router)
client = TestClient(app)
rss = lambda: resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
base, out = rss(), []
for r in router.routes:
    if "GET" not in (getattr(r, "methods", None) or ()):
        continue
    path = re.sub(r"\{server_id[^}]*\}", "srv-1", r.path)
    if any(p.name == "server_id" for p in r.dependant.query_params):
        path += "?server_id=srv-1"
    path = re.sub(r"\{[^}]*\}", "1", path)
    t = time.time()
    try:
        resp = client.get(path)
        status, detail = resp.status_code, resp.text[:200]
    except Exception as exc:
        status, detail = 500, ("%s: %s" % (type(exc).__name__, exc))[:200]
    out.append({"path": path, "status": status, "seconds": round(time.time() - t, 2), "detail": detail})
print(json.dumps({"mb": rss() - base, "routes": out}))
"""


def judge(result):
    """Reasons to hold a service, from one child's measurements. Empty list = pass."""
    reasons = []
    if not result["routes"]:
        reasons.append("no GET route to probe")
    for r in result["routes"]:
        if r["status"] >= 500:
            reasons.append("GET %s -> %d %s" % (r["path"], r["status"], r["detail"]))
        elif r["status"] == 422:
            reasons.append("GET %s -> 422: not exercised, probe it by hand" % r["path"])
        elif r["seconds"] > MAX_SECONDS:
            reasons.append("GET %s took %.1fs (limit %.1fs)" % (r["path"], r["seconds"], MAX_SECONDS))
    if result["mb"] > MAX_MB:
        reasons.append("grew by %d MB (limit %d MB)" % (result["mb"], MAX_MB))
    return reasons


def probe(name):
    tree = "active" if os.path.isdir(os.path.join(ROOT, "services", "active", name)) else "staged"
    try:
        proc = subprocess.run(
            [sys.executable, "-W", "ignore", "-c", _CHILD, "services.%s.%s.router" % (tree, name)],
            cwd=ROOT, capture_output=True, text=True, timeout=90,
            env={**os.environ, "PYTHONPATH": ROOT, "REQUEST_STATEMENT_TIMEOUT_MS": "20000"})
    except subprocess.TimeoutExpired:
        return name, None, ["probe timed out after 90s"]
    if proc.returncode != 0:
        return name, None, ["probe failed: " + (proc.stderr.strip().splitlines() or ["no output"])[-1][:200]]
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    return name, result, judge(result)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("names", nargs="*", metavar="NAME")
    ap.add_argument("--seed", action="store_true", help="fill the migrated, empty database first")
    args = ap.parse_args(argv)

    url = urlsplit(os.environ.get("DATABASE_URL", ""))
    if not url.scheme.startswith("postgres") or url.hostname not in ("127.0.0.1", "localhost", "::1"):
        print("refusing: DATABASE_URL must be a Postgres database on this machine")
        return 2
    if args.seed:
        import psycopg
        dsn = re.sub(r"^postgres(ql)?(\+\w+)?://", "postgresql://", os.environ["DATABASE_URL"])
        with psycopg.connect(dsn, autocommit=True) as conn:
            if conn.execute("select exists(select 1 from mcp_server_registry)").fetchone()[0]:
                print("refusing: mcp_server_registry already has rows")
                return 2
            conn.execute(SEED)
        print("seeded %d servers" % SERVERS)

    held = 0
    with ThreadPoolExecutor(2) as pool:
        for name, result, reasons in pool.map(probe, args.names):
            held += bool(reasons)
            worst = max((r["seconds"] for r in result["routes"]), default=0) if result else 0
            print("[%s] %s  %.2fs  %s MB" % ("HOLD" if reasons else "PASS", name, worst,
                                             result["mb"] if result else "?"))
            for reason in reasons:
                print("        " + reason)
    return 1 if held else 0


if __name__ == "__main__":
    sys.exit(main())
