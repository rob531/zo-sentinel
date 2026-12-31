"""perspective_query_api.py -- the Perspectives read surface (v1.2).

GET /api/perspectives/{id}/servers and /api/perspectives/adhoc/servers compile
facet_filters into parameterized SQL over mcp_server_registry, with axis facets
applied as EXISTS subqueries on mcp_llm_axis_scores at the LATEST global
model_version. Fully deterministic -- zero LLM, zero string interpolation of
values (everything is bound parameters via the ORM).

v1.2 (treewalk 2026-07-03 + council ruling): the v1.1 implementation
materialized EVERY matching ORM row per request (21k+ for a saved "High &
Critical" view; 80k unfiltered) and paginated/counted in Python -- the 10-20s
stall found live. Now:
  - total   = SQL count(*)
  - page    = ORDER BY server_id LIMIT/OFFSET (deterministic pagination)
  - trust_band filtering happens in SQL via the same CASE banding expression
    the facet service uses (identical boundary arithmetic -- keep in sync)
  - facet_counts are CONDITIONAL and cover EVERY facet group (registry,
    trust_band, and all 7 axes), computed SQL-side with standard faceted-nav
    "exclude own group" semantics: group X is counted with all active filters
    EXCEPT X applied, so OR-within-group options stay meaningfully clickable.
    An empty filter set is the global universe and is served from the shared
    TTL cache (facet_enum_service.cached_facets).
Covering indexes for the count queries live in migrations/versions/0006 (on
prod they are pre-created CONCURRENTLY via fly proxy; the migration is an
IF NOT EXISTS no-op there -- see the migration docstring).
"""
from __future__ import annotations

import json
import logging
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from app.paging import max_page
from sqlalchemy import and_, case, exists, false, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.bg_value import BackgroundValue
from app.db import SessionLocal, get_session
from app.read_surface_guard import (SNAPSHOT_REFRESH_SECONDS, SNAPSHOT_TTL_SECONDS,
                                    RequestDeadline, SharedSnapshot,
                                     is_statement_timeout)
from app.models import McpLlmAxisScore, McpServerRegistry, ServerIdentity, VulnLink
from facet_enum_service import (AXES, REGISTRY_FACETS, TRUST_BANDS,
                                cached_facets, latest_global_model_version)
from perspective_model import get_perspective, validate_facet_filters
from verdict_breakdown_api import Principal, get_principal

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["perspectives"])

MAX_PAGE_SIZE = 100


def _vuln_facets_on() -> bool:
    """FU-005: the has_known_cve facet obeys the same vuln kill-switch as
    vuln_facet_extension.extend_facets -- off => the key compiles to NOTHING
    and contributes no counts (zero claims, zero trace)."""
    try:
        from vuln_facet_extension import kill_switch_on
        return kill_switch_on()
    except Exception:
        return False   # fail-closed, same as the facet enumerator


def _cve_member_pred():
    """EXISTS predicate: server has >=1 exact vuln_link row -- the same
    membership rule vuln_facet_extension.extend_facets counts."""
    return exists(select(VulnLink.advisory_id).where(
        VulnLink.server_id == McpServerRegistry.server_id))


def _trust_bounds(db: Session) -> Tuple[float, float]:
    """Live [lo, hi] of trust_score; (0.0, 0.0) when the column is empty."""
    lo, hi = db.execute(select(func.min(McpServerRegistry.trust_score),
                               func.max(McpServerRegistry.trust_score))).one()
    return (float(lo) if lo is not None else 0.0,
            float(hi) if hi is not None else 0.0)


def _band_expr(lo: float, hi: float):
    """Portable SQL CASE mapping trust_score -> quartile band label.
    MUST stay arithmetically identical to facet_enum_service.trust_band_for
    (same equal-width banding, same inclusive edges), or filtered counts
    diverge from displayed counts."""
    width = (hi - lo) / 4.0
    ts = McpServerRegistry.trust_score
    return case((ts < lo + width, TRUST_BANDS[0]),
                (ts < lo + 2 * width, TRUST_BANDS[1]),
                (ts < lo + 3 * width, TRUST_BANDS[2]),
                else_=TRUST_BANDS[3])


# r11-245: a perspective lists SERVERS, not directory listings (same rule as /servers,
# r11-210 #19490). An alias listing's page shows its canonical's assessment, so keyed on
# its own registry tier it sat in the wrong view (prod: 12,228 alias listings stored
# HIGH/CRITICAL; 50/300 sampled show the page a lower tier) and every alias of a listed
# server was counted twice. The canonical listing carries the server. Applied to every
# predicate set (count, page, conditional facets, trust-diff membership) so they agree.
# Kill switch: IDENTITY_RESOLVE=0 (app.identity.enabled) -> per-listing, as before.
def _not_alias_pred():
    from app.identity import enabled
    if not enabled():
        return None
    return ~exists(select(ServerIdentity.server_id).where(and_(
        ServerIdentity.server_id == McpServerRegistry.server_id,
        ServerIdentity.canonical_server_id != ServerIdentity.server_id)))


# r11-315: a held-back agent-payments listing (served_tier.is_hidden) has its tier, verdict,
# trust score and axis labels withheld on every per-server surface (_serialize_rows marks the
# row tier_withheld), but the registry still holds the stale pre-recalibration labels. A view
# filtered on one of those LABEL groups, or a count grouped by one, published the withheld
# label anyway: {risk_tier: [CRITICAL]} returned and counted hidden pool members, so the filter
# was an oracle for the label the page withholds. Hidden pool members are now left out of
# every label predicate and every label count (the r11-174 / r11-309 rule). A view on a
# non-label group (registry_source) still lists them, their labels withheld.
# The exact set (risk_tier_by_source_report_api.hidden_pool_rows_from) is read off the
# request path; on prod NOT IN over its ~1.5k ids costs 0.45->0.49s / 1.0->1.3s per count.
# Unknown (cold process, failed read) -> no predicate, the behaviour before r11-315, until the
# read lands (~30s): the _pool_sql text superset instead measured 2.2-2.7s per statement
# (~15 per conditional fan-out, a 503) and withheld ~2.1k ordinary servers (glide tie-break B,
# reversible; the r11-309 count posture).
LABEL_GROUPS = ("risk_tier", "verdict", "trust_band")


def is_label_group(key: str) -> bool:
    return key in LABEL_GROUPS or key.startswith("axis:")


