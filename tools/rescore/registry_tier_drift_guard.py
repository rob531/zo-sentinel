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
import ast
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
import trust_gating_override as T  # noqa: E402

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


# ---- decided, waiting for deploy (rating judge, 2026-12-31) ----
# The register can carry a decided rating before the site has deployed the commit that decides it. That is
# expected, so it is counted on its own and never as drift. Fails safe: no basis = nothing is excused.
DECIDED_FILE = "decided_rating_changes.py"


def read_decided(source: str) -> dict:
    """{owner/repo: (decision_id, tier, old tier or None)} from the text of decided_rating_changes.py.
    Literals only, nothing is executed. Raises ValueError when either table is missing."""
    got = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") in ("DECIDED", "DECIDED_TIERS"):
            got[node.target.id] = ast.literal_eval(node.value)
    if set(got) != {"DECIDED", "DECIDED_TIERS"}:
        raise ValueError("decided tables not found")
    out = {k: (e["decision_id"], e["tier"].upper(), e["old_tier"].upper()) for k, e in got["DECIDED_TIERS"].items()}
    out.update({k: (e["decision_id"], "CRITICAL", None) for k, e in got["DECIDED"].items()})
    return out


def waiting_decisions(on_main: dict, served: dict) -> dict:
    """PURE. {owner/repo: (tier, old tier)} decided on main but not (or differently) in the served commit."""
    return {k: (tier, old) for k, (did, tier, old) in on_main.items() if served.get(k, (None,))[0] != did}


def is_waiting(waiting: dict, url, decided_tier, other_tier) -> bool:
    """PURE. True only when decided_tier is exactly the waiting decision for this listing's repository and
    other_tier is exactly the tier that decision replaces. Any other difference is still drift."""
    d = waiting.get(T._decided_key(url) or "") if waiting else None
    return bool(d) and decided_tier == d[0] and decided_tier != other_tier and d[1] in (None, other_tier)


def load_waiting(origin: str) -> tuple[dict, dict]:
    """(waiting decisions, basis). Reads the served commit from /version and both tables through git."""
    root = HERE.parents[1]

    def git(*a):
        p = subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True, encoding="utf-8", timeout=180)
        if p.returncode:
            raise RuntimeError("git %s failed" % a[0])
        return p.stdout

    try:
        req = urllib.request.Request(origin.rstrip("/") + "/version", headers={"User-Agent": "registry-tier-drift-guard/1"})
        with urllib.request.urlopen(req, timeout=20) as r:
            sha = str(json.loads(r.read()).get("git_sha") or "").strip().lower()
        if len(sha) != 40 or set(sha) - set("0123456789abcdef"):
            raise ValueError("the site's /version gave no commit")
        git("fetch", "-q", "origin", "main")
        main = git("rev-parse", "origin/main").strip()
        w = waiting_decisions(read_decided(git("show", main + ":" + DECIDED_FILE)),
                              read_decided(git("show", sha + ":" + DECIDED_FILE)))
        return w, {"served_commit": sha, "main_commit": main, "repositories": len(w)}
    except Exception as e:  # noqa: BLE001 -- no basis: every mismatch stays drift
        return {}, {"error": f"{type(e).__name__}: {e}"[:200]}


