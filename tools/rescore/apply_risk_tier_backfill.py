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
  * a public report, version floor or decided rating on ANY listing of the server -> the tier it states
    (other_records), held back or not;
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

import rating_advisories as RA  # noqa: E402
import rating_evidence as R  # noqa: E402
import served_tier as ST  # noqa: E402
from trust_gating_override import reported_server_ids  # noqa: E402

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
             source: Optional[str] = None, withhold: bool = False, others: tuple = ()):
    """(target, change) for one registry row. target None = held back (leave untouched);
    change is (server_id, old, new) when the stored value must change, else None.
    withhold: this server is in withheld(), so a tier becomes UNRATED.
    others: records on the server's other listings, from other_records()."""
    labels = {}
    if overall:
        labels["overall_risk"] = overall
    if maintainer:
        labels["maintainer_trust"] = maintainer
    target = ST.registry_target(model_version, labels, url, name, description, others, source)
    if target is None:
        return None, None
    if withhold and target in ST.TIERS:
        target = R.UNRATED
    if current == target:          # exact: a lowercase 'high' is rewritten to 'HIGH' (Argon cond. 1)
        return target, None
    return target, (server_id, current, target)


def transition(old: Optional[str], new: str) -> str:
    return f"{ST.norm_registry_tier(old)}->{ST.norm_registry_tier(new)}"


def plan(rows: Iterable[tuple], held: frozenset = frozenset(),
         records: Optional[dict] = None) -> tuple[list, Counter]:
    """rows: (server_id, name, description, url, risk_tier, model_version, overall, maintainer, source).
    held: the ids withheld() returned for these rows; records: what other_records() returned."""
    changes, stats = [], Counter()
    for r in rows:
        target, ch = plan_row(*r, withhold=r[0] in held, others=(records or {}).get(r[0], ()))
        if target is None:
            stats["held_back_untouched"] += 1
        elif ch is None:
            stats["unchanged"] += 1
        else:
            changes.append(ch)
            stats["changed"] += 1
            stats["t:" + transition(ch[1], ch[2])] += 1
    return changes, stats


def rollback_sql(changes: list) -> str:
    def lit(v):
        return "NULL" if v is None else "'" + str(v).replace("'", "''") + "'"
    out = ["-- rollback for apply_risk_tier_backfill (restores risk_tier only where it still holds our value)",
           "BEGIN;"]
    for sid, old, new in changes:
        out.append(f"UPDATE mcp_server_registry SET risk_tier = {lit(old)} "
                   f"WHERE server_id = {lit(sid)} AND risk_tier IS NOT DISTINCT FROM {lit(new)};")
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


ORDER_FILE = Path(__file__).resolve().parent / "serving_version_order.txt"


def _version_order() -> Optional[list]:
    """The fixed version order the planner follows, best first, or None (OFF = newest scored_at).

    Env SERVING_MODEL_VERSION_ORDER when set (same parser as the Fly app), else
    tools/rescore/serving_version_order.txt (one version per line, # comments). The Fly app never
    reads that file. Keep the two in step, as with serving_allowlist.txt: the planner must pick
    what the site picks."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from serving_version_order import parse_order, serving_version_order
    env = serving_version_order()
    if env:
        return env
    try:
        lines = [ln.split("#", 1)[0] for ln in ORDER_FILE.read_text(encoding="utf-8").splitlines()]
    except OSError:
        return None
    return parse_order(" ".join(lines))


def _rank_sql() -> tuple:
    from serving_version_order import rank_sql
    order = _version_order()
    return rank_sql("s.model_version", order)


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


# Every listing of a server shows one rating, so what is on file for any of them counts for all.
# Each statement is one literal, so the referent check reads its WITH names as names, not tables.
_RECORD_SQL = """
WITH want AS (SELECT unnest(%s::text[]) AS server_id),
fam AS (SELECT w.server_id, coalesce(si.canonical_server_id, w.server_id) AS canon FROM want w
        LEFT JOIN server_identity si ON si.server_id = w.server_id AND EXISTS (
          SELECT 1 FROM mcp_server_registry r WHERE r.server_id = si.canonical_server_id)),