def _compute_hidden_pool_ids() -> frozenset:
    """The hidden pool server_ids in their own session. A failed read RAISES (the last good
    set stays, BackgroundValue)."""
    from sqlalchemy import text as _text
    from risk_tier_by_source_report_api import hidden_pool_rows_from
    with SessionLocal() as db:
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            db.execute(_text("SELECT set_config('statement_timeout', '60000', true)"))
        return frozenset(r.server_id for r in hidden_pool_rows_from(db))


# first_wait=0: compile_filters runs once per statement (a request issues ~15), so a cold
# process must never block on this read (red-team r11-315: a 1.5s join per statement stacked
# past the client abort).
_HIDDEN_POOL_IDS = BackgroundValue(_compute_hidden_pool_ids, ttl=600.0, err_ttl=300.0,
                                   first_wait=0.0, name="perspective_hidden_pool_ids")


_HIDDEN_POOL_BIND_CAP = 20000


def _hidden_pool_pred():
    """Predicate leaving hidden pool listings out; None when none are hidden or the set is
    not known yet (fail open, see above)."""
    try:
        ids = _HIDDEN_POOL_IDS.get()
    except Exception:  # noqa: BLE001
        log.info("hidden pool ids unavailable; label views as stored", exc_info=True)
        ids = None
    if not ids:
        return None
    if len(ids) > _HIDDEN_POOL_BIND_CAP:
        # one bind per id; Postgres refuses > 32,767 parameters in a statement, which would
        # fail every label view (red-team r11-315 round 2). Fail open, loudly.
        log.warning("hidden pool %d ids > cap %d; label views as stored", len(ids),
                    _HIDDEN_POOL_BIND_CAP)
        return None
    return McpServerRegistry.server_id.not_in(sorted(ids))


def compile_filters(filters: dict, model_version: Optional[str],
                    exclude: Optional[str] = None,
                    trust_bounds: Optional[Tuple[float, float]] = None,
                    label_count: bool = False):
    """facet_filters -> list of SQLAlchemy predicates over McpServerRegistry.
    Values are ALWAYS bound parameters -- never interpolated. `exclude` drops
    one facet group (exclude-own-group conditional counting). trust_band is
    resolved in SQL when trust_bounds is supplied; with no live range it
    compiles to FALSE (no row can be in any band). Hidden pool listings are left out
    when a label group is filtered or `label_count` says the caller groups by one
    (r11-315)."""
    preds = []
    label_on = label_count
    for key, values in (filters or {}).items():
        if key == exclude:
            continue
        if is_label_group(key):
            label_on = True
        vals = [str(v) for v in values]
        if key in REGISTRY_FACETS:
            preds.append(getattr(McpServerRegistry, key).in_(vals))
        elif key == "trust_band":
            if trust_bounds and trust_bounds[1] > trust_bounds[0]:
                preds.append(and_(McpServerRegistry.trust_score.is_not(None),
                                  _band_expr(*trust_bounds).in_(vals)))
            else:
                preds.append(false())
        elif key == "has_known_cve":
            # FU-005: boolean vuln facet -- validated against the enum since
            # extend_facets, but silently DROPPED here until now.
            if not _vuln_facets_on():
                continue   # kill-switch off: ignored, exactly like before
            want = {str(v).lower() for v in vals}
            if want == {"true"}:
                preds.append(_cve_member_pred())
            elif want == {"false"}:
                preds.append(~_cve_member_pred())
            # true+false selected = the whole universe -> no predicate
        elif key.startswith("axis:") and model_version:
            axis = key[len("axis:"):]
            preds.append(exists(
                select(McpLlmAxisScore.id).where(and_(
                    McpLlmAxisScore.server_id == McpServerRegistry.server_id,
                    McpLlmAxisScore.axis_name == axis,
                    McpLlmAxisScore.label.in_(vals),
                    McpLlmAxisScore.model_version == model_version,
                ))))
    if filters:
        # Any filtered view, including its exclude-own-group facet counts. The empty
        # selection is the global universe served from the shared facet cache, unchanged.
        na = _not_alias_pred()
        if na is not None:
            preds.append(na)
    if label_on:
        hp = _hidden_pool_pred()
        if hp is not None:
            preds.append(hp)
    return preds


