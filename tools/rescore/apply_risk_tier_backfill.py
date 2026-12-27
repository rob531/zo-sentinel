#!/usr/bin/env python3
"""apply_risk_tier_backfill.py -- make mcp_server_registry.risk_tier equal the SERVED tier.

REGISTRY-TIER-RESYNC (2026-12-13). Until this version the script stamped the registry from ONE pinned
model_version (`--model-version`, default v3.0_40974559, passed by weekly_rescore's ph_backfill) with
its own rule (escalated CRITICAL, else the raw overall_risk label) and no trust_gate, while the public
page derives its tier from the server's NEWEST model_version + trust_gate. The weekly wave of
2026-12-08 re-stamped 403,451 rows from v3.0 over newer v5/v3.4/v6c scores: 63,155 registry rows
disagreed with their page (sitemap, search ranking, exports and the dataset read the registry).

Now the registry is a cache of the served tier, derived by served_tier.registry_target(), the same
function the page uses (app/public_pages.load_public_view -> served_tier.published_tier):
  * newest model_version per server, picked exactly as the serving read picks it
    (scored_at DESC, restricted to SERVING_FULL_MODEL_ALLOWLIST when that env is armed);
  * trust_gate cap (verified publisher -> MEDIUM), no escalation override (the page has none);
  * no score at all -> 'unassessed';
  * held-back agent-payments pool (labels hidden publicly, not hybrid-released) -> NOT TOUCHED;
  * too few axes checked (rating_evidence.py) -> 'UNRATED', only while unrated_on(). Off by default:
    the reads and the result are then exactly as before.

Properties:
  * version-agnostic: --model-version is accepted for the weekly caller and IGNORED;
  * idempotent: only rows whose value differs are written, guarded by the value read
    (UPDATE ... WHERE risk_tier IS NOT DISTINCT FROM <old>), so a second run writes 0 rows;
  * reversible: --apply writes <out>/rollback_<utc>.sql (restores every changed row) BEFORE writing;
  * never writes mcp_llm_axis_scores or anything the page reads for its tier: served scores unchanged;
  * last_assessed is left as it is.
  * --served-model-version (opt-in, r11-255) also writes mcp_server_registry.served_model_version =
    the model_version this run just read as the server's served one (the same `lm` pick), with the
    same CAS guard and its own rollback lines. If the column does not exist yet (migration 0023 not
    served) it writes nothing and reports served_mv.column = "absent"; the tier pass is unchanged.
DEFAULT IS DRY-RUN; pass --apply to write.

Usage:
    python tools/rescore/apply_risk_tier_backfill.py --dsn-file <path> [--apply]
        [--since-hours N] [--out DIR] [--json]
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Iterable, Iterator, Optional

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import rating_evidence as R  # noqa: E402
import served_tier as ST  # noqa: E402
from trust_gating_override import reported, reported_server_ids  # noqa: E402

CHUNKS = 48
# Same bound as the drift guard. 120s was too tight when the live app's own count(*) scans hold the DB
# IO-bound: on 2026-12-15 a 3h-window dry run took 126s in all and a 24h one was cancelled at 120s.
STATEMENT_TIMEOUT_S = 600.0

# One session-level advisory lock for every heavy registry-tier pass: hourly sync, weekly backfill and
# drift guard. iter_rows() refuses to run without it, so a modified copy of the guard that imports this
# module cannot skip it by accident. Distinct from identity_sync.LOCK_KEY (7_270_018) and the app's keys.
TIER_LOCK_KEY = 7_270_019
LOCK_POLL_S = 15.0
FULL_LOCK_WAIT_S = 3600.0      # weekly backfill: its caller allows 7200s in all
EXIT_LOCKED = 4                # a full pass that never got the lock did NOT run: never report success


class TierLockBusy(RuntimeError):
    """Another tier sync / backfill / guard holds TIER_LOCK_KEY."""


# ---------------------------------------------------------------------------- pure core (unit-tested)
def plan_row(server_id: str, name, description, url, current: Optional[str],
             model_version: Optional[str], overall: Optional[str], maintainer: Optional[str],
             withhold: bool = False):
    """(target, change) for one registry row. target None = held back (leave untouched);
    change is (server_id, old, new) when the stored value must change, else None.
    withhold: this server is in withheld(), so a tier becomes UNRATED."""
    labels = {}
    if overall:
        labels["overall_risk"] = overall
    if maintainer:
        labels["maintainer_trust"] = maintainer
    target = ST.registry_target(model_version, labels, url, name, description)
    if target is None:
        return None, None
    if withhold and target in ST.TIERS:
        target = R.UNRATED
    if current == target:          # exact: a lowercase 'high' is rewritten to 'HIGH' (Argon cond. 1)
        return target, None
    return target, (server_id, current, target)


def transition(old: Optional[str], new: str) -> str:
    return f"{ST.norm_registry_tier(old)}->{ST.norm_registry_tier(new)}"


def plan(rows: Iterable[tuple], held: frozenset = frozenset()) -> tuple[list, Counter]:
    """rows: (server_id, name, description, url, risk_tier, model_version, overall, maintainer).
    held: the ids withheld() returned for these rows."""
    changes, stats = [], Counter()
    for r in rows:
        target, ch = plan_row(*r, withhold=r[0] in held)
        if target is None:
            stats["held_back_untouched"] += 1
        elif ch is None:
            stats["unchanged"] += 1
        else:
            changes.append(ch)
            stats["changed"] += 1
            stats["t:" + transition(ch[1], ch[2])] += 1
    return changes, stats


def plan_served_mv(rows: Iterable[tuple]) -> list:
    """rows: the 9-column rows read with with_smv=True (... model_version at [5], stored
    served_model_version at [8]). (server_id, old, new) for every row whose stored value differs
    from the model_version this read picked as served. NULL picked (no allowlisted score) is written
    as NULL: the column states the served model, and a server with none has none."""
    out = []
    for r in rows:
        sid, picked, stored = r[0], r[5], r[8]
        if stored != picked:
            out.append((sid, stored, picked))
    return out


def served_mv_column_present(cur) -> bool:
    """True when migration 0023 is applied on this database (read, never assumed)."""
    # Resolve the table the way this session's queries do (search_path), not by a schema guess.
    cur.execute("SELECT 1 FROM pg_attribute WHERE attrelid = to_regclass('mcp_server_registry') "
                "AND attname = 'served_model_version' AND NOT attisdropped")
    return cur.fetchone() is not None


def rollback_sql(changes: list, column: str = "risk_tier") -> str:
    def lit(v):
        return "NULL" if v is None else "'" + str(v).replace("'", "''") + "'"
    assert column in ("risk_tier", "served_model_version")
    out = [f"-- rollback for apply_risk_tier_backfill (restores {column} only where it still holds our value)",
           "BEGIN;"]
    for sid, old, new in changes:
        out.append(f"UPDATE mcp_server_registry SET {column} = {lit(old)} "
                   f"WHERE server_id = {lit(sid)} AND {column} IS NOT DISTINCT FROM {lit(new)};")
    out.append("COMMIT;")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------- DB
LOCAL_HOSTS = ("127.0.0.1", "localhost")


def _live_port(a, ensure=None):
    """The port to connect on: one PostgreSQL actually answers through.

    On 2026-12-13 the tower's proxy on 15432 kept listening with a dead tunnel after a reboot, and again
    when the flyctl agent it leaned on went away, so connects were accepted then dropped. Only for a
    local proxy (a.host 127.0.0.1/localhost) and unless --no-proxy-check: fly_token.ensure_live_proxy
    reuses the port if PostgreSQL answers, else leaves the half-dead proxy alone (it is not ours) and
    starts a fresh one on the next free port. The fresh proxy outlives this run, so the next run reuses it."""
    if getattr(a, "no_proxy_check", False) or a.host not in LOCAL_HOSTS:
        return a.port
    if ensure is None:
        tools = str(Path(__file__).resolve().parents[1])
        if tools not in sys.path:
            sys.path.insert(0, tools)
        from fly_token import ensure_live_proxy as ensure
    err = os.path.join(os.environ.get("TEMP", "/tmp"), "_flyctl_proxy_registry_tier.err")
    port, _ = ensure(a.port, getattr(a, "fly_app", "mcplookup-db"), err,
                     log=lambda m: print(f"[proxy] {m}", file=sys.stderr, flush=True), host=a.host)
    if port != a.port:
        print(f"[proxy] using live proxy on {port} instead of {a.port}", file=sys.stderr, flush=True)
    return port


def _connect(a, ensure=None):
    import psycopg2
    dsn = open(a.dsn_file).read().strip()
    m = re.match(r"postgres(?:ql)?://([^:]+):([^@]+)@[^/]+/(\w+)", dsn)
    if not m:
        raise SystemExit("FATAL: unparseable DSN")
    a.port = _live_port(a, ensure)
    conn = psycopg2.connect(host=a.host, port=a.port, dbname=m.group(3), user=m.group(1),
                            password=m.group(2), connect_timeout=15)
    if not a.apply:
        conn.set_session(readonly=True)
    return conn


ALLOWLIST_FILE = Path(__file__).resolve().parent / "serving_allowlist.txt"


def _allowlist_from_file(path: Path = ALLOWLIST_FILE) -> Optional[list]:
    """The checked-in copy of Fly's SERVING_FULL_MODEL_ALLOWLIST: one model_version per line, '#'
    comments. Missing or empty -> None (no filter), the same meaning as an unset env var."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    out = []
    for line in text.splitlines():
        v = line.split("#", 1)[0].strip()
        if v and v not in out:
            out.append(v)
    return out or None