mem AS (SELECT server_id, server_id AS member FROM fam UNION SELECT server_id, canon FROM fam
        UNION SELECT f.server_id, m.server_id FROM fam f JOIN server_identity m ON m.canonical_server_id = f.canon)
SELECT DISTINCT mem.server_id FROM mem JOIN vuln_links l ON l.server_id = mem.member
WHERE l.match_basis <> 'repo_other_package'
"""
_LISTINGS_SQL = """
WITH want AS (SELECT unnest(%s::text[]) AS server_id),
fam AS (SELECT w.server_id, coalesce(si.canonical_server_id, w.server_id) AS canon FROM want w
        LEFT JOIN server_identity si ON si.server_id = w.server_id AND EXISTS (
          SELECT 1 FROM mcp_server_registry r WHERE r.server_id = si.canonical_server_id)),
mem AS (SELECT server_id, server_id AS member FROM fam UNION SELECT server_id, canon FROM fam
        UNION SELECT f.server_id, m.server_id FROM fam f JOIN server_identity m ON m.canonical_server_id = f.canon)
SELECT mem.server_id, mem.member, r.url, r.name, r.description FROM mem
JOIN mcp_server_registry r ON r.server_id = mem.member
"""


# The other listings of each wanted server. A server with one listing gives no row.
_OTHERS_SQL = """
WITH want AS (SELECT unnest(%s::text[]) AS server_id),
fam AS (SELECT w.server_id, coalesce(si.canonical_server_id, w.server_id) AS canon FROM want w
        LEFT JOIN server_identity si ON si.server_id = w.server_id AND EXISTS (
          SELECT 1 FROM mcp_server_registry r WHERE r.server_id = si.canonical_server_id)),
mem AS (SELECT server_id, canon AS member FROM fam WHERE canon <> server_id
        UNION SELECT f.server_id, m.server_id FROM fam f JOIN server_identity m ON m.canonical_server_id = f.canon
        WHERE m.server_id <> f.server_id)
SELECT mem.server_id, mem.member, r.url, r.name, r.registry_source FROM mem
JOIN mcp_server_registry r ON r.server_id = mem.member
ORDER BY mem.server_id, mem.member
"""


def other_records(cur, rows: Iterable[tuple]) -> dict:
    """{server_id: ((url, name, labels, source), ...)}: the other listings of each server in `rows` that a public
    report, a version floor or a decided rating names, for served_tier.registry_target. The same answer
    as app/rating_view.other_records gives the page."""
    from trust_gating_override import judge_decision, reported
    ids, named = sorted({r[0] for r in rows}), {}
    for i in range(0, len(ids), _BATCH):
        cur.execute(_OTHERS_SQL, (ids[i:i + _BATCH],))
        for sid, member, url, name, *source in cur.fetchall():
            if member != sid and (reported(url) or judge_decision(url)):
                named.setdefault(sid, []).append((member, url, name, source[0] if source else None))
    members = sorted({m for found in named.values() for m, *_ in found})
    if not members:
        return {}
    labels = {}
    for r in _rows_by_id(cur, members):
        labels[r[0]] = {k: v for k, v in (("overall_risk", r[6]), ("maintainer_trust", r[7])) if v}
    return {sid: tuple((u, n, labels.get(m, {}), src) for m, u, n, src in found) for sid, found in named.items()}


def on_file(cur, ids) -> dict:
    """{server_id: sorted reasons} for the ids whose rating is never withheld because of something on
    file for any listing of that server: advisory, threat, or a listing never_withheld() names."""
    from app import rating_view as RV
    ids, why = sorted(ids), {}
    if not ids:
        return why
    cur.execute(_RECORD_SQL, (ids,))
    for (sid,) in cur.fetchall():
        why.setdefault(sid, set()).add("advisory")
    cur.execute(_LISTINGS_SQL, (ids,))
    hosts = {}
    for sid, _member, url, name, description in cur.fetchall():
        if RV.never_withheld(url, name, description) or R.held_at_rating([sid, _member]):
            why.setdefault(sid, set()).add("listing")
        if RA.keeps_rating([sid, _member]):
            why.setdefault(sid, set()).add("public_advisory")
        if RV.threat_host(url):
            hosts.setdefault(RV.threat_host(url), set()).add(sid)
    cur.execute("SELECT DISTINCT indicator_value FROM threat_intel_refs WHERE indicator_type = 'domain' "
                "AND indicator_value = ANY(%s)", (sorted(hosts),))
    for (host,) in cur.fetchall():
        for sid in hosts[host]:
            why.setdefault(sid, set()).add("threat")
    return {s: sorted(w) for s, w in why.items()}


def withheld(cur, rows: Iterable[tuple], detail: Optional[dict] = None, kept: Optional[dict] = None) -> frozenset:
    """The servers in `rows` whose rating the public page withholds. No query unless unrated_on().
    detail, when given, receives {server_id: evidence} for each of them; kept receives
    {server_id: reasons} for each thin Low or Medium one that keeps its rating for what is on file.

    Same answer as app/rating_view.published. A cheap first pass keeps only servers that could be too
    thin (our own checks can only add to the count), so the details are read for a few percent of rows."""
    if not unrated_on():
        return frozenset()
    from app import axis_evidence as AE, rating_view as RV
    rated = {r[0]: r for r in rows if plan_row(*r)[0] in R.WITHHOLDABLE and not R.is_warning(r[6])
             and not RV.never_withheld(r[3], r[1], r[2])}
    ids, out, found = sorted(rated), set(), {}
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
            ev = RV.evidence_from(reg[s][0], name, url, description, reg[s][1], labels[s], obs, exposure.get(s))
            if ev["too_thin"]:
                out.add(s)
                found[s] = ev
    known = on_file(cur, out)
    out -= set(known)
    if kept is not None:
        kept.update(known)
    if detail is not None:
        detail.update((s, found[s]) for s in out)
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
                "UNION SELECT server_id FROM vuln_links WHERE linked_at > %s "
                "UNION SELECT si.canonical_server_id FROM vuln_links l JOIN server_identity si "
                "ON si.server_id = l.server_id WHERE l.linked_at > %s",
                (since, since - old, now - old, since, since, since))
    return {r[0] for r in cur.fetchall()}


_SELECT = """
WITH reg AS (
  SELECT server_id, name, description, url, risk_tier, registry_source FROM mcp_server_registry WHERE {where}),