def compare_live(live: dict, cmap: dict, registry: dict, planned: dict, urls=None, waiting=None) -> dict:
    """Pure core of the live sample. live = {sampled id: served tier, None = hidden}; cmap = {sampled
    id: canonical}; registry / planned = {canonical id: stored risk_tier / planner target}.

    The live site answers for an alias with its canonical's assessment, so each sampled id is judged
    against its CANONICAL's registry tier and planner target. Alias rows keep their own tier in the
    registry (identity never writes risk_tier); the full recompute still checks every row on its own.
    waiting (with urls = {canonical id: url}): decisions the site has not deployed yet, see is_waiting."""
    urls, waiting, wait_ids = urls or {}, waiting or {}, set()
    mism, planner_mism, hidden, aliases = 0, 0, 0, 0
    examples, planner_examples = [], []
    for sid, t in live.items():
        canon = cmap.get(sid, sid)
        if canon != sid:
            aliases += 1
        if t is None:
            hidden += 1
            # Reverse of held_but_served below: the site hides a row the planner would write a tier
            # for (Fly's allowlist dropped a version the tower copy still lists), so the sync would
            # publish into the registry a tier the page withholds (red-team r11-322 #4).
            if planned.get(canon) is not None:
                planner_mism += 1
                if len(planner_examples) < 5:
                    planner_examples.append({"server_id": sid, "canonical": canon,
                                             "planner": planned[canon], "served": "hidden"})
            continue
        reg = registry.get(canon)
        if reg != t and is_waiting(waiting, urls.get(canon), reg, t):
            wait_ids.add(sid)
        elif reg != t:                 # exact, as registry readers compare
            mism += 1
            if len(examples) < 5:
                examples.append({"server_id": sid, "canonical": canon, "registry": reg, "served": t})
        target = planned.get(canon)
        # A planner target of None means "held back, leave untouched". The site serving a tier for
        # that server is a planner/live disagreement too: the tower's allowlist leaves out a version
        # Fly serves, so the sync never writes the row (r11-322: v6c_x402_hybrid, 966 stale rows).
        held_but_served = canon in planned and target is None
        if target is not None and is_waiting(waiting, urls.get(canon), target, t):
            wait_ids.add(sid)
        elif held_but_served or (target is not None and target != t):
            planner_mism += 1
            if len(planner_examples) < 5:
                planner_examples.append({"server_id": sid, "canonical": canon,
                                         "planner": target if target is not None else "held_back",
                                         "served": t})
    return {"mismatch": mism, "hidden_skipped": hidden, "aliases_resolved": aliases,
            "examples": examples, "planner_vs_live_mismatch": planner_mism,
            "planner_examples": planner_examples, "decided_waiting_for_deploy": len(wait_ids)}


# Same superset as server_registry_search_api._POOL_NEEDLES; served_tier.held_back is the exact rule.
POOL_NEEDLES = ("payment", "commerce", "x402", "ap2", "ucp")
_POOL_SQL = ("SELECT server_id, name, description, url FROM mcp_server_registry WHERE "
             + " OR ".join(["(coalesce(name,'') || ' ' || coalesce(description,'') || ' ' || "
                            "coalesce(url,'')) ILIKE %s"] * len(POOL_NEEDLES)))


def pool_ids(cur, k: int, rng=random) -> list:
    """Up to k random members of the agent-payments pool (served_tier.held_back). The pool is ~0.6%
    of the registry, so a uniform sample of 200 holds about one member, and the pool is exactly where
    the tower's and Fly's allowlists can differ (r11-322). A failed read rolls back to its savepoint
    and raises PoolReadFailed; sample() then reports pool_error, never a clean pool."""
    if k <= 0:
        return []
    cur.execute("SAVEPOINT guard_pool")
    try:
        cur.execute(_POOL_SQL, ["%" + n + "%" for n in POOL_NEEDLES])
        ids = [r[0] for r in cur.fetchall() if ST.held_back(r[1], r[2], r[3])]
        cur.execute("RELEASE SAVEPOINT guard_pool")
    except Exception:  # noqa: BLE001 -- fail soft: the full pass and uniform sample still judge
        cur.execute("ROLLBACK TO SAVEPOINT guard_pool")
        raise PoolReadFailed()
    return rng.sample(ids, min(k, len(ids)))


class PoolReadFailed(RuntimeError):
    """The pool read failed; sample() records pool_error and carries on without the stratum."""


def sample(conn, n: int, origin: str, pool_n: int = 0, waiting=None) -> dict:
    """Live sample of n uniform registry rows, plus up to pool_n agent-payments pool members."""
    cur = conn.cursor()
    cur.execute("SELECT server_id FROM mcp_server_registry TABLESAMPLE SYSTEM (0.5) LIMIT %s", (n * 3,))
    rows = [r[0] for r in cur.fetchall()]
    random.shuffle(rows)
    pool_error = None
    try:
        drawn = pool_ids(cur, pool_n)
        pool = [p for p in drawn if p not in rows]
        if pool_n > 0 and not drawn:   # the pool holds thousands: empty = the rule or SQL regressed
            pool_error = "pool empty"
    except PoolReadFailed:
        pool, pool_error = [], "pool read failed"
    errors, live, pool_live, pool_errors = 0, {}, 0, 0
    for sid in pool:
        try:
            t, ok = live_tier_paced(origin, sid)
        except Exception:  # noqa: BLE001 -- counted, never silent
            pool_errors += 1
            continue
        if not ok:
            pool_errors += 1
            continue
        live[sid] = t
        pool_live += 1
    for sid in rows:
        if len(live) - pool_live >= n:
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
    registry, planned, urls = {}, {}, {}
    if canon_ids:
        # Planner parity (Argon cond. 2): does the tower's derivation give what Fly serves? A mismatch
        # here means the derivations differ (e.g. the serving allowlist differs between Fly and the
        # tower), which a registry-vs-live check alone would not separate from drift.
        mv_filter, mv_params = ("", [])
        allow = B._allowlist()
        if allow:
            mv_filter, mv_params = ("WHERE s.model_version = ANY(%s)", [allow])
        rank, rank_params = B._rank_sql()     # same optional version order as the sync (OFF = "")
        cur.execute(B._SELECT.format(where="server_id = ANY(%s)", mv_filter=mv_filter, rank=rank),
                    [canon_ids] + mv_params + rank_params)
        rows = cur.fetchall()
        held, records = B.withheld(cur, rows), B.other_records(cur, rows)
        for r in rows:
            registry[r[0]], urls[r[0]] = r[4], r[3]
            target, _ = B.plan_row(*r, withhold=r[0] in held, others=records.get(r[0], ()))
            planned[r[0]] = target
    out = {"checked": len(live), "errors": errors, "pool_checked": pool_live, "pool_errors": pool_errors}
    if pool_n > 0 and (pool_error or (pool and not pool_live)):
        out["pool_error"] = pool_error or "every pool lookup failed"
    out.update(compare_live(live, cmap, registry, planned, urls, waiting))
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