def _allowlist() -> Optional[list]:
    """The model_versions the live site serves. One setting for every tower reader of the served
    tier (the weekly rescore's backfill step, the hourly sync, the drift guard): the env var when set
    (same parser as the Fly app), else tools/rescore/serving_allowlist.txt. The Fly app never reads that file (its serving read,
    serving_model_allowlist(), is env-only), so it can never change what Fly serves; when Fly's env and
    this file disagree, the guard's planner_vs_live_mismatch reports it."""
    try:
        from serving_model_allowlist import serving_model_allowlist
        env = serving_model_allowlist()
    except ImportError:
        env = None
    return env if env is not None else _allowlist_from_file()


UNRATED_FILE = Path(__file__).resolve().parent / "unrated_display.txt"


def unrated_on(path: Path = UNRATED_FILE) -> bool:
    """Whether the live site shows "Unrated". The env var when set (same name as on Fly), else the
    checked-in file, like _allowlist(): the scheduled tasks' environment cannot be edited easily.
    Fly never reads the file. If the two disagree, the guard's planner_vs_live_mismatch reports it."""
    if os.environ.get(R.ENV_SWITCH) is not None:
        return R.enabled()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    return "1" in (line.split("#", 1)[0].strip() for line in lines)


_BATCH = 5000
# Most answers a server can have, out of every axis, and still be too thin under some kind.
_MAX_THIN = max(n for n in range(len(R.RATED_AXES) + 1) if n / len(R.RATED_AXES) < R.MIN_CONFIDENCE)
_THIN_SQL = """
SELECT w.server_id FROM unnest(%s::text[], %s::text[]) AS w(server_id, model_version)
LEFT JOIN mcp_llm_axis_scores s ON s.server_id = w.server_id AND s.model_version = w.model_version
  AND s.axis_name = ANY(%s) AND upper(btrim(coalesce(s.label, ''))) <> ALL(%s)
GROUP BY w.server_id HAVING count(s.server_id) <= %s"""
_LABELS_SQL = """
SELECT s.server_id, s.axis_name, s.label FROM unnest(%s::text[], %s::text[]) AS w(server_id, model_version)
JOIN mcp_llm_axis_scores s ON s.server_id = w.server_id AND s.model_version = w.model_version
WHERE s.axis_name = ANY(%s) AND s.label IS NOT NULL"""