lm AS (
  SELECT DISTINCT ON (s.server_id) s.server_id, s.model_version
  FROM mcp_llm_axis_scores s JOIN reg USING (server_id)
  {mv_filter}
  ORDER BY s.server_id, {rank}s.scored_at DESC NULLS LAST, s.model_version DESC)
SELECT reg.server_id, reg.name, reg.description, reg.url, reg.risk_tier, lm.model_version,
       o.label, m.label, reg.registry_source
FROM reg
LEFT JOIN lm ON lm.server_id = reg.server_id
LEFT JOIN mcp_llm_axis_scores o ON o.server_id = lm.server_id AND o.model_version = lm.model_version
                                AND o.axis_name = 'overall_risk'
LEFT JOIN mcp_llm_axis_scores m ON m.server_id = lm.server_id AND m.model_version = lm.model_version
                                AND m.axis_name = 'maintainer_trust'
"""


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


# Who holds TIER_LOCK_KEY (r12-178): a skipped hourly cure used to record only "held by another tier
# sync, backfill or guard", so a skip nobody scheduled (2027-01-01T08:17Z) could not be traced to a job.
# A bigint advisory key shows in pg_locks as classid = high 32 bits, objid = low 32 bits, objsubid 1;
# advisory locks are per database, so only this database's holder counts (Argon R1 A2).
_HOLDER_SQL = (
    "SELECT a.pid, a.application_name, a.client_addr::text, a.backend_start, a.xact_start, "
    "a.query_start, a.state, left(a.query, 160) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
    "WHERE l.locktype = 'advisory' AND l.granted AND l.classid = %s AND l.objid = %s AND l.objsubid = 1 "
    "AND l.database = a.datid AND a.datname = current_database() AND l.pid <> pg_backend_pid() LIMIT 1")
_HOLDER_KEYS = ("pid", "application_name", "client_addr", "backend_start", "xact_start",
                "query_start", "state", "query")


def holder_from_row(row) -> dict:
    """PURE. The pg_stat_activity row of the lock holder as a dict; anything not shaped like one is
    UNKNOWN, never a made-up holder (a released lock leaves no row: the holder finished between the
    try and this read)."""
    if row is None:
        return {"unknown": "no granted holder seen (released between the try and the read)"}
    if not isinstance(row, (tuple, list)) or len(row) != len(_HOLDER_KEYS):
        return {"unknown": "unexpected holder row shape"}
    got = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in zip(_HOLDER_KEYS, row)}
    if isinstance(got["query"], str):
        got["query"] = _redact(got["query"])      # runs.jsonl is a plain file: no DSN or password in it
    return got


def lock_holder(conn) -> dict:
    """Report-only: the session holding TIER_LOCK_KEY. Never raises; never leaves a transaction open."""
    try:
        cur = conn.cursor()
        cur.execute(_HOLDER_SQL, (TIER_LOCK_KEY >> 32, TIER_LOCK_KEY & 0xFFFFFFFF))
        got = holder_from_row(cur.fetchone())
        conn.commit()
        return got
    except Exception as e:  # noqa: BLE001 -- naming the holder must never change the skip itself
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        return {"unknown": _redact(f"{type(e).__name__}: {e}")[:160]}   # Argon R1 A1


def take_tier_lock(conn, wait_s: float = 0.0, sleep=time.sleep, clock=time.monotonic) -> None:
    """Take the shared tier lock, polling for up to wait_s seconds. Raises TierLockBusy, with
    .holder naming the session that holds it (report-only)."""
    end = clock() + wait_s
    while not try_tier_lock(conn):
        left = end - clock()
        if left <= 0:
            e = TierLockBusy(f"tier lock {TIER_LOCK_KEY} is held by another tier sync, backfill or guard")
            e.holder = lock_holder(conn)
            raise e
        sleep(min(LOCK_POLL_S, left))


def release_tier_lock(conn) -> None:
    cur = conn.cursor()
    cur.execute("SELECT pg_advisory_unlock(%s)", (TIER_LOCK_KEY,))
    conn.commit()


def iter_rows(cur, since_hours: Optional[float]) -> Iterator[list]:
    """Yield batches of registry rows joined to their newest model_version labels.

    Needs the tier lock. Taking it here again is free for a session that already holds it (advisory
    locks stack) and raises TierLockBusy for one that does not while another pass is running."""
    cur.execute("SELECT pg_try_advisory_lock(%s)", (TIER_LOCK_KEY,))
    if not cur.fetchone()[0]:
        raise TierLockBusy(f"tier lock {TIER_LOCK_KEY} is held by another tier sync, backfill or guard")
    try:
        yield from _iter_rows(cur, since_hours)
    finally:
        try:
            cur.execute("SELECT pg_advisory_unlock(%s)", (TIER_LOCK_KEY,))
        except Exception:  # noqa: BLE001 -- failed transaction or dead session: closing releases it
            pass


def _rows_by_id(cur, ids: list) -> list:
    """The rows iter_rows would give for these ids."""
    allow, (rank, rank_params) = _allowlist(), _rank_sql()
    mv_filter = "WHERE s.model_version = ANY(%s)" if allow else ""
    cur.execute(_SELECT.format(where="server_id = ANY(%s)", mv_filter=mv_filter, rank=rank),
                [ids] + ([allow] if allow else []) + rank_params)
    return cur.fetchall()


# Every listing of a server that one of the wanted listings belongs to.
_FAMILY_SQL = """
SELECT m.server_id FROM server_identity w JOIN server_identity m ON m.canonical_server_id = w.canonical_server_id
WHERE w.server_id = ANY(%s) UNION SELECT canonical_server_id FROM server_identity WHERE server_id = ANY(%s)
"""


def _iter_rows(cur, since_hours: Optional[float]) -> Iterator[list]:
    allow = _allowlist()
    mv_filter, mv_params = ("WHERE s.model_version = ANY(%s)", [allow]) if allow else ("", [])
    # Fixed version order (serving_version_order.py; OFF = "" and no params = the old pick). Its
    # placeholders sit in the ORDER BY, after the allowlist's, so its params go last.
    rank, rank_params = _rank_sql()
    mv_params = mv_params + rank_params
    if since_hours is not None:
        since = _dt.datetime.utcnow() - _dt.timedelta(hours=since_hours)
        cur.execute("SELECT DISTINCT server_id FROM mcp_llm_axis_scores WHERE scored_at > %s", (since,))
        # Listings named in a published report change tier without a new score, and so do the other
        # listings of the same server.
        named = sorted(reported_server_ids())
        ids = {r[0] for r in cur.fetchall()} | set(named)
        cur.execute(_FAMILY_SQL, (named, named))
        ids |= {r[0] for r in cur.fetchall()}
        if unrated_on():
            ids |= _new_evidence_ids(cur, since)
        ids = sorted(ids)
        for i in range(0, len(ids), 5000):
            cur.execute(_SELECT.format(where="server_id = ANY(%s)", mv_filter=mv_filter, rank=rank),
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
        cur.execute(_SELECT.format(where=" AND ".join(conds) or "TRUE", mv_filter=mv_filter, rank=rank),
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
    changes, stats = [], Counter()
    for batch in iter_rows(cur, a.since_hours):
        ch, st = plan(batch, withheld(cur, batch), other_records(cur, batch))
        changes += ch
        stats.update(st)
    if not a.apply:
        conn.rollback()
    report = {"mode": "apply" if a.apply else "dry-run", "since_hours": a.since_hours,
              "allowlist": _allowlist(), "version_order": _version_order(),
              "ignored_model_version_arg": a.model_version,
              "rows_seen": stats["changed"] + stats["unchanged"] + stats["held_back_untouched"],
              "changed": stats["changed"], "unchanged": stats["unchanged"],
              "held_back_untouched": stats["held_back_untouched"],
              "transitions": {k[2:]: v for k, v in sorted(stats.items()) if k.startswith("t:")}}
    report["first_scores"] = first_scores(report["transitions"])
    if a.apply and changes:
        out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
        stamp = _dt.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        rb = out / f"rollback_{stamp}.sql"
        rb.write_text(rollback_sql(changes), encoding="utf-8")       # written BEFORE any UPDATE
        report["rollback_sql"] = str(rb)
        run_id = "tier_sync_" + stamp
        written = change_rows = 0
        for i in range(0, len(changes), 2000):
            part = changes[i:i + 2000]
            n_upd, n_ev, ev_err = apply_part(cur, part, run_id)
            conn.commit()
            written += n_upd
            change_rows += n_ev
            if ev_err:
                report["change_rows_error"] = ev_err
                print(f"WARNING: tier sync wrote {n_upd} rows WITHOUT change rows: {ev_err}", file=sys.stderr)
        report["written"] = written
        report["change_rows"] = change_rows
    return report


# Change history for tier moves (tier_sync_change_rows). score_change_events (migration 0009) is what
# tools/rescore/delta_report.py reads; before this, a tier move left only the rollback file on disk.
TIER_EVENT_AXIS = "registry_tier"
TIER_EVENT_MODEL = "registry_tier_sync"


def _tier_index(v: Optional[str]) -> Optional[int]:
    return ST.TIERS.index(v) if v in ST.TIERS else None


def change_event_row(run_id: str, sid: str, old: Optional[str], new: str) -> tuple:
    """One score_change_events row (migration 0009 columns, server_id..new_p_top) for a tier move. The
    stored values are recorded literally, so a 'high' -> 'HIGH' rewrite is a row too: it is a real
    change of the stored value."""
    return (sid, TIER_EVENT_AXIS, TIER_EVENT_MODEL, run_id, old, _tier_index(old), None, None,
            new, _tier_index(new), None)


_UPDATE_SQL = ("UPDATE mcp_server_registry AS r SET risk_tier = c.new_tier "
               "FROM (VALUES %s) AS c(server_id, old_tier, new_tier) "
               "WHERE r.server_id = c.server_id AND (r.risk_tier = c.old_tier OR (r.risk_tier IS NULL AND c.old_tier IS NULL)) "
               "RETURNING r.server_id, c.old_tier, c.new_tier")
_EVENT_SQL = ("INSERT INTO score_change_events (server_id, axis_name, model_version, run_id, prev_label, "
              "prev_label_index, prev_p_top, prev_scored_at, new_label, new_label_index, new_p_top) "
              "VALUES %s")


def apply_part(cur, part: list, run_id: str) -> tuple[int, int, Optional[str]]:
    """Write one batch of (server_id, old, new) tier moves and a change row for each row that really
    moved, in the caller's single transaction (the caller commits). Returns (rows_updated,
    change_rows, change_row_error).

    A row whose value no longer equals `old` (another writer got there first) is not updated and gets
    no change row: the events come from UPDATE ... RETURNING, never from the plan.

    The tier fix itself outranks its history: if the change-row insert fails (table missing, schema
    drift) the batch's UPDATE is redone WITHOUT change rows, and the error is returned so the run log
    and stderr name it. A stale served tier is worse than a missing history line."""
    from psycopg2.extras import execute_values
    vals = [(sid, old, new) for sid, old, new in part]
    cur.execute("SAVEPOINT tier_part")
    try:
        moved = execute_values(cur, _UPDATE_SQL, vals, template="(%s::text, %s::text, %s::text)",
                               page_size=2000, fetch=True)
        events = [change_event_row(run_id, sid, old, new) for sid, old, new in moved]
        if events:
            execute_values(cur, _EVENT_SQL, events, page_size=2000)
        cur.execute("RELEASE SAVEPOINT tier_part")
        return len(moved), len(events), None
    except Exception as e:  # noqa: BLE001 -- psycopg2.Error subclasses; anything here keeps the fix going
        cur.execute("ROLLBACK TO SAVEPOINT tier_part")
        moved = execute_values(cur, _UPDATE_SQL, vals, template="(%s::text, %s::text, %s::text)",
                               page_size=2000, fetch=True)
        return len(moved), 0, _redact(f"{type(e).__name__}: {e}")[:300]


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
    ap.add_argument("--statement-timeout-s", type=_positive_seconds, default=STATEMENT_TIMEOUT_S,
                    help="statement_timeout for this run's session (default %(default)ss)")
    ap.add_argument("--lock-wait-s", type=float, default=None,
                    help="how long to wait for the tier lock (default: 0 with --since-hours, else "
                         f"{FULL_LOCK_WAIT_S:.0f})")
    return ap.parse_args(argv)


RUN_LOG = "runs.jsonl"
_REPORT_KEYS = ("mode", "since_hours", "rows_seen", "changed", "written", "change_rows",
                "change_rows_error", "held_back_untouched", "rollback_sql", "reason", "holder", "first_scores")
# More first Criticals than this in one hourly pass raises FIRST_CRITICAL_BURST.json in --out
# (rating judge, 2027-01-01: 53 on an ordinary day showed 50 was too low). The pass still stores them: this is an alarm, not a cap.
FIRST_CRITICAL_ALARM = 100


def first_scores(transitions: dict) -> dict:
    """{new tier: count} of the listings that had no rating before this pass ("unassessed->X").
    Also counts an unassessed listing moved by a record rather than a score."""
    out = Counter()
    for key, n in (transitions or {}).items():
        old, _, new = str(key).partition("->")
        if old.strip().lower() == "unassessed" and new:
            out[new.strip().upper()] += n
    return dict(sorted(out.items()))


def first_critical_alarm(a, report: dict) -> Optional[str]:
    """Write the alarm file when an hourly apply stored more first Criticals than the threshold.
    Never raises: a failed alarm must not fail the sync."""
    try:
        n = (report.get("first_scores") or {}).get("CRITICAL", 0)
        if not (a.apply and a.since_hours is not None and n > FIRST_CRITICAL_ALARM):
            return None
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        path, tmp = out / "FIRST_CRITICAL_BURST.json", out / "FIRST_CRITICAL_BURST.json.tmp"
        tmp.write_text(json.dumps({"at": _dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                                   "first_criticals": n, "threshold": FIRST_CRITICAL_ALARM,
                                   "first_scores": report.get("first_scores"),
                                   "change_rows": report.get("change_rows")}, default=str), encoding="utf-8")
        os.replace(tmp, path)
        return str(path)
    except Exception:  # noqa: BLE001
        return None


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
        if getattr(e, "holder", None) is not None:
            rep["holder"] = e.holder         # report-only: which job held it (r12-178)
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
    first_critical_alarm(a, r)
    print(json.dumps(r, indent=None if a.json else 1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