def age_split(cur, drifted_ids, window_hours, cadence_hours=1.0, now=None, since=None):
    """Split the drifted set into sync-reachable (transient lag) vs stranded (a leak the hourly
    cure cannot reach, or will not reach before the row leaves its window). Report-only.
    Newest score is taken over ANY axis, the same prefilter the sync uses (_iter_rows), not one axis.
    since (naive UTC, optional): also count drifted rows scored STRICTLY AFTER it as
    `post_last_sync`. Pass the hourly cure's last run time: a drifted row scored BEFORE that run
    was already offered to the cure and is still wrong, so it is not lag (Argon-4, 2026-12-23)."""
    out = {"window_hours": window_hours, "cadence_hours": cadence_hours,
           "transient": 0, "stranded": 0, "stranded_examples": []}
    if since is not None:
        out["post_last_sync"], out["last_sync_at"] = 0, since.isoformat() + "Z"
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
    if since is not None:
        out["post_last_sync"], _ = bucket_by_age([(sid, newest.get(sid)) for sid in ids], since)
    return out


def _parse_utc(s):
    """'2026-12-23T11:17:11Z' (runs.jsonl) or ISO WITH an offset -> naive UTC. None if unparsable
    OR offset-less: a naive stamp could be local time and would bypass staleness (Argon-4 12-23)."""
    try:
        d = _dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d.astimezone(_dt.timezone.utc).replace(tzinfo=None) if d.tzinfo else None


def _naive_utc(d):
    return d.astimezone(_dt.timezone.utc).replace(tzinfo=None) if d.tzinfo else d


def _is_lock_skip(row, now=None) -> bool:
    """PURE. A runs.jsonl row the hourly sync wrote when it found the tier lock busy and did NOT run
    (report.mode == 'skipped', rc exactly int 0, a parseable tz-designated `at`, no error, nothing
    written). It offered no row to the cure, so it is not a cure run. Anything short of that is
    kept as the last run, so page_decision judges it (Argon R1 QA-20270101T134050Z-21116 C2/C3)."""
    if not isinstance(row, dict):
        return False
    rep, rc, at = row.get("report"), row.get("rc"), _parse_utc(row.get("at"))
    now = _naive_utc(now or _dt.datetime.now(_dt.timezone.utc))
    return (isinstance(rep, dict) and rep.get("mode") == "skipped"
            and isinstance(rc, int) and not isinstance(rc, bool) and rc == 0
            and at is not None and at <= now + _dt.timedelta(minutes=5)      # not in the future
            and not row.get("error") and not rep.get("error")
            and not rep.get("written") and not rep.get("changed"))


def last_cure_run(lines, now=None):
    """PURE (self-tested). The newest row of the hourly sync's runs.jsonl lines that is a real cure
    run, passing over lock-skip rows (r12-173: on 2027-01-01 the 11:17Z and 12:17Z cures were
    skipped while ZoTierSyncFollowMain held tier lock 7270019, and the 11:50Z guard read the 11:17Z
    skip row as 'hourly cure alive (rc=0)' and as the post_last_sync cutoff, so 746 drifted rows read
    LAG/0 with the last real cure 93 min old). Any other row, a failed run included, is returned as
    is so page_decision still pages on it. None (UNKNOWN, which pages) when no real run is in view.
    An unparsable newest line is UNKNOWN too: it is never passed over to an older, healthier row."""
    for ln in reversed([ln for ln in lines if ln.strip()]):
        try:
            row = json.loads(ln)
        except ValueError:
            return None
        if _is_lock_skip(row, now):
            continue
        return row
    return None