def withheld(cur, rows: Iterable[tuple]) -> frozenset:
    """The servers in `rows` whose rating the public page withholds. No query unless unrated_on().

    Same answer as app/rating_view.published. A cheap first pass keeps only servers that could be too
    thin (our own checks can only add to the count), so the details are read for a few percent of rows."""
    if not unrated_on():
        return frozenset()
    from app import axis_evidence as AE, rating_view as RV
    rated = {r[0]: r for r in rows if plan_row(*r)[0] in ST.TIERS and reported(r[3]) is None}
    ids, out = sorted(rated), set()
    axes, blanks = list(R.RATED_AXES), ["", *sorted(set(R.NO_ANSWER.values()))]
    for i in range(0, len(ids), _BATCH):
        part = ids[i:i + _BATCH]
        cur.execute(_THIN_SQL, (part, [rated[s][5] for s in part], axes, blanks, _MAX_THIN))
        thin = {r[0] for r in cur.fetchall()}
        thin |= {s for s in part if not R.has_description(rated[s][2], rated[s][1])}
        if not thin:
            continue
        cand = sorted(thin)
        labels = {s: {} for s in cand}
        cur.execute(_LABELS_SQL, (cand, [rated[s][5] for s in cand], axes))
        for sid, axis, label in cur.fetchall():
            labels[sid][axis] = label
        cur.execute("SELECT server_id, registry_source, metadata FROM mcp_server_registry "
                    "WHERE server_id = ANY(%s)", (cand,))
        reg = {s: (src, meta) for s, src, meta in cur.fetchall()}
        cur.execute("SELECT server_id, unauth_access FROM mcp_unauth_access WHERE server_id = ANY(%s)", (cand,))
        exposure = dict(cur.fetchall())
        endpoints = {s: AE.listing_endpoints(rated[s][3], reg[s][1]) for s in cand if s in reg}
        cur.execute("SELECT server_id, endpoint, outcome, pkce_s256, observed_at FROM mcp_auth_observations "
                    "WHERE server_id = ANY(%s) OR endpoint = ANY(%s) ORDER BY observed_at DESC",
                    (cand, sorted({e for eps in endpoints.values() for e in eps})))
        by_id, by_endpoint = {}, {}
        for sid, endpoint, *obs in cur.fetchall():       # newest first, so the first one wins
            by_id.setdefault(sid, obs)
            by_endpoint.setdefault(endpoint, obs)
        for s, eps in endpoints.items():
            obs = by_id.get(s) or max((by_endpoint[e] for e in eps if e in by_endpoint),
                                      key=lambda o: o[2], default=None)
            _, name, description, url = rated[s][:4]
            if RV.evidence_from(reg[s][0], name, url, description, reg[s][1], labels[s], obs,
                                exposure.get(s))["too_thin"]:
                out.add(s)
    if out:                                              # a confirmed serious fault keeps its tier
        cur.execute("SELECT DISTINCT l.server_id FROM vuln_links l JOIN vuln_advisories a ON a.id = l.advisory_id "
                    "WHERE l.server_id = ANY(%s) AND l.match_confidence >= 1.0 AND a.severity = 'CRITICAL'",
                    (sorted(out),))
        out -= {r[0] for r in cur.fetchall()}
    return frozenset(out)