def conditional_facet_counts(db: Session, filters: dict,
                             model_version: Optional[str],
                             trust_bounds: Tuple[float, float],
                             deadline: Optional[RequestDeadline] = None) -> Dict[str, list]:
    """Counts for EVERY facet group against the current selection
    (exclude-own-group semantics). Empty selection = the global universe,
    served from the shared TTL cache -- zero extra queries.

    FU-1665: this is the fan-out -- ~13 statements (3 registry GROUP-BYs +
    trust_band + 2 cve + 7 axis EXISTS GROUP-BYs). When `deadline` is supplied,
    re-arm the per-statement timeout to the REMAINING request budget before each
    one, so their cumulative wall-time is bounded (an overrun raises the same
    statement-timeout the caller maps to 503). With no deadline the behaviour is
    unchanged (query_membership / self-test paths)."""
    if not filters:
        return cached_facets(db)

    def _arm() -> None:
        if deadline is not None:
            deadline.arm(db)

    counts: Dict[str, list] = {}

    for group in REGISTRY_FACETS:
        _arm()
        preds = compile_filters(filters, model_version, exclude=group,
                                trust_bounds=trust_bounds,
                                label_count=is_label_group(group))
        col = getattr(McpServerRegistry, group)
        q = select(col, func.count()).where(col.is_not(None))
        if preds:
            q = q.where(and_(*preds))
        rows = db.execute(q.group_by(col)).all()
        counts[group] = sorted(
            ({"value": str(v), "count": int(c)} for v, c in rows if v),
            key=lambda d: -d["count"])

    band_counts = {b: 0 for b in TRUST_BANDS}
    lo, hi = trust_bounds
    if hi > lo:
        _arm()
        preds = compile_filters(filters, model_version, exclude="trust_band",
                                trust_bounds=trust_bounds, label_count=True)
        band = _band_expr(lo, hi)
        q = (select(band, func.count())
             .where(McpServerRegistry.trust_score.is_not(None)))
        if preds:
            q = q.where(and_(*preds))
        for b, c in db.execute(q.group_by(band)):
            band_counts[str(b)] = int(c)
    counts["trust_band"] = [{"value": b, "count": band_counts[b]}
                            for b in TRUST_BANDS]

    # FU-005: has_known_cve conditional counts -- same exclude-own-group
    # semantics as every other group; absent entirely when the kill-switch
    # is off (mirrors extend_facets: an off switch leaves zero trace).
    if _vuln_facets_on():
        _arm()
        preds = compile_filters(filters, model_version, exclude="has_known_cve",
                                trust_bounds=trust_bounds)
        base = select(func.count()).select_from(McpServerRegistry)
        if preds:
            base = base.where(and_(*preds))
        n_cve = int(db.execute(base.where(_cve_member_pred())).scalar_one())
        _arm()
        n_clean = int(db.execute(base.where(~_cve_member_pred())).scalar_one())
        counts["has_known_cve"] = [{"value": "true", "count": n_cve},
                                   {"value": "false", "count": n_clean}]

    if model_version:
        # FU-1722: the 7 axis facets are the dominant cost of this fan-out -- each
        # is an EXISTS GROUP-BY over mcp_llm_axis_scores (~4.7M rows on the Fly PG),
        # and 7 of them in series are what push a curated perspective past the
        # request read budget -> HTTP 503 ("this perspective is too large to serve
        # right now", WEBUI-NIGHTLY 503s on "High & Critical risk" / "Official &
        # established"). When NO axis facet is selected, exclude-own-group is a
        # no-op for every axis (there is no `axis:` key to exclude), so all 7 share
        # ONE identical predicate and collapse into a SINGLE `GROUP BY axis_name,
        # label` scan -- result-identical (count(distinct server_id) within each
        # axis_name partition == the per-axis count) but one statement, not seven.
        # When an axis facet IS selected the exclude-own-group predicate differs
        # per axis, so the merge is unsound there -> keep the per-axis loop.
        axis_selected = any(k.startswith("axis:") and k[len("axis:"):] in AXES
                            for k in filters)
        if not axis_selected:
            _arm()
            # No axis key present, so exclude=<any axis> leaves the shared
            # registry/trust/cve predicate unchanged -- identical for all 7 axes.
            preds = compile_filters(filters, model_version,
                                    exclude="axis:" + AXES[0],
                                    trust_bounds=trust_bounds, label_count=True)
            member = select(McpServerRegistry.server_id).where(
                McpServerRegistry.server_id == McpLlmAxisScore.server_id)
            if preds:
                member = member.where(and_(*preds))
            q = (select(McpLlmAxisScore.axis_name, McpLlmAxisScore.label,
                        func.count(func.distinct(McpLlmAxisScore.server_id)))
                 .where(McpLlmAxisScore.model_version == model_version,
                        McpLlmAxisScore.axis_name.in_(AXES),
                        McpLlmAxisScore.label.is_not(None),
                        exists(member))
                 .group_by(McpLlmAxisScore.axis_name, McpLlmAxisScore.label))
            by_axis: Dict[str, list] = {a: [] for a in AXES}
            for axis_name, label, c in db.execute(q):
                if axis_name in by_axis and label is not None:
                    by_axis[axis_name].append(
                        {"value": str(label), "count": int(c)})
            for axis in AXES:
                counts[f"axis:{axis}"] = sorted(by_axis[axis],
                                                key=lambda d: -d["count"])
        else:
            for axis in AXES:
                _arm()
                gkey = f"axis:{axis}"
                preds = compile_filters(filters, model_version, exclude=gkey,
                                        trust_bounds=trust_bounds, label_count=True)
                member = select(McpServerRegistry.server_id).where(
                    McpServerRegistry.server_id == McpLlmAxisScore.server_id)
                if preds:
                    member = member.where(and_(*preds))
                q = (select(McpLlmAxisScore.label,
                            func.count(func.distinct(McpLlmAxisScore.server_id)))
                     .where(McpLlmAxisScore.model_version == model_version,
                            McpLlmAxisScore.axis_name == axis,
                            McpLlmAxisScore.label.is_not(None),
                            exists(member))
                     .group_by(McpLlmAxisScore.label))
                counts[gkey] = sorted(
                    ({"value": str(v), "count": int(c)} for v, c in db.execute(q)),
                    key=lambda d: -d["count"])
    return counts


_LATEST = object()


def query_membership(db: Session, filters: dict, model_version=_LATEST,
                     hidden: Optional[frozenset] = None) -> Dict[str, Optional[str]]:
    """Live {server_id: risk_tier} for a filter set -- tuple rows only, no ORM
    hydration, no facet counts. This is what trust-diff snapshots/diffs use
    (the v1.1 path materialized the full ORM result with page_size=1e9).
    `model_version` pins the axis predicates to one model (r11-166 like-with-like
    trust-diff); omitted -> the current global latest, exactly as before.

    r11-319: `hidden` is the exact hidden pool id set (served_tier.is_hidden). Given it,
    a label view leaves those listings out whatever the cached predicate knows, and any
    other view keeps them with tier None (withheld): the registry tier of a hidden row is
    the stale pre-recalibration label every per-server surface withholds, and a snapshot
    or event that stores it serves it back (GET /perspectives/{id}/events)."""
    mv = latest_global_model_version(db) if model_version is _LATEST else model_version
    bounds = _trust_bounds(db)
    preds = compile_filters(filters, mv, trust_bounds=bounds)
    q = select(McpServerRegistry.server_id, McpServerRegistry.risk_tier)
    if preds:
        q = q.where(and_(*preds))
    out = {sid: (tier or "") for sid, tier in db.execute(q)}
    if hidden:
        if any(is_label_group(k) for k in (filters or {})):
            return {sid: t for sid, t in out.items() if sid not in hidden}
        return {sid: (None if sid in hidden else t) for sid, t in out.items()}
    return out


class HiddenPoolUnknown(RuntimeError):
    """The exact hidden pool set is not known yet (cold process or failed read)."""


def hidden_pool_ids(db: Optional[Session] = None) -> frozenset:
    """The exact hidden pool id set for trust-diff. Cached (_HIDDEN_POOL_IDS); when it is
    not known, an off-request caller that passes `db` (the cadence worker, an event-queueing
    diff, a snapshot) reads it now on that session; without `db` it raises
    HiddenPoolUnknown. Never an empty set standing in for 'unknown': trust-diff stores
    tiers, so it fails closed where label views fail open (r11-315)."""
    try:
        ids = _HIDDEN_POOL_IDS.get()
    except Exception:  # noqa: BLE001
        log.info("hidden pool ids unavailable", exc_info=True)
        ids = None
    if ids is None:
        if db is None:
            raise HiddenPoolUnknown("hidden pool set not known yet")
        from risk_tier_by_source_report_api import hidden_pool_rows_from
        ids = [r.server_id for r in hidden_pool_rows_from(db)]
    return frozenset(ids)