def read_last_sync_run(path, tail_bytes=16384):
    """Last real cure run of the hourly sync's runs.jsonl (#17356; lock-skip rows passed over,
    see last_cure_run), or None if absent/unreadable/no real run in the tail. Reads only the file's
    tail (the log is append-only). None is UNKNOWN, and page_decision treats UNKNOWN as 'page'
    (never as a healthy cure)."""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - tail_bytes))
            lines = fh.read().decode("utf-8", "replace").splitlines()
        if size > tail_bytes and lines:
            lines = lines[1:]                  # the first line of a mid-file tail is a fragment
        return last_cure_run(lines)
    except (OSError, ValueError, IndexError):
        return None


def _n(x):
    """Strict non-negative int, else None (bool and str are NOT counts)."""
    return x if isinstance(x, int) and not isinstance(x, bool) and x >= 0 else None


PAGE_MODES = ("any", "stranded")


def page_decision(summary, mode, sync_last=None, now=None, cadence_hours=1.0, min_live=10):
    """PURE core (self-tested). Should a DRIFT verdict open/comment the alert issue?

    mode 'any' (default) = page on every drift, as before this flag (the JSON now also carries a
    `page` field). mode 'stranded' stays SILENT only when every one of these is proven:
      * no measurement error, live sample checked >= min_live, live + planner mismatch == 0;
      * age_split present with integer counts, transient + stranded == drift_rows, stranded == 0;
      * post_last_sync == drift_rows: every drifted row was scored AFTER the hourly cure's last
        run, so none was already offered to the cure and left wrong (the cure has not missed it);
      * that last run has rc == 0 (int), a tz-designated `at`, and is no older than 1.25
        cadences and not in the future (> 5 min ahead).
    Anything else, including an unknown mode, PAGES. Transient-only drift with a live cure is lag
    the next hourly tick heals: 6 such pages in 9 days (#17086..#17220, #17739), each cured
    with no human act. This only gates the page; lag_verdict() may then read an unpaged DRIFT
    as LAG/0 when lag_sample_ok() also holds (r12-68). Mode 'any' stays DRIFT/2.
    Residual (documented, not covered): a cure whose WRITE path broke but still exits rc 0 with
    rows_seen 0 -- those rows strand within 2h and the next daily guard pages them as stranded.
    Returns (page: bool, reason: str)."""
    if mode not in PAGE_MODES:
        return True, f"unknown page mode {mode!r} (fail-safe)"
    if mode == "any":
        return True, "page-on=any"
    if summary.get("error"):
        return True, "measurement error"
    ls = summary.get("live_sample")
    if not isinstance(ls, dict) or (_n(ls.get("checked")) or 0) < min_live:
        return True, "live sample missing or too small (fail-safe)"
    mm, pvl = _n(ls.get("mismatch")), _n(ls.get("planner_vs_live_mismatch"))
    if mm is None or pvl is None or mm or pvl:
        return True, f"live sample mismatch={ls.get('mismatch')} planner_vs_live={ls.get('planner_vs_live_mismatch')}"
    full = summary.get("full") or {}
    asp = full.get("age_split")
    if not isinstance(asp, dict):
        return True, "no age_split basis (fail-safe)"
    drift, tr, st = _n(full.get("drift_rows")), _n(asp.get("transient")), _n(asp.get("stranded"))
    if None in (drift, tr, st) or tr + st != drift:
        return True, f"age_split does not account for the drift (drift={drift} transient={tr} stranded={st})"
    if st > 0:
        return True, f"stranded={st}: the hourly cure cannot reach these rows"
    post = _n(asp.get("post_last_sync"))
    if post is None:
        return True, "no post_last_sync basis (pass --sync-runs)"
    if post != drift:
        return True, (f"{drift - post} drifted rows predate the cure's last run "
                      f"({asp.get('last_sync_at')}): it was offered them and left them wrong")
    if not isinstance(sync_last, dict):
        return True, "hourly cure liveness UNKNOWN (no readable runs.jsonl row)"
    rc = sync_last.get("rc")
    if not isinstance(rc, int) or isinstance(rc, bool) or rc != 0:
        return True, f"hourly cure last run rc={rc!r}"
    at = _parse_utc(sync_last.get("at"))
    now = _naive_utc(now or _dt.datetime.now(_dt.timezone.utc))
    if at is None:
        return True, f"hourly cure last run time unparsable/offset-less ({sync_last.get('at')!r})"
    age = now - at
    if age > _dt.timedelta(hours=1.25 * cadence_hours) or age < -_dt.timedelta(minutes=5):
        return True, f"hourly cure last run stale or in the future ({sync_last.get('at')})"
    return False, (f"transient-only ({drift} rows, all scored after the cure's last run, stranded 0, "
                   f"live mismatch 0 of {ls.get('checked')}); hourly cure alive "
                   f"(last {sync_last.get('at')} rc=0) heals it next tick")