def _new_evidence_ids(cur, since: _dt.datetime) -> set:
    """Servers whose evidence changed since `since` without a new score: a check of ours, a linked
    advisory, or a sign-in check that has just grown too old to count."""
    from app.axis_evidence import OBS_MAX_AGE_DAYS
    old = _dt.timedelta(days=OBS_MAX_AGE_DAYS + 1)
    now = _dt.datetime.utcnow()
    cur.execute("SELECT server_id FROM mcp_auth_observations WHERE server_id IS NOT NULL "
                "AND (observed_at > %s OR observed_at BETWEEN %s AND %s) "
                "UNION SELECT server_id FROM mcp_unauth_access WHERE updated_at > %s "
                "UNION SELECT server_id FROM vuln_links WHERE linked_at > %s",
                (since, since - old, now - old, since, since))
    return {r[0] for r in cur.fetchall()}


_SELECT = """
WITH reg AS (
  SELECT server_id, name, description, url, risk_tier FROM mcp_server_registry WHERE {where}),
lm AS (
  SELECT DISTINCT ON (s.server_id) s.server_id, s.model_version
  FROM mcp_llm_axis_scores s JOIN reg USING (server_id)
  {mv_filter}
  ORDER BY s.server_id, s.scored_at DESC NULLS LAST, s.model_version DESC)
SELECT reg.server_id, reg.name, reg.description, reg.url, reg.risk_tier, lm.model_version,
       o.label, m.label
FROM reg
LEFT JOIN lm ON lm.server_id = reg.server_id
LEFT JOIN mcp_llm_axis_scores o ON o.server_id = lm.server_id AND o.model_version = lm.model_version
                                AND o.axis_name = 'overall_risk'
LEFT JOIN mcp_llm_axis_scores m ON m.server_id = lm.server_id AND m.model_version = lm.model_version
                                AND m.axis_name = 'maintainer_trust'
"""