def query_perspective_servers(db: Session, filters: dict, page: int = 1,
                              page_size: int = 25) -> Tuple[List[dict], int, Dict[str, list]]:
    """(servers, total, facet_counts) for a facet filter set -- all SQL-side."""
    # Bound the faceted read. A large curated view ("High & Critical risk") runs a
    # count(*), a page query, and 7-axis conditional facet_counts (EXISTS subqueries)
    # over the full registry on the small Fly PG -- the v1.2 rewrite cut the 10-20s
    # Python stall but the SQL path can still exceed every client timeout
    # (WEBUI-NIGHTLY-08c2083e: curated perspective 15s client abort). SET LOCAL
    # statement_timeout makes the DB cancel a runaway query so the failure is a fast
    # honest 503, not a worker-pinning hang. No-op on sqlite (dev/CI).
    #
    # FU-1665: a single arm bounds each statement to 8s but NOT their SUM. This
    # route fans out to ~15-17 statements (count + page + conditional_facet_counts'
    # ~13), each 1-2s and under the 8s cancel, so the total accumulates past the
    # 15s client abort with no 503 (the silent /perspectives timeout). A
    # RequestDeadline re-arms the per-statement timeout to the REMAINING request
    # budget before each statement, so the cumulative wall-time is bounded and an
    # overrun surfaces as the same statement-timeout -> 503 handled below.
    deadline = RequestDeadline()
    try:
        deadline.arm(db)
        mv = latest_global_model_version(db)
        bounds = _trust_bounds(db)
        preds = compile_filters(filters, mv, trust_bounds=bounds)
        where = and_(*preds) if preds else None

        deadline.arm(db)
        count_q = select(func.count()).select_from(McpServerRegistry)
        if where is not None:
            count_q = count_q.where(where)
        total = int(db.execute(count_q).scalar_one())

        deadline.arm(db)
        rows_q = select(McpServerRegistry)
        if where is not None:
            rows_q = rows_q.where(where)
        rows_q = (rows_q.order_by(McpServerRegistry.server_id)
                  .limit(page_size).offset(max(0, (page - 1) * page_size)))
        page_rows = list(db.execute(rows_q).scalars())

        facet_counts = conditional_facet_counts(db, filters or {}, mv, bounds,
                                                deadline=deadline)
        deadline.arm(db)
        servers = _serialize_rows(db, page_rows)
    except OperationalError as e:
        if is_statement_timeout(e):
            raise HTTPException(
                status_code=503,
                detail=("this perspective is too large to serve right now -- the query "
                        "exceeded the read budget; retry shortly or narrow the filters"),
            ) from e
        raise

    return servers, total, facet_counts


# r11-240: a perspective page row is the server as its public page shows it. The row
# set is registry LISTINGS, and the listing's own risk_tier/verdict is not what the
# page shows: an alias listing's page shows its canonical's assessment (prod 8/60
# alias members contradicted, 4 HIGH/CRITICAL shown lower), and a held-back
# agent-payments listing's page withholds its tier while the registry column keeps the
# over-rated label (10/60 hidden pool members were listed with a tier). Same rule as
# /servers/search (server_registry_search_api._shown_tiers): tier from the canonical,
# pool tiers from the served model only. Membership, total and facet counts are
# unchanged (they still count listings).
# app.identity.canonical_map fails open to the listing itself, the same posture as
# /servers/search; any other identity/pool failure leaves every row without a tier.
def _serialize_rows(db: Session, page_rows) -> List[dict]:
    from served_tier import TIERS, held_back, is_hidden
    from verdict_breakdown_api import _latest_model_version
    try:
        with db.begin_nested():
            from app.identity import canonical_map
            from app.rating_view import record_gates
            from server_registry_search_api import _payments_pool_tiers
            cmap = canonical_map(db, [r.server_id for r in page_rows])
            have = {r.server_id: r for r in page_rows}
            missing = set(cmap.values()) - set(have)
            if missing:
                have.update((c.server_id, c) for c in db.execute(
                    select(McpServerRegistry).where(
                        McpServerRegistry.server_id.in_(missing))).scalars())
            canon_row = {r.server_id: have.get(cmap.get(r.server_id, r.server_id), r)
                         for r in page_rows}
            # One canonical resolution for tier, verdict and pool (a second lookup could
            # disagree with this one), then _shown_tiers' pool rule on those subjects.
            subjects = {c.server_id: c for c in canon_row.values()}
            pool = {sid for sid, c in subjects.items()
                    if held_back(c.name, c.description, c.url)}
            hidden = {sid for sid in pool
                      if is_hidden(subjects[sid].name, subjects[sid].description,
                                   subjects[sid].url, _latest_model_version(db, sid))}
            released = _payments_pool_tiers(
                db, [subjects[sid] for sid in sorted(pool - hidden)])
            # A public report, version floor or decided rating shows through the hold.
            stated = {sid: g["published_overall_risk"]
                      for sid, g in (record_gates(db, hidden) if hidden else {}).items()}
            shown = {r.server_id: (stated.get(canon_row[r.server_id].server_id) if canon_row[r.server_id].server_id in hidden else
                                   released.get(canon_row[r.server_id].server_id,
                                                canon_row[r.server_id].risk_tier))
                     for r in page_rows}
    except Exception as e:  # noqa: BLE001
        if is_statement_timeout(e):
            raise   # the caller answers the read-budget 503
        # Identity/pool read failed: which server a listing belongs to is unknown, so no
        # row claims a tier (Control a: unreachable -> unknown, never a guessed tier).
        log.warning("perspective row tier read failed; tiers withheld", exc_info=True)
        return [{
            "server_id": r.server_id, "name": r.name, "url": r.url,
            "registry_source": r.registry_source, "risk_tier": None, "verdict": None,
            "trust_score": None, "tier_unavailable": True,
            "last_assessed": r.last_assessed.isoformat() if r.last_assessed else None,
        } for r in page_rows]
    out = []
    for r in page_rows:
        c = canon_row[r.server_id]
        tier = shown.get(r.server_id)
        verdict, trust = c.verdict, c.trust_score
        if c.server_id in hidden:
            verdict, trust = None, None
        elif c.server_id in pool:
            # released pool server: the registry cache can still hold the over-rated
            # label, so a tier-valued verdict follows the published tier
            trust = None
            if isinstance(verdict, str) and verdict.strip().upper() in TIERS:
                verdict = tier
        row = {
            "server_id": r.server_id, "name": r.name, "url": r.url,
            "registry_source": r.registry_source, "risk_tier": tier,
            "verdict": verdict, "trust_score": trust,
            "last_assessed": r.last_assessed.isoformat() if r.last_assessed else None,
        }
        if c.server_id != r.server_id:
            row["canonical_server_id"] = c.server_id
        if c.server_id in hidden and tier is None:
            row["tier_withheld"] = True
        out.append(row)
    return out