def lag_verdict(verdict, rc, mode, paged, sample_ok=False):
    """PURE (self-tested). The tower task's exit code for a DRIFT it chose not to page.

    Only with --page-on stranded, and only when page_decision has PROVEN the drift transient-only
    (every drifted row scored after the hourly cure's last run, stranded 0, live and planner
    mismatch 0, cure last run rc 0 and on time) does DRIFT/2 become LAG/0: lag the next hourly tick
    heals, which no one should act on (r12-05: rc2 every day at 11:50Z because ScoreService
    commits ~1,500 rows between the 11:17Z and 12:17Z cures; 12-28 1486 rows, 12-29 1550, both
    stranded 0, both healed by the next cure). Every other branch is unchanged: mode 'any',
    a paged drift (stranded, predates cure, cure dead/stale/unknown, mismatch, no basis),
    UNKNOWN and OK keep their verdict and rc. paged must be exactly False and sample_ok exactly
    True: main() passes the same live-sample floor that reads UNKNOWN (too small) (fail-safe)."""
    if (rc == 2 and verdict == "DRIFT" and mode == "stranded" and paged is False
            and sample_ok is True):
        return "LAG", 0
    return verdict, rc


def lag_sample_ok(ls, sample_n, pool_n):
    """PURE (self-tested). Is the live sample strong enough to certify LAG? Stricter than
    page_decision's min_live, because LAG turns the task green (Argon R1 QA-20261230T063019Z-22560):
      * every count is an int; no pool_error (pool empty / read failed / every lookup failed);
      * with pool_n > 0, at least half the asked pool rows really compared (the r11-322 stratum
        is neither blind nor collapsed);
      * uniform rows actually compared (checked - pool_checked - hidden_skipped) >= max(10, n//3),
        the floor main() already uses for UNKNOWN (too small), net of hidden rows;
      * uniform lookup errors <= n//10 and pool errors <= pool_n//4 (a degraded /mcp is not lag).
    Anything missing or malformed -> False (stay DRIFT/2)."""
    if not isinstance(ls, dict) or ls.get("pool_error"):
        return False
    c, pc, hid, err, perr = (_n(ls.get(k)) for k in
                             ("checked", "pool_checked", "hidden_skipped", "errors", "pool_errors"))
    sample_n, pool_n = _n(sample_n), _n(pool_n)
    if None in (c, pc, hid, err, perr, sample_n, pool_n):     # non-negative ints only, no bools
        return False
    if pool_n > 0 and pc < max(1, pool_n // 2):
        return False
    if c - pc - hid < max(10, sample_n // 3):
        return False
    return err <= sample_n // 10 and perr <= pool_n // 4


def _self_test_lag() -> None:
    """NEGATIVE CONTROL for lag_verdict: only the unpaged stranded-mode DRIFT flips."""
    assert lag_verdict("DRIFT", 2, "stranded", False) == ("DRIFT", 2)        # sample_ok defaults False
    assert lag_verdict("DRIFT", 2, "stranded", False, 1) == ("DRIFT", 2)     # truthy is not True
    assert lag_verdict("DRIFT", 2, "stranded", False, True) == ("LAG", 0)
    assert lag_verdict("DRIFT", 2, "stranded", True, True) == ("DRIFT", 2)        # paged -> stays red
    assert lag_verdict("DRIFT", 2, "any", False, True) == ("DRIFT", 2)            # default mode unchanged
    assert lag_verdict("DRIFT", 2, "stranded", None, True) == ("DRIFT", 2)        # not a proven False
    assert lag_verdict("DRIFT", 2, "stranded", 0, True) == ("DRIFT", 2)           # falsy is not False
    assert lag_verdict("UNKNOWN (measurement failed)", 3, "stranded", False, True) == \
        ("UNKNOWN (measurement failed)", 3)
    assert lag_verdict("OK", 0, "stranded", False, True) == ("OK", 0)
    assert lag_verdict("DRIFT", 3, "stranded", False, True) == ("DRIFT", 3)       # rc must be exactly 2
    real = {"checked": 220, "errors": 0, "pool_checked": 20, "pool_errors": 0,
            "hidden_skipped": 6, "mismatch": 0, "planner_vs_live_mismatch": 0}       # 12-29T11:50Z
    assert lag_sample_ok(real, 200, 20) is True
    for k, v in [("pool_error", "every pool lookup failed"), ("pool_checked", 0),
                 ("hidden_skipped", 150), ("checked", 85), ("errors", 21), ("pool_errors", 6),
                 ("errors", None), ("hidden_skipped", True), ("checked", "220")]:
        bad = dict(real); bad[k] = v
        assert lag_sample_ok(bad, 200, 20) is False, (k, v)
    assert lag_sample_ok({k: v for k, v in real.items() if k != "hidden_skipped"}, 200, 20) is False
    assert lag_sample_ok(None, 200, 20) is False
    assert lag_sample_ok(dict(real, hidden_skipped=-500, errors=-1, pool_errors=-1), 200, 20) is False
    assert lag_sample_ok(dict(real, pool_checked=9), 200, 20) is False             # pool collapsed
    assert lag_sample_ok(dict(real, checked=20, pool_checked=0, hidden_skipped=0), True, False) is False
    assert lag_sample_ok(dict(real, pool_checked=0, checked=200), 200, 0) is True   # no pool asked


def _self_test_page() -> None:
    """NEGATIVE CONTROL for page_decision: each fail-safe branch must PAGE, and only the one
    fully-proven transient case may stay silent."""
    now = _dt.datetime(2026, 12, 23, 11, 50)
    ok_run = {"at": "2026-12-23T11:17:11Z", "rc": 0}

    def base():
        return {"full": {"drift_rows": 1877,
                         "age_split": {"transient": 1877, "stranded": 0, "post_last_sync": 1877}},
                "live_sample": {"checked": 200, "mismatch": 0, "planner_vs_live_mismatch": 0}}

    def pages(s=None, run=ok_run, mode="stranded", at=now):
        return page_decision(base() if s is None else s, mode, run, at)[0]

    assert pages(mode="any") is True
    assert pages() is False                                                  # the one silent case
    assert pages(at=now.replace(tzinfo=_dt.timezone.utc)) is False           # aware now accepted
    assert pages(mode="Stranded") is True                                    # unknown mode
    for path, val in [(("full", "age_split", "stranded"), 1),
                      (("full", "age_split", "stranded"), None),
                      (("full", "age_split", "stranded"), "0"),
                      (("full", "age_split", "transient"), 1000),            # split != drift
                      (("full", "age_split", "post_last_sync"), 1876),       # cure already missed one
                      (("full", "age_split", "post_last_sync"), None),
                      (("live_sample", "mismatch"), 1),
                      (("live_sample", "planner_vs_live_mismatch"), 1),
                      (("live_sample", "checked"), 0),
                      (("live_sample", "checked"), None)]:
        s = base(); d = s
        for k in path[:-1]:
            d = d[k]
        d[path[-1]] = val
        assert pages(s) is True, path
    s = base(); del s["full"]["age_split"]; assert pages(s) is True
    s = base(); del s["live_sample"]; assert pages(s) is True
    s = base(); s["error"] = "x"; assert pages(s) is True
    assert pages(run=None) is True                                           # liveness unknown
    assert pages(run={"at": ok_run["at"], "rc": 1}) is True
    assert pages(run={"at": ok_run["at"], "rc": False}) is True              # bool is not rc 0
    assert pages(run={"at": ok_run["at"]}) is True
    assert pages(run={"at": "2026-12-23T10:17:02Z", "rc": 0}) is True        # missed one tick (93 min)
    assert pages(run={"at": "2026-12-23T12:17:02Z", "rc": 0}) is True        # in the future
    assert pages(run={"at": "2026-12-23T11:17:11", "rc": 0}) is True         # offset-less
    assert pages(run={"at": "garbage", "rc": 0}) is True
    _self_test_skip_rows()


def _self_test_skip_rows() -> None:
    """TWO-POLE for last_cure_run (r12-173), on the 2027-01-01 runs.jsonl tail: the newest row is a
    lock-skip, so the OLD read (newest row) says 'cure alive' and stays silent; the real last cure
    is 93 min old at the 11:50Z guard and must PAGE."""
    skip = ('{"at": "%s", "since_hours": 3.0, "rc": 0, "report": {"mode": "skipped", "since_hours": 3.0,'
            ' "reason": "tier lock 7270019 is held by another tier sync, backfill or guard"}}')
    apply_ = ('{"at": "%s", "since_hours": 3.0, "rc": 0, "report": {"mode": "apply", "since_hours": 3.0,'
              ' "rows_seen": 1005, "changed": 0, "held_back_untouched": 0}}')
    tail = [apply_ % "2027-01-01T10:17:03Z", skip % "2027-01-01T11:17:02Z", ""]
    now = _dt.datetime(2027, 1, 1, 11, 50, 1)
    s = {"full": {"drift_rows": 746,
                  "age_split": {"transient": 746, "stranded": 0, "post_last_sync": 746}},
         "live_sample": {"checked": 220, "mismatch": 0, "planner_vs_live_mismatch": 0}}
    old_read = json.loads([ln for ln in tail if ln.strip()][-1])               # pre-r12-173 reader
    assert page_decision(s, "stranded", old_read, now)[0] is False              # RED pole: false calm
    got = last_cure_run(tail)
    assert got["at"] == "2027-01-01T10:17:03Z", got                             # skip passed over
    assert page_decision(s, "stranded", got, now)[0] is True                    # GREEN pole: pages
    assert last_cure_run([skip % "2027-01-01T11:17:02Z"] * 3) is None           # only skips: UNKNOWN
    assert last_cure_run([]) is None
    assert last_cure_run([apply_ % "2027-01-01T10:17:03Z", "{not json"]) is None  # never reach past junk
    failed = '{"at": "2027-01-01T11:17:02Z", "rc": 1, "report": {"mode": "skipped"}}'
    assert last_cure_run([apply_ % "2027-01-01T10:17:03Z", failed])["rc"] == 1   # rc!=0 is kept (pages)
    boolrc = '{"at": "2027-01-01T11:17:02Z", "rc": false, "report": {"mode": "skipped"}}'
    assert last_cure_run([apply_ % "2027-01-01T10:17:03Z", boolrc])["rc"] is False  # bool rc kept
    fresh = [skip % "2027-01-01T10:17:03Z", apply_ % "2027-01-01T11:17:02Z"]
    assert last_cure_run(fresh)["at"] == "2027-01-01T11:17:02Z"                 # apply newest: unchanged
    assert page_decision(s, "stranded", last_cure_run(fresh), now)[0] is False  # proven case still silent
    fresh_apply = apply_ % "2027-01-01T11:17:03Z"                                # C2/C3: not a clean skip
    for bad, pages_too in [('{"at": "2027-01-01T11:30:00Z", "rc": 0.0, "report": {"mode": "skipped"}}', True),
                           ('{"at": "garbage", "rc": 0, "report": {"mode": "skipped"}}', True),
                           ('{"at": "2027-01-01T11:30:00", "rc": 0, "report": {"mode": "skipped"}}', True),
                           ('{"at": "2099-01-01T00:00:00Z", "rc": 0, "report": {"mode": "skipped"}}', True),
                           ('{"at": "2027-01-01T11:30:00Z", "rc": 0, "error": "x", "report": {"mode": "skipped"}}', None),
                           ('{"at": "2027-01-01T11:30:00Z", "rc": 0, "report": {"mode": "skipped", "written": 5}}', None),
                           ('{"at": "2027-01-01T11:30:00Z", "rc": 0, "report": {"mode": "skipped", "changed": 5}}', None)]:
        kept = last_cure_run([fresh_apply, bad], now)
        assert kept == json.loads(bad), bad                                     # kept, judged as last run
        if pages_too:                                                           # (the last three are as
            assert page_decision(s, "stranded", kept, now)[0] is True, bad      #  page_decision always read)
    import tempfile, os                                                         # the file-tail path
    fd, p = tempfile.mkstemp(suffix=".jsonl")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("\n".join([apply_ % "2026-12-31T00:17:03Z"] * 200 + tail) + "\n")
        assert os.path.getsize(p) > 16384
        assert read_last_sync_run(p)["at"] == "2027-01-01T10:17:03Z"           # skip passed over in file
        assert read_last_sync_run(p, tail_bytes=len(skip % "x") + 40) is None   # tail = fragment + skip only
    finally:
        os.remove(p)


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
    _self_test_lag()
    print("self-test OK: fresh->transient, old/none->stranded, cutoff-shift flips 'old', "
          "aware->UTC, window-minus-cadence margin (control); page-on=stranded pages on every "
          "fail-safe branch and is silent only for proven transient + live cure; only that unpaged "
          "case reads LAG rc0")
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
    ap.add_argument("--pool-sample", type=int, default=20,
                    help="extra live lookups drawn from the agent-payments pool, where the tower and "
                         "Fly allowlists can differ (r11-322); 0 = uniform sample only, as before")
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
                         "hourly cure is not proven alive via --sync-runs. An unpaged (proven "
                         "transient-only) DRIFT then reads verdict LAG, rc 0 (r12-68).")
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
    # Read the cure's last run BEFORE the full pass, so age_split can count drifted rows scored
    # after it (post_last_sync). Only --sync-runs adds that key; without it the output is as before.
    sync_last = read_last_sync_run(a.sync_runs) if a.sync_runs else None
    sync_since = _parse_utc(sync_last.get("at")) if isinstance(sync_last, dict) else None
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
        waiting, basis = load_waiting(a.origin)
        summary["decided_waiting_for_deploy"] = {"basis": basis}
        if not a.skip_full:
            B.take_tier_lock(conn, a.lock_wait_s)
            from collections import Counter
            st = Counter()
            drifted_ids, wait_changes = [], []
            for batch in B.iter_rows(cur, None):
                ch, s = B.plan(batch, B.withheld(cur, batch), B.other_records(cur, batch))
                st.update(s)
                url = {r[0]: r[3] for r in batch}
                # old = the register's tier, new = what this checkout derives (the served code's answer)
                wait = {c[0] for c in ch if is_waiting(waiting, url[c[0]], c[1], c[2])}
                wait_changes.extend(c for c in ch if c[0] in wait)
                drifted_ids.extend(c[0] for c in ch if c[0] not in wait)
            for _sid, old, new in wait_changes:
                st["changed"] -= 1
                st[f"t:{old}->{new}"] -= 1
            summary["decided_waiting_for_deploy"].update(rows=len(wait_changes), examples=[
                {"server_id": s, "register": o, "served_rule": n} for s, o, n in wait_changes[:5]])
            summary["full"] = {"drift_rows": st["changed"], "unchanged": st["unchanged"],
                               "held_back_untouched": st["held_back_untouched"],
                               "transitions": {k[2:]: v for k, v in sorted(st.items()) if k.startswith("t:") and v}}
            B.release_tier_lock(conn)      # the paced live sample is light: do not hold up the sync
            # Report-only: is the drift normal sub-sync-interval lag, or a stranded tail the hourly
            # --since-hours cure can never reach? (verdict/alert below are unchanged.)
            summary["full"]["age_split"] = age_split(cur, drifted_ids, a.sync_window_hours,
                                                   a.sync_cadence_hours, since=sync_since)
        summary["live_sample"] = sample(conn, a.sample, a.origin, a.pool_sample, waiting)
        conn.close()
    except Exception as e:  # noqa: BLE001
        summary["error"] = f"{type(e).__name__}: {e}"[:400]
        if getattr(e, "holder", None) is not None:
            summary["lock_holder"] = e.holder    # report-only: who held the tier lock (r12-178)
        rc = 3
    if rc == 0:
        ls = summary["live_sample"]
        if ls["checked"] - ls.get("pool_checked", 0) < max(10, a.sample // 3):
            summary["verdict"] = "UNKNOWN (live sample too small)"
            rc = 3
        drift = (summary.get("full", {}).get("drift_rows", 0) + ls["mismatch"]
                 + ls["planner_vs_live_mismatch"])
        if drift:
            summary["verdict"] = "DRIFT"
            rc = 2
        elif rc == 0:
            summary["verdict"] = ("OK (pool stratum unavailable: %s)" % ls["pool_error"]
                                  if ls.get("pool_error") else "OK")
    else:
        summary["verdict"] = "UNKNOWN (measurement failed)"
    page = False
    if rc == 2 and a.alert:
        page, why = page_decision(summary, a.page_on, sync_last, cadence_hours=a.sync_cadence_hours)
        summary["page"] = {"mode": a.page_on, "paged": page, "reason": why}
        sample_ok = lag_sample_ok(summary.get("live_sample"), a.sample, a.pool_sample)
        summary["verdict"], rc = lag_verdict(summary["verdict"], rc, a.page_on, page, sample_ok)
    if a.status_out:
        Path(a.status_out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.status_out).write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    print(json.dumps(summary, indent=1, default=str))
    if page:
        alert(summary)
    return rc


if __name__ == "__main__":
    sys.exit(main())