def _select_sql(with_smv: bool) -> str:
    """_SELECT, or with with_smv the same read plus reg.served_model_version as a 9th column.
    The 8-column read is what the drift guard and the tier plan use, and it stays byte-identical."""
    if not with_smv:
        return _SELECT
    s = _SELECT.replace("SELECT server_id, name, description, url, risk_tier FROM mcp_server_registry",
                        "SELECT server_id, name, description, url, risk_tier, served_model_version "
                        "FROM mcp_server_registry", 1)
    s = s.replace("       o.label, m.label\n", "       o.label, m.label, reg.served_model_version\n", 1)
    assert s.count("served_model_version") == 2, "the _SELECT shape changed: update _select_sql"
    return s


def prepare_session(conn, timeout_s: float) -> None:
    """Arm the server-side limits and COMMIT them: a plain SET is undone by a later rollback.

    statement_timeout makes PostgreSQL itself cancel a long query. client_connection_check_interval
    makes it also notice that this process is gone (killed, timed out by its caller) and stop the query
    it left behind, which releases the tier lock too. Servers without that setting are tolerated."""
    cur = conn.cursor()
    cur.execute(f"SET statement_timeout = {int(timeout_s * 1000)}")
    conn.commit()
    try:
        cur.execute("SET client_connection_check_interval = '10s'")
        conn.commit()
    except Exception:  # noqa: BLE001 -- optional hardening; statement_timeout still bounds the query
        conn.rollback()


def try_tier_lock(conn) -> bool:
    cur = conn.cursor()
    cur.execute("SELECT pg_try_advisory_lock(%s)", (TIER_LOCK_KEY,))
    got = bool(cur.fetchone()[0])
    conn.commit()                  # the lock is session-level; do not sit in a transaction while waiting
    return got


def take_tier_lock(conn, wait_s: float = 0.0, sleep=time.sleep, clock=time.monotonic) -> None:
    """Take the shared tier lock, polling for up to wait_s seconds. Raises TierLockBusy."""
    end = clock() + wait_s
    while not try_tier_lock(conn):
        left = end - clock()
        if left <= 0:
            raise TierLockBusy(f"tier lock {TIER_LOCK_KEY} is held by another tier sync, backfill or guard")
        sleep(min(LOCK_POLL_S, left))


def release_tier_lock(conn) -> None:
    cur = conn.cursor()
    cur.execute("SELECT pg_advisory_unlock(%s)", (TIER_LOCK_KEY,))
    conn.commit()


def iter_rows(cur, since_hours: Optional[float], with_smv: bool = False) -> Iterator[list]:
    """Yield batches of registry rows joined to their newest model_version labels.

    Needs the tier lock. Taking it here again is free for a session that already holds it (advisory
    locks stack) and raises TierLockBusy for one that does not while another pass is running."""
    cur.execute("SELECT pg_try_advisory_lock(%s)", (TIER_LOCK_KEY,))
    if not cur.fetchone()[0]:
        raise TierLockBusy(f"tier lock {TIER_LOCK_KEY} is held by another tier sync, backfill or guard")
    try:
        yield from _iter_rows(cur, since_hours, with_smv)
    finally:
        try:
            cur.execute("SELECT pg_advisory_unlock(%s)", (TIER_LOCK_KEY,))
        except Exception:  # noqa: BLE001 -- failed transaction or dead session: closing releases it
            pass


