#!/usr/bin/env python3
"""identity_sync: keep server_identity (0018) current, and guard it.

One derivation (identity_rules.py), three callers:
  * the importer, right after it inserts new listings  (--apply, incremental)
  * the hourly tower task, which also catches any other writer  (--apply --check)
  * the operator: first backfill / drift report  (--full --apply | --full --dry-run)

Modes
  --apply            incremental: listings with no identity row, plus every
                     group whose canonical lost (or never had) a published tier
                     while another member has one. Whole base-key groups are
                     always recomputed together.
  --full             recompute every listing (backfill / rederive).
  --dry-run          compute and report; write nothing.
  --check            guard. Exit 2 and drop the alarm flag file when any
                     invariant fails; remove the flag when all hold.
  --report           before/after numbers (listings, identities, merged groups,
                     split-tier groups as listed vs as served).
  --from-csv PATH    offline: run the rules over a registry export (no DB).

Idempotent: a write touches only rows whose assignment changed, so a second
run reports changed=0. Writers share one advisory lock; upserts go in server_id
order. Rollback without a deploy: create IDENTITY_SYNC_OFF (KILL_FILE) so nothing
repopulates, then DELETE FROM server_identity: every id resolves to itself.

DB access follows materialize_canonical_family.py: tower-side, fly proxy,
--dsn-file. Never writes mcp_server_registry.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import identity_links  # noqa: E402
from identity_rules import CLAIM, RULES_VERSION, SCORED_TIERS, assign, base_key, parse_listing  # noqa: E402

DEFAULT_FLAG = os.environ.get("IDENTITY_GUARD_FLAG",
                              r"D:\zo\runs\identity\IDENTITY_GUARD_FIRE.json"
                              if os.name == "nt" else "/tmp/IDENTITY_GUARD_FIRE.json")
UNASSIGNED_GRACE_H = 3
MAX_GROUP = 100
INCREMENTAL_CAP = 20_000     # more unassigned listings than this = a backfill, never unattended              # an identity bigger than this is treated as an over-merge
LOCK_KEY = 7_270_018         # pg advisory lock shared by the importer hook and the hourly task
KILL_FILE = os.environ.get("IDENTITY_SYNC_OFF",
                           r"D:\zo\runs\identity\IDENTITY_SYNC_OFF" if os.name == "nt"
                           else "/tmp/IDENTITY_SYNC_OFF")

# Append-only history of every regrouping: server_identity itself keeps only the latest state.
EVENTS_FILE = os.environ.get("IDENTITY_EVENTS", r"D:\zo\runs\identity\identity_events.jsonl" if os.name == "nt"
                             else "/tmp/identity_events.jsonl")

_ROW_SQL = ("SELECT r.server_id, r.registry_source, r.url, r.name, r.metadata, r.risk_tier "
            "FROM mcp_server_registry r ")


# --------------------------------------------------------------------------- db
def pg_conn(dsn_file, port=15432):
    import psycopg2
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if os.environ.get("IDENTITY_NO_PROXY") != "1":
        from fly_token import ensure_live_proxy
        port, _ = ensure_live_proxy(port, "mcplookup-db",
                     os.path.join(os.environ.get("TEMP", "/tmp"), "_flyctl_proxy_identity.err"),
                     log=lambda m: print(m, file=sys.stderr, flush=True))
    dsn = open(dsn_file).read().strip()
    if os.environ.get("IDENTITY_NO_PROXY") != "1":
        dsn = re.sub(r"@[^/:@]+(:\d+)?/", "@127.0.0.1:%d/" % port, dsn)
        dsn = re.sub(r"host=\S+", "host=127.0.0.1", dsn)
        dsn = re.sub(r"port=\d+", "port=%d" % port, dsn)
    return psycopg2.connect(dsn)


def _listings(rows, links=None):
    links = links or {}
    return [identity_links.apply(parse_listing(*r), links) for r in rows]


def _stream(cur, sql, params=None, size=20000):
    cur.execute(sql, params or ())
    while True:
        chunk = cur.fetchmany(size)
        if not chunk:
            return
        yield from chunk


def load_all(con):
    cur = con.cursor(name="identity_all")   # server-side cursor: bounded memory
    cur.itersize = 20000
    return _listings(_stream(cur, _ROW_SQL), identity_links.load())


def load_incremental(con):
    """Rows to (re)assign: unassigned listings + groups needing a canonical re-pick,
    each expanded to its complete base-key group."""
    links = identity_links.load()
    scur = con.cursor(name="identity_new")
    scur.itersize = 5000
    new = _listings(_stream(scur, _ROW_SQL + "LEFT JOIN server_identity si ON si.server_id = r.server_id "
                                             "WHERE si.server_id IS NULL"), links)
    scur.close()
    cur = con.cursor()
    keys = {base_key(l) for l in new}
    # Listings whose proven repository was added or withdrawn since they were last assigned:
    # recompute the group they leave and the group they join.
    ids = sorted(links)
    for i in range(0, len(ids), 5000):
        cur.execute(_ROW_SQL.replace("r.risk_tier", "r.risk_tier, si.base_key, si.identity_key") + "JOIN server_identity si "
                    "ON si.server_id = r.server_id WHERE r.server_id = ANY(%s)", (ids[i:i + 5000],))
        for *row, stored, ikey in cur.fetchall():
            item = _listings([row], links)[0]
            # an unproven package sits in the group it names: proving it changes its identity, not its base key
            if base_key(item)[:700] != stored or (CLAIM in ikey) != item.unproven:
                new.append(item)
                keys |= {stored, base_key(item)}
    # Hash plan for this one query. The planner has no stats on upper(coalesce(risk_tier,'')), so
    # it guesses ~13k scored listings (real ~394k) and picks a nested loop. On prod 2026-12-21
    # that plan ran past the 900s statement_timeout (hourly ZoIdentitySync red from 20:48Z); the
    # same query with nested loops off returned the same 0 rows in 115s. RESET right after keeps
    # every later query on its normal plan; if the query fails, the caller's rollback undoes SET.
    cur.execute("SET enable_nestloop = off")
    cur.execute(
        "SELECT DISTINCT si.base_key FROM server_identity si "
        "JOIN mcp_server_registry c ON c.server_id = si.canonical_server_id "
        "WHERE upper(coalesce(c.risk_tier,'')) NOT IN ('LOW','MEDIUM','HIGH','CRITICAL') "
        "AND EXISTS (SELECT 1 FROM server_identity m JOIN mcp_server_registry mr "
        "  ON mr.server_id = m.server_id WHERE m.identity_key = si.identity_key "
        "  AND upper(coalesce(mr.risk_tier,'')) IN ('LOW','MEDIUM','HIGH','CRITICAL'))")
    keys |= {k for (k,) in cur.fetchall()}
    cur.execute("RESET enable_nestloop")
    cur.execute("SELECT DISTINCT si.base_key FROM server_identity si "
                "LEFT JOIN mcp_server_registry c ON c.server_id = si.canonical_server_id "
                "WHERE c.server_id IS NULL")
    keys |= {k for (k,) in cur.fetchall()}
    # self-heal: identities with two canonicals, and alias chains
    cur.execute("SELECT DISTINCT base_key FROM server_identity WHERE identity_key IN ("
                "SELECT identity_key FROM server_identity GROUP BY identity_key "
                "HAVING count(DISTINCT canonical_server_id) > 1)")
    keys |= {k for (k,) in cur.fetchall()}
    cur.execute("SELECT DISTINCT a.base_key FROM server_identity a JOIN server_identity c "
                "ON c.server_id = a.canonical_server_id WHERE c.canonical_server_id <> c.server_id")
    keys |= {k for (k,) in cur.fetchall()}
    if not keys:
        return new, keys
    seen = {l.server_id for l in new}
    rows = []
    klist = sorted(keys)
    for i in range(0, len(klist), 5000):
        cur.execute(_ROW_SQL + "JOIN server_identity si ON si.server_id = r.server_id "
                    "WHERE si.base_key = ANY(%s)", (klist[i:i + 5000],))
        rows += [r for r in cur.fetchall() if r[0] not in seen]
    return new + _listings(rows, links), keys


def current_canonicals(con, identity_keys=None):
    cur = con.cursor()
    cur.execute("SELECT to_regclass('server_identity') IS NOT NULL")
    if not cur.fetchone()[0]:
        return {}   # before 0018 is deployed: nothing stored yet (dry run only)
    if identity_keys is None:
        cur.execute("SELECT DISTINCT identity_key, canonical_server_id FROM server_identity")
    else:
        cur.execute("SELECT DISTINCT identity_key, canonical_server_id FROM server_identity "
                    "WHERE identity_key = ANY(%s)", (sorted(identity_keys),))
    return dict(cur.fetchall())


def _record(cur, run) -> bool:
    """Append the regroupings this write is about to make: a listing that changes group or main listing,
    or a new one that joins another. Before the commit, so no merge can happen without its history."""
    cur.execute("SELECT DISTINCT ON (n.server_id) n.server_id, s.identity_key, s.canonical_server_id, s.rule, "
                "n.identity_key, n.canonical_server_id, n.rule FROM _si_new n LEFT JOIN server_identity s USING (server_id) "
                "WHERE CASE WHEN s.server_id IS NULL THEN n.canonical_server_id <> n.server_id ELSE "
                "(s.identity_key, s.canonical_server_id) IS DISTINCT FROM (n.identity_key, n.canonical_server_id) END "
                "ORDER BY n.server_id")
    rows = cur.fetchall()
    if rows:
        _append([{"event": "regrouped", "run": run, "server_id": i, "from": k0 and {"group": k0, "main": c0, "rule": r0},
                  "to": {"group": k1, "main": c1, "rule": r1}, "rules": RULES_VERSION} for i, k0, c0, r0, k1, c1, r1 in rows])
    return bool(rows)


def _append(events):
    os.makedirs(os.path.dirname(EVENTS_FILE) or ".", exist_ok=True)
    with open(EVENTS_FILE, "a", encoding="utf-8") as f:
        f.writelines(json.dumps(e) + "\n" for e in events)
        f.flush()
        os.fsync(f.fileno())


def write(con, assignments) -> int:
    run = datetime.now(timezone.utc).isoformat()
    cur = con.cursor()
    cur.execute("CREATE TEMP TABLE IF NOT EXISTS _si_new (server_id varchar(128), base_key varchar(700), "
                "identity_key varchar(900), identity_class varchar(32), "
                "canonical_server_id varchar(128), rule varchar(32)) ON COMMIT DROP")
    buf = io.StringIO()
    w = csv.writer(buf)
    for a in sorted(assignments, key=lambda x: x.server_id):   # stable lock order
        w.writerow([a.server_id, a.base_key[:700], a.identity_key[:900], a.identity_class,
                    a.canonical_server_id, a.rule])
    buf.seek(0)
    if assignments:
        cur.copy_expert("COPY _si_new FROM STDIN WITH (FORMAT csv)", buf)
    recorded = _record(cur, run)
    cur.execute(
        "INSERT INTO server_identity AS s (server_id, base_key, identity_key, identity_class, "
        "canonical_server_id, rule) SELECT DISTINCT ON (server_id) server_id, base_key, identity_key, "
        "identity_class, canonical_server_id, rule FROM _si_new "
        "ON CONFLICT (server_id) DO UPDATE SET base_key = EXCLUDED.base_key, "
        "identity_key = EXCLUDED.identity_key, identity_class = EXCLUDED.identity_class, "
        "canonical_server_id = EXCLUDED.canonical_server_id, rule = EXCLUDED.rule, updated_at = now() "
        "WHERE (s.base_key, s.identity_key, s.identity_class, s.canonical_server_id, s.rule) "
        "IS DISTINCT FROM (EXCLUDED.base_key, EXCLUDED.identity_key, EXCLUDED.identity_class, "
        "EXCLUDED.canonical_server_id, EXCLUDED.rule)")
    n = cur.rowcount
    # identity rows whose listing left the registry (append-only, so rare)
    cur.execute("DELETE FROM server_identity si WHERE NOT EXISTS "
                "(SELECT 1 FROM mcp_server_registry r WHERE r.server_id = si.server_id)")
    n += cur.rowcount
    con.commit()
    if recorded:
        _append([{"event": "committed", "run": run}])        # a run without this line did not take effect
    return n


def sync_incremental(con) -> dict:
    """The importer hook and the hourly task: locked, incremental, idempotent."""
    if os.path.exists(KILL_FILE):
        return {"skipped": "kill switch " + KILL_FILE}
    cur = con.cursor()
    cur.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,))
    if not cur.fetchone()[0]:
        con.rollback()
        return {"skipped": "another identity sync holds the lock", "locked": True}
    try:
        cur.execute("SELECT EXISTS (SELECT 1 FROM server_identity)")
        if not cur.fetchone()[0]:
            return {"skipped": "server_identity is empty: run --full --apply (attended backfill) first"}
        cur.execute("SELECT count(*) FROM mcp_server_registry r WHERE NOT EXISTS "
                    "(SELECT 1 FROM server_identity si WHERE si.server_id = r.server_id)")
        pending = cur.fetchone()[0]
        if pending > INCREMENTAL_CAP:
            return {"skipped": f"{pending} unassigned listings > cap {INCREMENTAL_CAP}: run --full --apply"}
        ls, _ = load_incremental(con)
        n = write(con, assign(ls, current_canonicals(con)))
        return {"considered": len(ls), "changed": n}
    finally:
        con.rollback()
        cur = con.cursor()
        cur.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
        con.commit()


# --------------------------------------------------------------------------- numbers
def stats(listings, assignments) -> dict:
    tier = {l.server_id: (l.risk_tier or "").strip().upper() for l in listings}
    groups = defaultdict(list)
    canon = {}
    cls = defaultdict(int)
    for a in assignments:
        groups[a.identity_key].append(a.server_id)
        canon[a.server_id] = a.canonical_server_id
    for a in assignments:
        cls[a.identity_class] += 1
    multi = {k: v for k, v in groups.items() if len(v) > 1}

    def split(served):
        n = 0
        for v in multi.values():
            ts = {served(s) for s in v} & SCORED_TIERS
            if len(ts) > 1:
                n += 1
        return n
    scored_listings = sum(1 for t in tier.values() if t in SCORED_TIERS)
    scored_servers = sum(1 for a in assignments
                         if a.server_id == a.canonical_server_id and tier.get(a.server_id) in SCORED_TIERS)
    return {
        "rules": RULES_VERSION,
        "listings": len(listings),
        "servers": len(groups),
        "alias_listings": sum(1 for a in assignments if a.server_id != a.canonical_server_id),
        "merged_groups": len(multi),
        "scored_listings": scored_listings,
        "scored_servers": scored_servers,
        "split_tier_groups_as_listed": split(lambda s: tier.get(s, "")),
        "split_tier_groups_as_served": split(lambda s: tier.get(canon.get(s, s), "")),
        "by_class": dict(sorted(cls.items())),
    }


# --------------------------------------------------------------------------- guard
CHECKS = {
    "unassigned_listings":
        "SELECT count(*) FROM mcp_server_registry r WHERE NOT EXISTS (SELECT 1 FROM server_identity si "
        "WHERE si.server_id = r.server_id) AND coalesce(r.first_seen, now() - interval '1 day') "
        f"< now() - interval '{UNASSIGNED_GRACE_H} hours'",
    "identity_with_two_canonicals":
        "SELECT count(*) FROM (SELECT identity_key FROM server_identity GROUP BY identity_key "
        "HAVING count(DISTINCT canonical_server_id) > 1) x",
    "alias_of_alias":
        "SELECT count(*) FROM server_identity a JOIN server_identity c ON c.server_id = a.canonical_server_id "
        "WHERE c.canonical_server_id <> c.server_id",
    "canonical_missing":
        "SELECT count(*) FROM server_identity si WHERE NOT EXISTS (SELECT 1 FROM mcp_server_registry r "
        "WHERE r.server_id = si.canonical_server_id)",
    "split_tier_groups_as_served":
        "SELECT count(*) FROM (SELECT si.identity_key FROM server_identity si "
        "JOIN mcp_server_registry c ON c.server_id = si.canonical_server_id "
        "WHERE upper(c.risk_tier) IN ('LOW','MEDIUM','HIGH','CRITICAL') "
        "GROUP BY si.identity_key HAVING count(DISTINCT upper(c.risk_tier)) > 1) x",
    "identities_over_max_group":
        f"SELECT count(*) FROM (SELECT identity_key FROM server_identity GROUP BY identity_key "
        f"HAVING count(*) > {MAX_GROUP}) x",
    "unscored_canonical_with_scored_member":
        "SELECT count(*) FROM (SELECT DISTINCT si.identity_key FROM server_identity si "
        "JOIN mcp_server_registry c ON c.server_id = si.canonical_server_id "
        "JOIN mcp_server_registry m ON m.server_id = si.server_id "
        "WHERE upper(coalesce(c.risk_tier,'')) NOT IN ('LOW','MEDIUM','HIGH','CRITICAL') "
        "AND upper(coalesce(m.risk_tier,'')) IN ('LOW','MEDIUM','HIGH','CRITICAL')) x",
}
INFO = {
    "listings": "SELECT count(*) FROM mcp_server_registry",
    "servers": "SELECT count(DISTINCT coalesce(si.identity_key, 'self:' || r.server_id)) "
               "FROM mcp_server_registry r LEFT JOIN server_identity si ON si.server_id = r.server_id",
    "alias_listings": "SELECT count(*) FROM server_identity WHERE canonical_server_id <> server_id",
    "merged_groups": "SELECT count(*) FROM (SELECT identity_key FROM server_identity "
                     "GROUP BY identity_key HAVING count(*) > 1) x",
    "split_tier_groups_as_listed":
        "SELECT count(*) FROM (SELECT si.identity_key FROM server_identity si "
        "JOIN mcp_server_registry m ON m.server_id = si.server_id "
        "WHERE upper(m.risk_tier) IN ('LOW','MEDIUM','HIGH','CRITICAL') "
        "GROUP BY si.identity_key HAVING count(DISTINCT upper(m.risk_tier)) > 1) x",
    "largest_identity":
        "SELECT coalesce(max(n), 0) FROM (SELECT count(*) n FROM server_identity GROUP BY identity_key) x",
    "alias_tier_two_steps_from_canonical":
        "SELECT count(*) FROM server_identity si JOIN mcp_server_registry a ON a.server_id = si.server_id "
        "JOIN mcp_server_registry c ON c.server_id = si.canonical_server_id "
        "WHERE si.server_id <> si.canonical_server_id AND abs("
        "array_position(ARRAY['LOW','MEDIUM','HIGH','CRITICAL'], upper(a.risk_tier)) - "
        "array_position(ARRAY['LOW','MEDIUM','HIGH','CRITICAL'], upper(c.risk_tier))) >= 2",
    "public_scored_count":
        "SELECT count(*) FROM mcp_server_registry r WHERE r.risk_tier IS NOT NULL "
        "AND lower(r.risk_tier) <> 'unassessed' AND NOT EXISTS (SELECT 1 FROM server_identity si "
        "WHERE si.server_id = r.server_id AND si.canonical_server_id <> si.server_id)",
}


def run_check(con, flag_path) -> int:
    cur = con.cursor()
    cur.execute("SET statement_timeout = '300s'")
    out = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "rules": RULES_VERSION}
    fails = []
    for k, sql in CHECKS.items():
        cur.execute(sql)
        out[k] = int(cur.fetchone()[0])
        if out[k]:
            fails.append(k)
    for k, sql in INFO.items():
        cur.execute(sql)
        out[k] = int(cur.fetchone()[0])
    out["ok"] = not fails
    print(json.dumps(out))
    if fails:
        os.makedirs(os.path.dirname(flag_path) or ".", exist_ok=True)
        tmp = flag_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"count": len(fails), "scripts": [f"{k}={out[k]}" for k in fails],
                       "recipe": "server identity invariant broken: run tools/canonical/identity_sync.py "
                                 "--apply, then --check; see docs in identity_rules.py",
                       "detail": out}, f, indent=1)
        os.replace(tmp, flag_path)   # atomic: the watcher never reads half a file
        return 2
    if os.path.exists(flag_path):
        os.remove(flag_path)
    return 0


# --------------------------------------------------------------------------- offline
def from_csv(path):
    op = gzip.open if path.endswith(".gz") else open
    csv.field_size_limit(1 << 30)
    with op(path, "rt", encoding="utf-8", newline="") as f:
        rd = csv.DictReader(f)
        return [parse_listing(r.get("server_id"), r.get("registry_source"), r.get("url"),
                              r.get("name"), r.get("metadata"), r.get("risk_tier")) for r in rd]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn-file")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--from-csv")
    ap.add_argument("--flag", default=DEFAULT_FLAG)
    ap.add_argument("--out", help="write assignments/stats JSON here (offline or dry-run)")
    a = ap.parse_args(argv)

    if a.from_csv:
        t = time.time()
        ls = from_csv(a.from_csv)
        asg = assign(ls)
        s = stats(ls, asg)
        s["seconds"] = round(time.time() - t, 1)
        print(json.dumps(s, indent=1))
        if a.out:
            with open(a.out, "w", encoding="utf-8") as f:
                for x in asg:
                    f.write(json.dumps(x.__dict__) + "\n")
        return 0

    if not a.dsn_file:
        ap.error("--dsn-file is required unless --from-csv")
    con = pg_conn(a.dsn_file)
    if a.dry_run or (not a.apply):
        con.set_session(readonly=True)   # dry-run / check / report can never write
    con.cursor().execute("SET statement_timeout = '900s'")
    rc = 0
    locked_out = False
    full_lock = False
    if os.path.exists(KILL_FILE) and (a.apply or a.check):
        print(json.dumps({"skipped": "kill switch " + KILL_FILE}))
        if os.path.exists(a.flag):
            os.remove(a.flag)      # a deliberate rollback must not page every hour
        con.close()
        return 0
    if a.apply or a.dry_run:
        t = time.time()
        if not a.full and a.apply and not a.dry_run:
            res = sync_incremental(con)
            locked_out = bool(res.get("locked"))
            print(json.dumps({"mode": "incremental", **res, "seconds": round(time.time() - t, 1)}))
            ls = None
        elif a.full:
            if a.apply and not a.dry_run:
                cur = con.cursor()
                cur.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))   # before load: no race
                con.commit()
                full_lock = True
            ls = load_all(con)
            cur_c = current_canonicals(con)
        else:
            ls, _ = load_incremental(con)
            cur_c = current_canonicals(con)
    if (a.apply or a.dry_run) and ls is not None:
        asg = assign(ls, cur_c)
        res = {"mode": "full" if a.full else "incremental", "listings_considered": len(ls),
               "assignments": len(asg)}
        if a.full:
            res["stats"] = stats(ls, asg)
        if a.out:
            with open(a.out, "w", encoding="utf-8") as f:
                for x in asg:
                    f.write(json.dumps(x.__dict__) + "\n")
        if a.apply and not a.dry_run:
            try:
                res["changed"] = write(con, asg)
            finally:
                con.rollback()
                if full_lock:
                    cur = con.cursor()
                    cur.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
                    con.commit()
        res["seconds"] = round(time.time() - t, 1)
        print(json.dumps(res))
    if a.check and locked_out:
        print(json.dumps({"check": "skipped: another sync was writing; next run checks"}))
    elif a.check or a.report:
        rc = run_check(con, a.flag) if a.check else 0
        if a.report and not a.check:
            cur = con.cursor()
            out = {}
            for k, sql in {**CHECKS, **INFO}.items():
                cur.execute(sql)
                out[k] = int(cur.fetchone()[0])
            print(json.dumps(out))
    con.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