# ---------------------------------------------------------------------------
# FU-1902 / r10-45: per-saved-perspective stale-while-revalidate aggregate cache.
#
# query_perspective_servers runs count(*) + the page query + a ~13-statement
# facet fan-out. Measured read-only on the Fly PG (2026-12-18, EXPLAIN ANALYZE):
# for the 5 curated saved perspectives the fan-out costs 5-31s (3 of 5 exceed the
# 12s cumulative RequestDeadline -> the /perspectives HTTP 503), while count(*)
# is <=1.2s and the page query <=0.2s. `total` and `facet_counts` are
# PAGE-INVARIANT -- they depend only on the perspective's facet_filters and the
# serving model_version -- so ONE advisory-lock-elected background worker
# computes them deadline-free for every saved perspective and persists them via
# SharedSnapshot/freshness_stats (the FU-667 pattern). The request then reads the
# warm blob O(1) and runs ONLY the cheap page query live.
#
# STRICTLY NON-REGRESSIVE: on a cold or missing snapshot the endpoint falls back
# to the full live query_perspective_servers path -- byte-for-byte today's
# behaviour, including a 503 for an oversized view until the first sweep warms.
# Ad-hoc filter sets are NOT cached (unbounded key space) and keep the live path.
# The cached counts can lag the serving model by at most one refresh cadence
# after a (rare, gated) model deploy; the page ROWS are always live and current.


def _compute_perspective_aggregates(db: Session) -> dict:
    """SharedSnapshot compute: {perspective_id: {total, facet_counts, mv}} for
    every SAVED perspective with a non-empty filter set, computed deadline-free.
    One perspective failing (e.g. a transient timeout) is skipped, never fatal,
    so a single bad row can't blank the whole blob -- a skipped id simply falls
    back to the live path. An empty DB yields an empty map, never a fabricated
    count (Control-a: degenerate input -> no cached entry, not a false zero)."""
    from perspective_model import list_perspectives
    mv = latest_global_model_version(db)
    bounds = _trust_bounds(db)
    out: Dict[str, dict] = {}
    for p in list_perspectives(db):
        filters = p.facet_filters or {}
        if not filters:
            continue  # empty = the global universe, already served from cached_facets
        try:
            preds = compile_filters(filters, mv, trust_bounds=bounds)
            count_q = select(func.count()).select_from(McpServerRegistry)
            if preds:
                count_q = count_q.where(and_(*preds))
            total = int(db.execute(count_q).scalar_one())
            facet_counts = conditional_facet_counts(db, filters, mv, bounds)
            out[p.id] = {"total": total, "facet_counts": facet_counts, "mv": mv}
        except Exception:  # noqa: BLE001 -- skip one perspective, never poison the blob
            try:
                db.rollback()
            except Exception:
                pass
            continue
    return {"perspectives": out, "mv": mv}


_PERSPECTIVE_AGG = SharedSnapshot(
    "perspective_aggregates", _compute_perspective_aggregates, SessionLocal,
    advisory_lock_key=667004, ttl_seconds=SNAPSHOT_TTL_SECONDS,
    refresh_interval_seconds=SNAPSHOT_REFRESH_SECONDS)


def _page_rows(db: Session, filters: dict, page: int, page_size: int) -> List[dict]:
    """The cheap, page-VARIANT half of query_perspective_servers: compile the
    filters and fetch ONE page (ORDER BY server_id LIMIT/OFFSET), serialised
    identically to the full path. Bounded by a RequestDeadline so a page that
    ever runs long is still a fast honest 503, not a worker-pinning hang."""
    deadline = RequestDeadline()
    try:
        deadline.arm(db)
        mv = latest_global_model_version(db)
        bounds = _trust_bounds(db)
        preds = compile_filters(filters, mv, trust_bounds=bounds)
        deadline.arm(db)
        q = select(McpServerRegistry)
        if preds:
            q = q.where(and_(*preds))
        q = (q.order_by(McpServerRegistry.server_id)
             .limit(page_size).offset(max(0, (page - 1) * page_size)))
        page_rows = list(db.execute(q).scalars())
        deadline.arm(db)
        servers = _serialize_rows(db, page_rows)
    except OperationalError as e:
        if is_statement_timeout(e):
            raise HTTPException(
                status_code=503,
                detail=("this perspective is too large to serve right now -- the query "
                        "exceeded the read budget; retry shortly or narrow the filters"),
            ) from e
        raise
    return servers


@router.get("/perspectives/adhoc/servers")
def adhoc_servers(filters: str = Query("{}", description="facet_filters JSON"),
                  page: int = Query(1, ge=1, le=max_page(MAX_PAGE_SIZE)),
                  page_size: int = Query(25, ge=1, le=MAX_PAGE_SIZE),
                  db: Session = Depends(get_session),
                  principal: Principal = Depends(get_principal)) -> dict:
    """Ad-hoc exploration for ANY authenticated user: same compile path as a
    saved perspective, but the filters come from the request (validated
    against the live enums). An empty filter set is now a legal, cheap
    "browse everything" page (treewalk finding 2026-07-03)."""
    try:
        f = json.loads(filters)
    except Exception:
        raise HTTPException(status_code=400, detail="filters must be valid JSON")
    if f:
        ok, why = validate_facet_filters(f, cached_facets(db))
        if not ok:
            raise HTTPException(status_code=400, detail=why)
    servers, total, facet_counts = query_perspective_servers(
        db, f, page=page, page_size=page_size)
    return {"filters": f, "servers": servers, "total": total, "page": page,
            "page_size": page_size, "facet_counts": facet_counts}