def _iter_rows(cur, since_hours: Optional[float], with_smv: bool = False) -> Iterator[list]:
    allow = _allowlist()
    sql = _select_sql(with_smv)
    mv_filter, mv_params = ("WHERE s.model_version = ANY(%s)", [allow]) if allow else ("", [])
    if since_hours is not None:
        since = _dt.datetime.utcnow() - _dt.timedelta(hours=since_hours)
        cur.execute("SELECT DISTINCT server_id FROM mcp_llm_axis_scores WHERE scored_at > %s", (since,))
        # Listings named in a published report change tier without a new score.
        ids = {r[0] for r in cur.fetchall()} | reported_server_ids()
        if unrated_on():
            ids |= _new_evidence_ids(cur, since)
        ids = sorted(ids)
        for i in range(0, len(ids), 5000):
            cur.execute(sql.format(where="server_id = ANY(%s)", mv_filter=mv_filter),
                        [ids[i:i + 5000]] + mv_params)
            yield cur.fetchall()
        return
    cur.execute("SELECT server_id FROM mcp_server_registry ORDER BY server_id")
    ids = [r[0] for r in cur.fetchall()]
    edges = [None] + [ids[i * len(ids) // CHUNKS] for i in range(1, CHUNKS)] + [None]
    for lo, hi in zip(edges, edges[1:]):
        conds, params = [], []
        if lo is not None:
            conds.append("server_id >= %s"); params.append(lo)
        if hi is not None:
            conds.append("server_id < %s"); params.append(hi)
        cur.execute(sql.format(where=" AND ".join(conds) or "TRUE", mv_filter=mv_filter),
                    params + mv_params)
        yield cur.fetchall()


def run(a) -> dict:
    conn = _connect(a)
    try:
        return _run(a, conn)
    finally:
        conn.close()               # also releases the tier lock


def _run(a, conn) -> dict:
    prepare_session(conn, a.statement_timeout_s)
    incremental = a.since_hours is not None
    wait_s = a.lock_wait_s if a.lock_wait_s is not None else (0.0 if incremental else FULL_LOCK_WAIT_S)
    take_tier_lock(conn, wait_s)
    cur = conn.cursor()
    want_smv = bool(getattr(a, "served_model_version", False))
    with_smv = want_smv and served_mv_column_present(cur)
    changes, stats, smv_changes = [], Counter(), []
    for batch in iter_rows(cur, a.since_hours, with_smv):
        if with_smv:
            smv_changes += plan_served_mv(batch)
            batch = [r[:8] for r in batch]
        ch, st = plan(batch, withheld(cur, batch))
        changes += ch
        stats.update(st)
    if not a.apply:
        conn.rollback()
    report = {"mode": "apply" if a.apply else "dry-run", "since_hours": a.since_hours,
              "allowlist": _allowlist(), "ignored_model_version_arg": a.model_version,
              "rows_seen": stats["changed"] + stats["unchanged"] + stats["held_back_untouched"],
              "changed": stats["changed"], "unchanged": stats["unchanged"],
              "held_back_untouched": stats["held_back_untouched"],
              "transitions": {k[2:]: v for k, v in sorted(stats.items()) if k.startswith("t:")}}
    if want_smv:
        report["served_mv"] = {"column": "present" if with_smv else "absent",
                               "changed": len(smv_changes)}
    if a.apply and changes:
        out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
        stamp = _dt.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        rb = out / f"rollback_{stamp}.sql"
        rb.write_text(rollback_sql(changes), encoding="utf-8")       # written BEFORE any UPDATE
        report["rollback_sql"] = str(rb)
        from psycopg2.extras import execute_batch
        written = 0
        for i in range(0, len(changes), 2000):
            part = changes[i:i + 2000]
            execute_batch(cur, "UPDATE mcp_server_registry SET risk_tier = %s "
                               "WHERE server_id = %s AND risk_tier IS NOT DISTINCT FROM %s",
                          [(new, sid, old) for sid, old, new in part], page_size=500)
            conn.commit()
            written += len(part)
        report["written"] = written
    if a.apply and smv_changes:
        from psycopg2.extras import execute_batch
        out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
        stamp = _dt.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        rb = out / f"rollback_served_mv_{stamp}.sql"
        rb.write_text(rollback_sql(smv_changes, "served_model_version"), encoding="utf-8")  # BEFORE any UPDATE
        report["served_mv"]["rollback_sql"] = str(rb)
        written = 0
        for i in range(0, len(smv_changes), 2000):
            part = smv_changes[i:i + 2000]
            execute_batch(cur, "UPDATE mcp_server_registry SET served_model_version = %s "
                               "WHERE server_id = %s AND served_model_version IS NOT DISTINCT FROM %s",
                          [(new, sid, old) for sid, old, new in part], page_size=500)
            conn.commit()
            written += len(part)
        report["served_mv"]["written"] = written
    return report


def _positive_seconds(v: str) -> float:
    """Seconds of at least 1 ms: PostgreSQL reads statement_timeout = 0 as "no limit"."""
    f = float(v)
    if not 0.001 <= f <= 86400:
        raise argparse.ArgumentTypeError(f"must be between 0.001 and 86400 seconds, got {v}")
    return f


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dsn-file", required=True)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=15432)
    ap.add_argument("--fly-app", default="mcplookup-db", help="Fly app a fresh proxy is started for")
    ap.add_argument("--no-proxy-check", action="store_true",
                    help="connect to --port as is (no live-proxy check, never starts a proxy)")
    ap.add_argument("--model-version", default=None,
                    help="IGNORED (kept for the weekly caller): the tier follows the newest served version")
    ap.add_argument("--since-hours", type=float, default=None,
                    help="only servers with a score row newer than this (incremental sync)")
    ap.add_argument("--out", default=os.path.join(os.getcwd(), "registry_tier_sync"),
                    help="where --apply writes its rollback SQL")
    ap.add_argument("--apply", action="store_true", help="actually write (default dry-run)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--served-model-version", action="store_true",
                    help="also write mcp_server_registry.served_model_version (needs migration 0023; "
                         "absent column -> writes nothing, reported)")
    ap.add_argument("--statement-timeout-s", type=_positive_seconds, default=STATEMENT_TIMEOUT_S,
                    help="statement_timeout for this run's session (default %(default)ss)")
    ap.add_argument("--lock-wait-s", type=float, default=None,
                    help="how long to wait for the tier lock (default: 0 with --since-hours, else "
                         f"{FULL_LOCK_WAIT_S:.0f})")
    return ap.parse_args(argv)


RUN_LOG = "runs.jsonl"
_REPORT_KEYS = ("mode", "since_hours", "rows_seen", "changed", "written", "held_back_untouched",
                "rollback_sql", "reason", "served_mv")
_SECRET_RES = (
    (re.compile(r"postgres(?:ql)?(?:\+\w+)?://\S+", re.I), "postgres://<redacted>"),
    (re.compile(r"(password\s*=\s*)\S+", re.I), r"\1<redacted>"),
    (re.compile(r"(bearer\s+)\S+", re.I), r"\1<redacted>"),
    (re.compile(r"\bfo1_\S+"), "<redacted>"),
)


def _redact(text: str) -> str:
    for rx, sub in _SECRET_RES:
        text = rx.sub(sub, text)
    return text


def _record_run(a, rc: int, report: Optional[dict] = None, error: Optional[str] = None) -> None:
    """Append one JSON line per --apply run to <out>/runs.jsonl: when it ran, its exit code, and the
    report or the error that ended it.

    r11-42 (2026-12-22): the hourly task runs this under hidden_run.py with no redirect, so stdout and
    stderr go to a hidden console and are lost. Its LastTaskResult read 1 and nothing on disk said
    why. The task action cannot be changed from a normal session (it is elevated), so the script
    keeps its own record. Dry runs write nothing. This never changes the exit code or the exception:
    a failed write is reported on stderr and the run goes on."""
    if not getattr(a, "apply", False):
        return
    try:
        row = {"at": _dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
               "since_hours": getattr(a, "since_hours", None), "rc": rc}
        if report is not None:
            row["report"] = {k: report[k] for k in _REPORT_KEYS if k in report}
        if error is not None:
            row["error"] = _redact(error)
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        with open(out / RUN_LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, default=str) + "\n")
    except Exception as e:  # noqa: BLE001 -- the record must never mask the run's own outcome
        try:
            print(f"[backfill] could not append {RUN_LOG}: {e!r}", file=sys.stderr, flush=True)
        except Exception:  # noqa: BLE001 -- no console under hidden_run
            pass


def main(argv=None) -> int:
    a = parse_args(argv)
    if a.model_version:
        print(f"[backfill] note: --model-version {a.model_version} ignored; tier follows the served version")
    try:
        r = run(a)
    except TierLockBusy as e:
        # The incremental sync may skip: its window (3h) overlaps the next hourly runs. A full backfill
        # may not, or the weekly rescore would record "backfill OK" for a pass that never happened.
        incremental = a.since_hours is not None
        rep = {"mode": "skipped" if incremental else "not-run", "since_hours": a.since_hours,
               "reason": str(e)}
        rc = 0 if incremental else EXIT_LOCKED
        _record_run(a, rc, report=rep)       # before print: a dead stdout must not lose the record
        print(json.dumps(rep))
        return rc
    except BaseException as e:
        import traceback
        if isinstance(e, SystemExit):
            c = e.code
            rc = int(c) if isinstance(c, int) else (0 if c is None else 1)   # bool -> 0/1
        else:
            rc = 1
        head = "".join(traceback.format_exception_only(type(e), e)).strip()
        tb = " ".join(traceback.format_tb(e.__traceback__)[-3:]).replace("\n", " ")
        _record_run(a, rc, error=head[:1200] + " | " + tb[-750:])    # keep the cause, trim the frames
        raise
    _record_run(a, 0, report=r)              # before print: a dead stdout must not lose the record
    print(json.dumps(r, indent=None if a.json else 1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