@router.get("/perspectives/{perspective_id}/servers")
def perspective_servers(perspective_id: str,
                        page: int = Query(1, ge=1, le=max_page(MAX_PAGE_SIZE)),
                        page_size: int = Query(25, ge=1, le=MAX_PAGE_SIZE),
                        db: Session = Depends(get_session),
                        principal: Principal = Depends(get_principal)) -> dict:
    p = get_perspective(db, perspective_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Perspective not found")
    filters = p.facet_filters or {}
    meta = {"id": p.id, "name": p.name, "facet_filters": p.facet_filters}
    # SWR fast path: a warm per-perspective aggregate lets us skip the heavy
    # count(*) + facet fan-out and serve only the cheap page query. A cold or
    # missing snapshot (peek -> None) falls through to the full live path below,
    # so the endpoint is never worse than it is today.
    if filters:
        snap = _PERSPECTIVE_AGG.peek(db)
        cached = (snap or {}).get("perspectives", {}).get(perspective_id)
        if cached is not None:
            servers = _page_rows(db, filters, page, page_size)
            return {"perspective": meta, "servers": servers,
                    "total": cached["total"], "page": page,
                    "page_size": page_size, "facet_counts": cached["facet_counts"]}
    servers, total, facet_counts = query_perspective_servers(
        db, filters, page=page, page_size=page_size)
    return {"perspective": meta, "servers": servers, "total": total,
            "page": page, "page_size": page_size, "facet_counts": facet_counts}


if __name__ == "__main__":
    import os
    os.environ["ZO_VULN_ENABLED"] = "1"   # FU-005: vuln facet ON for the self-test
    os.environ.setdefault("DATABASE_URL", "sqlite://")
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db import Base
    from app.models import McpLlmAxisScore as A, McpServerRegistry as R
    from app.models import VulnAdvisory
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    s.add_all([
        R(server_id="s1", name="weak-github", risk_tier="HIGH", verdict="HIGH",
          registry_source="github", trust_score=10.0),
        R(server_id="s2", name="strong-npm", risk_tier="LOW", verdict="LOW",
          registry_source="npm", trust_score=90.0),
        A(id=1, server_id="s1", axis_name="auth_strength", label="WEAK", model_version="v3"),
        A(id=2, server_id="s2", axis_name="auth_strength", label="STRONG", model_version="v3"),
        # FU-005: s1 carries one exact vuln_link; s2 stays clean.
        VulnAdvisory(id="GHSA-fu5", feed="ghsa", severity="HIGH", summary="rce",
                     source_url="https://github.com/advisories/GHSA-fu5",
                     aliases=["CVE-2026-0005"]),
        VulnLink(advisory_id="GHSA-fu5", server_id="s1", match_basis="repo_exact",
                 match_value="repo:github.com/o/r", match_confidence=1.0),
    ])
    s.commit()
    # r11-315: no listing here is in the hidden payments pool (this self-test's DB is not
    # app.db's), so the off-request read is pinned to the empty set, deterministically.
    _HIDDEN_POOL_IDS.get = lambda: frozenset()

    # compile: both predicate classes present, values bound (no interpolation)
    preds = compile_filters({"risk_tier": ["HIGH"], "axis:auth_strength": ["WEAK"]}, "v3")
    assert len(preds) == 3   # 2 facets + the r11-245 not-alias predicate
    _HIDDEN_POOL_IDS.get = lambda: frozenset({"s9"})
    assert len(compile_filters({"risk_tier": ["HIGH"]}, "v3")) == 3        # + hidden pool
    assert len(compile_filters({"registry_source": ["npm"]}, "v3")) == 2   # not a label view
    _HIDDEN_POOL_IDS.get = lambda: frozenset()
    compiled = str(select(McpServerRegistry).where(and_(*preds)))
    assert "IN (" in compiled and "EXISTS" in compiled.upper()
    assert "WEAK" not in compiled and "HIGH" not in compiled, \
        "values must be bound parameters, never inlined"

    servers, total, fc = query_perspective_servers(
        s, {"risk_tier": ["HIGH"], "axis:auth_strength": ["WEAK"]})
    assert total == 1 and servers[0]["server_id"] == "s1"
    assert fc["registry_source"] == [{"value": "github", "count": 1}]

    # v1.2: exclude-own-group semantics -- filtering a group must NOT zero out
    # its sibling options (OR-within-group stays clickable).
    _, total_g, fc_g = query_perspective_servers(s, {"registry_source": ["github"]})
    assert total_g == 1
    assert {d["value"]: d["count"] for d in fc_g["registry_source"]} == \
        {"github": 1, "npm": 1}, fc_g["registry_source"]
    # ...while OTHER groups are counted against the selection:
    assert {d["value"]: d["count"] for d in fc_g["risk_tier"]} == {"HIGH": 1}

    # v1.2: axis facet counts are conditional too (v1.1 shipped global only).
    _, _, fc_h = query_perspective_servers(s, {"risk_tier": ["HIGH"]})
    assert {d["value"]: d["count"] for d in fc_h["axis:auth_strength"]} == \
        {"WEAK": 1}, fc_h.get("axis:auth_strength")

    # v1.2: SQL pagination is deterministic (ORDER BY server_id).
    p1, tot, _ = query_perspective_servers(s, {}, page=1, page_size=1)
    p2, _, _ = query_perspective_servers(s, {}, page=2, page_size=1)
    assert tot == 2 and p1[0]["server_id"] == "s1" and p2[0]["server_id"] == "s2"

    # v1.2: empty filter set serves the cached global universe (same shape).
    _, _, fc_all = query_perspective_servers(s, {})
    assert "trust_band" in fc_all and "axis:auth_strength" in fc_all

    # v1.2: trust_band filtering happens in SQL and matches the band math.
    hi_only, hi_total, _ = query_perspective_servers(s, {"trust_band": ["75-100%"]})
    assert hi_total == 1 and hi_only[0]["server_id"] == "s2", (hi_total, hi_only)

    # v1.2: membership helper -- tuple path, no ORM, same filter semantics.
    m = query_membership(s, {"risk_tier": ["HIGH"]})
    assert m == {"s1": "HIGH"}, m

    # FU-005: has_known_cve compiles into the SQL path (vuln_link membership,
    # values bound) instead of being silently dropped.
    cve_preds = compile_filters({"has_known_cve": ["true"]}, "v3")
    assert len(cve_preds) == 2   # cve + the r11-245 not-alias predicate
    cve_sql = str(select(McpServerRegistry).where(and_(*cve_preds)))
    assert "EXISTS" in cve_sql.upper() and "vuln_links" in cve_sql
    hit, cve_total, cve_fc = query_perspective_servers(s, {"has_known_cve": ["true"]})
    assert cve_total == 1 and hit[0]["server_id"] == "s1", (cve_total, hit)
    clean, clean_total, _ = query_perspective_servers(s, {"has_known_cve": ["false"]})
    assert clean_total == 1 and clean[0]["server_id"] == "s2", (clean_total, clean)
    # exclude-own-group: both options stay clickable; other groups are
    # counted against the CVE selection.
    assert {d["value"]: d["count"] for d in cve_fc["has_known_cve"]} == \
        {"true": 1, "false": 1}, cve_fc.get("has_known_cve")
    assert {d["value"]: d["count"] for d in cve_fc["registry_source"]} == \
        {"github": 1}, cve_fc["registry_source"]
    # OR-within-group with both values = the whole universe.
    _, both_total, _ = query_perspective_servers(
        s, {"has_known_cve": ["true", "false"]})
    assert both_total == 2, both_total
    # membership helper sees the same predicate (trust-diff path).
    assert query_membership(s, {"has_known_cve": ["true"]}) == {"s1": "HIGH"}
    # kill-switch off => the key compiles to NOTHING and counts show no trace.
    os.environ["ZO_VULN_ENABLED"] = "0"
    # (r11-245: a filtered view still lists servers, so only the not-alias predicate remains)
    assert all("vuln_links" not in str(p)
               for p in compile_filters({"has_known_cve": ["true"]}, "v3"))
    _, off_total, off_fc = query_perspective_servers(s, {"has_known_cve": ["true"]})
    assert off_total == 2 and "has_known_cve" not in off_fc, (off_total, sorted(off_fc))
    os.environ["ZO_VULN_ENABLED"] = "1"

    # FU-1665: the fan-out is armed PER STATEMENT, not once for the whole request.
    # BEFORE (origin/main): one arm_statement_timeout(db) bounds each statement to
    # 8s but their SUM is unbounded -> ~16 statements at 1-2s each sum past the
    # 15s client abort with no 503. AFTER: a RequestDeadline re-arms before every
    # statement so the cumulative wall-time is bounded. Prove it with a spy
    # deadline that counts arm() calls (arm is a no-op on sqlite, so this is a
    # wiring/behaviour measurement, not a timing one -- the behaviour is what the
    # fix changes). A non-empty filter fans out to:
    #   len(REGISTRY_FACETS) + trust_band(1) + has_known_cve(2) + len(AXES)
    # facet statements, EACH preceded by an arm.
    class _SpyDeadline(RequestDeadline):
        def __init__(self, **kw):
            super().__init__(**kw)
            self.arms = 0

        def arm(self, db):
            self.arms += 1
            super().arm(db)

    spy = _SpyDeadline()
    _facets = conditional_facet_counts(
        s, {"risk_tier": ["HIGH"]}, "v3", _trust_bounds(s), deadline=spy)
    # FU-1722: with NO axis facet selected, the 7 per-axis EXISTS GROUP-BYs merge
    # into ONE `GROUP BY axis_name, label` statement, so the axis fan-out costs 1
    # arm, not len(AXES). Still armed per-statement (the FU-1665 property holds),
    # just fewer statements -- which is the fix for the read-budget 503.
    expected_fanout = len(REGISTRY_FACETS) + 1 + 2 + 1  # vuln on, hi>lo, mv set, axes merged
    assert spy.arms == expected_fanout, (spy.arms, expected_fanout)
    assert spy.arms > 1, "the whole fan-out must be armed per-statement, not once"
    # The fan-out counts are identical with (spy) and without (pre-FU-1665 call
    # shape, deadline=None) the deadline -- the guard bounds time, never a count.
    _plain = conditional_facet_counts(s, {"risk_tier": ["HIGH"]}, "v3", _trust_bounds(s))
    assert _facets == _plain, "arming must not alter any facet count"
    # FU-1722: when an axis facet IS selected, exclude-own-group differs per axis,
    # so the merge is unsound and we keep the per-axis loop -- len(AXES) arms.
    spy_ax = _SpyDeadline()
    conditional_facet_counts(s, {"axis:auth_strength": ["WEAK"]}, "v3",
                             _trust_bounds(s), deadline=spy_ax)
    assert spy_ax.arms == len(REGISTRY_FACETS) + 1 + 2 + len(AXES), spy_ax.arms

    # ------------------------------------------------------------------ FU-1722
    # Two-pole result-identity for the axis-fan-out merge, on a FRESH engine with
    # heterogeneous rows whose labels OVERLAP ACROSS AXES (real axis scores share
    # a label vocabulary -- CRITICAL/HIGH appear in many axes). The ORACLE is the
    # byte-faithful per-axis loop this change replaces; the merged path must equal
    # it exactly (as {value: count} per axis). Cross-axis label overlap is what
    # gives the check teeth: a merge that groups by label WITHOUT partitioning by
    # axis_name conflates CRITICAL-in-overall_risk with CRITICAL-in-auth_strength,
    # so the oracle must disagree (verified live: that mutation fails this block).
    def _oracle_per_axis(db, filters, mv, bounds):
        out = {}
        for axis in AXES:
            gkey = f"axis:{axis}"
            preds = compile_filters(filters, mv, exclude=gkey, trust_bounds=bounds,
                                    label_count=True)
            member = select(R.server_id).where(R.server_id == A.server_id)
            if preds:
                member = member.where(and_(*preds))
            q = (select(A.label, func.count(func.distinct(A.server_id)))
                 .where(A.model_version == mv, A.axis_name == axis,
                        A.label.is_not(None), exists(member))
                 .group_by(A.label))
            out[gkey] = {str(v): int(c) for v, c in db.execute(q)}
        return out

    def _as_maps(fc):
        return {k: {d["value"]: d["count"] for d in v}
                for k, v in fc.items() if k.startswith("axis:")}

    eng2 = create_engine("sqlite://")
    Base.metadata.create_all(eng2)
    s2 = sessionmaker(bind=eng2)()
    # 3 servers, 3 axes. Label CRITICAL appears in BOTH overall_risk and
    # auth_strength; HIGH appears in BOTH overall_risk and network_egress. Plus a
    # NULL-label row (excluded) and a non-latest model_version row (excluded).
    s2.add_all([
        R(server_id="a", name="srv-a", risk_tier="CRITICAL", verdict="CRITICAL",
          registry_source="github", trust_score=20.0),
        R(server_id="b", name="srv-b", risk_tier="CRITICAL", verdict="CRITICAL",
          registry_source="npm", trust_score=40.0),
        R(server_id="c", name="srv-c", risk_tier="HIGH", verdict="HIGH",
          registry_source="github", trust_score=60.0),
        A(id=10, server_id="a", axis_name="overall_risk", label="CRITICAL", model_version="v9"),
        A(id=11, server_id="b", axis_name="overall_risk", label="CRITICAL", model_version="v9"),
        A(id=12, server_id="c", axis_name="overall_risk", label="HIGH", model_version="v9"),
        A(id=13, server_id="a", axis_name="auth_strength", label="CRITICAL", model_version="v9"),
        A(id=14, server_id="b", axis_name="auth_strength", label="WEAK", model_version="v9"),
        A(id=15, server_id="c", axis_name="auth_strength", label=None, model_version="v9"),
        A(id=16, server_id="a", axis_name="network_egress", label="HIGH", model_version="v9"),
        A(id=17, server_id="b", axis_name="network_egress", label="NARROW", model_version="v9"),
        A(id=18, server_id="a", axis_name="overall_risk", label="LOW", model_version="v-old"),
    ])
    s2.commit()
    bounds2 = _trust_bounds(s2)

    # Pole A (GREEN): no axis facet selected -> merged path == per-axis oracle.
    # (An EMPTY filter is the cached global-universe path, not the merge, so it is
    # excluded here; the merge only runs for a non-empty, axis-free filter -- which
    # is exactly the curated-perspective case that 503s.)
    for filt in ({"risk_tier": ["CRITICAL"]}, {"registry_source": ["github"]}):
        _, _, fc = query_perspective_servers(s2, filt)
        got = _as_maps(fc)
        want = _oracle_per_axis(s2, filt, "v9", bounds2)
        assert got == want, (filt, got, want)
    # the merge counted something non-trivial with CROSS-AXIS label overlap:
    _, _, fc_crit = query_perspective_servers(s2, {"risk_tier": ["CRITICAL"]})
    crit = _as_maps(fc_crit)
    assert crit["axis:overall_risk"] == {"CRITICAL": 2}, crit["axis:overall_risk"]
    assert crit["axis:auth_strength"] == {"CRITICAL": 1, "WEAK": 1}, crit["axis:auth_strength"]
    assert crit["axis:network_egress"] == {"HIGH": 1, "NARROW": 1}, crit["axis:network_egress"]

    # Pole B (RED): a merge that forgets to partition by axis_name (groups by
    # label only) conflates the same label across axes -> the oracle must DISAGREE,
    # proving the equality check above is discriminating, not trivially satisfiable.
    def _broken_merge(db, mv, bounds):
        q = (select(A.label, func.count(func.distinct(A.server_id)))
             .where(A.model_version == mv, A.axis_name.in_(AXES),
                    A.label.is_not(None))
             .group_by(A.label))
        flat = {str(v): int(c) for v, c in db.execute(q)}
        return {f"axis:{axis}": dict(flat) for axis in AXES}
    broken = _broken_merge(s2, "v9", bounds2)
    oracle_all = _oracle_per_axis(s2, {}, "v9", bounds2)
    assert broken != oracle_all, "Pole B: a non-partitioned merge must be caught by the oracle"

    # Control: excluded rows stay excluded -- no NULL label leaks, no stale
    # model_version leaks (overall_risk LOW@v-old must be absent at v9).
    assert "LOW" not in oracle_all["axis:overall_risk"], oracle_all["axis:overall_risk"]
    assert _as_maps(query_perspective_servers(
        s2, {"risk_tier": ["CRITICAL"]})[2])["axis:overall_risk"] == {"CRITICAL": 2}

    # ---- FU-1902 / r10-45: per-perspective SWR aggregate cache ----
    # Prove the cache path serves the SAME numbers as the live path and that the
    # page split is faithful -- the cache must be a pure speed-up, never a change
    # to what /perspectives/{id}/servers returns.
    from perspective_model import create_perspective  # noqa: E402
    p_crit = create_perspective(s2, "Critical", {"risk_tier": ["CRITICAL"]}, "admin")
    p_empty = create_perspective(s2, "Everything", {}, "admin")

    live_servers, live_total, live_fc = query_perspective_servers(
        s2, {"risk_tier": ["CRITICAL"]})
    payload = _compute_perspective_aggregates(s2)
    # Pole A (GREEN): the cached aggregate equals the live aggregate, exactly.
    entry = payload["perspectives"][p_crit.id]
    assert entry["total"] == live_total, (entry["total"], live_total)
    assert entry["facet_counts"] == live_fc, "cached facet_counts must equal live"
    # the page split returns byte-identical server dicts to the full path.
    assert _page_rows(s2, {"risk_tier": ["CRITICAL"]}, 1, 25) == live_servers, \
        "page-only rows must equal the full path's servers"
    # Control-a: an EMPTY-filter perspective is the global universe -> it is NOT
    # cached per-perspective (no fabricated entry), and an empty DB yields an
    # empty map, never a false zero-count row.
    assert p_empty.id not in payload["perspectives"], "empty-filter perspective must not be cached"
    eng3 = create_engine("sqlite://")
    Base.metadata.create_all(eng3)
    s3 = sessionmaker(bind=eng3)()
    assert _compute_perspective_aggregates(s3)["perspectives"] == {}, \
        "Control-a: empty DB must cache no perspective aggregate"
    # Pole B (RED): a cache that dropped the filter (served the global universe as
    # the perspective's total) would NOT match -- prove the equality discriminates.
    global_total = int(s2.execute(select(func.count()).select_from(R)).scalar_one())
    assert global_total != live_total, \
        "Pole B: the curated total must differ from the unfiltered universe"

    print("PASS")
