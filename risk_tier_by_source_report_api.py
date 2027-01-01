"""GET /report/risk-tiers-by-source: servers per (registry source, tier).

r11-167 (2026-12-25): this report counted one row per directory LISTING. /mcp
get_assessment, /s/{id}, the sitemap and /servers/ranked-by-risk resolve a listing to
its server (app/identity.py), so a server listed by three directories was counted three
times here, once under each listing's own tier. On prod the cells summed to 690,678 for
603,040 servers: 87,638 alias listings (16,896 of glama's 48,544), most of them under a
tier their server does not serve. Each cell now subtracts its alias listings, read OFF
the request path in one (tier, source) read, so a server counts once, under the source
and tier of its canonical listing. An alias whose tier changed inside the cache ttl
(10 min) is subtracted from its old cell until the next refresh. When the alias counts are not known (IDENTITY_RESOLVE=0,
table missing, cache cold) the report fails open to per-listing, the behaviour before 0018.
"""
import logging

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session
from typing import Dict, List, Optional
from app.bg_value import BackgroundValue
from app.db import get_session
from app.models import McpServerRegistry
from app.read_surface_guard import arm_statement_timeout, timeout_as_503
from pydantic import BaseModel

log = logging.getLogger(__name__)
router = APIRouter()


def _compute_alias_matrix():
    """One (tier, source) read of the alias listings. A failed read RAISES (it does not
    return {}), so BackgroundValue keeps the last good matrix and retries after err_ttl
    instead of caching a blank for the whole ttl. A cache with no value yet still fails
    open to per-listing."""
    from sqlalchemy import text as _text
    from app.db import SessionLocal
    from app.identity import ALIAS_TIER_SOURCE_SQL, enabled
    if not enabled():
        return {}
    with SessionLocal() as db:
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            db.execute(_text("SELECT set_config('statement_timeout', '60000', true)"))
        return {(t, src): int(n) for t, src, n in db.execute(_text(ALIAS_TIER_SOURCE_SQL)).all()}


_ALIAS_MATRIX = BackgroundValue(_compute_alias_matrix, ttl=600.0, err_ttl=60.0,
                                first_wait=1.5, name="risk_tiers_by_source_alias_matrix")


def _alias_matrix() -> dict:
    """{(raw tier, raw source): alias listings}, or {} when not known yet (fail open)."""
    try:
        return _ALIAS_MATRIX.get() or {}
    except Exception:  # noqa: BLE001 -- a count is display only; never fail the report
        log.info("alias matrix unavailable; counting per listing", exc_info=True)
        return {}


# r11-309 (2026-12-27): the held-back agent-payments pool. served_tier.registry_target leaves
# a hidden pool row's registry tier UNTOUCHED (stale, pre-recalibration), and every per-server
# surface withholds it (rating_view.tier_hidden: /s/{id}, /verdict_summary, /api/verdict,
# /servers/ranked-by-risk). These two public reports still counted those rows under the stale
# tier, so a withheld label was published as a count. Hidden pool rows are now left out, the
# ranked-by-risk rule (r11-174). The pool is the EXACT served_tier.is_hidden rule, never the
# _pool_sql text superset alone: that superset ("payment", "commerce") would drop ordinary
# servers from a count. Read off the request path, like the alias matrix.
def served_versions(db, ids) -> Dict[str, Optional[str]]:
    """{server_id: the model_version its page serves} for many ids in chunked reads.

    The same pick as verdict_breakdown_api._latest_model_version (newest scored_at, NULLs last,
    then model_version descending; restricted to the serving allowlist when it is armed), batched
    so an off-request read over thousands of pool rows is a few queries, not one per row. An id
    with no (allowed) row maps to None. tests/test_risk_tier_summary_hidden_pool_two_pole.py
    pins it equal to _latest_model_version."""
    from app.models import McpLlmAxisScore
    from serving_model_allowlist import serving_model_allowlist

    allowlist = serving_model_allowlist()
    from serving_version_order import rank_of, serving_version_order
    order = serving_version_order()     # None = OFF: rank is 0 for every version, pick unchanged
    best: Dict[str, tuple] = {}
    tied: set = set()
    ids = list(ids)
    for i in range(0, len(ids), 1000):
        q = (db.query(McpLlmAxisScore.server_id, McpLlmAxisScore.model_version,
                      func.max(McpLlmAxisScore.scored_at))
             .filter(McpLlmAxisScore.server_id.in_(ids[i:i + 1000])))
        if allowlist is not None:
            q = q.filter(McpLlmAxisScore.model_version.in_(allowlist))
        for sid, mv, at in q.group_by(McpLlmAxisScore.server_id, McpLlmAxisScore.model_version):
            key = (-rank_of(mv, order), at is not None, at, mv or "")
            if sid not in best or key > best[sid][0]:
                best[sid] = (key, mv)
            if (-rank_of(mv, order), at is not None, at) == tuple(best[sid][0][:3]) and mv != best[sid][1]:
                tied.add(sid)
    out = {sid: (best[sid][1] if sid in best else None) for sid in ids}
    # Two versions at the same newest scored_at: the reference breaks the tie by model_version
    # DESC under the DATABASE collation, which Python string order need not match (red-team
    # r11-309). Ask the reference itself for those few ids.
    if tied:
        from verdict_breakdown_api import _latest_model_version
        for sid in tied:
            out[sid] = _latest_model_version(db, sid)
    return out


def hidden_pool_rows_from(db) -> list:
    """The hidden pool listings (served_tier.is_hidden, exact) on an open session, as rows of
    (server_id, name, description, url, risk_tier, registry_source, canon).

    _pool_sql narrows in SQL, served_tier.held_back confirms in Python, and a held-back row is
    released (not hidden) only when the version its page serves is hybrid (served_versions,
    the batched _latest_model_version). Only rows holding a hybrid score at all need that read."""
    import served_tier as S
    from sqlalchemy import case, text as _text
    from app.identity import not_alias_sql
    from app.models import McpLlmAxisScore
    from server_registry_search_api import _pool_sql

    canon = case((_text(not_alias_sql("mcp_server_registry.server_id")), 1), else_=0)
    rows = (db.query(McpServerRegistry.server_id, McpServerRegistry.name,
                     McpServerRegistry.description, McpServerRegistry.url,
                     McpServerRegistry.risk_tier, McpServerRegistry.registry_source,
                     canon.label("canon"))
            .filter(_pool_sql()).all())
    held = [r for r in rows if S.held_back(r.name, r.description, r.url)]
    ids = [r.server_id for r in held]
    hybrid = set()
    for i in range(0, len(ids), 1000):
        hybrid.update(sid for (sid,) in db.query(McpLlmAxisScore.server_id).filter(
            McpLlmAxisScore.server_id.in_(ids[i:i + 1000]),
            McpLlmAxisScore.model_version.in_(S.HYBRID_MODEL_VERSIONS)).distinct())
    served = served_versions(db, sorted(hybrid))
    return [r for r in held
            if S.is_hidden(r.name, r.description, r.url, served.get(r.server_id))]


def hidden_pool_matrix_from(db) -> dict:
    """{(raw tier, raw source, is_alias): hidden pool listings} on an open session."""
    from app.rating_view import record_gates
    out: Dict[tuple, int] = {}
    rows = hidden_pool_rows_from(db)
    stated = record_gates(db, [r.server_id for r in rows])
    for r in rows:
        # A public report, version floor or decided rating shows through the hold, so a listing whose
        # stored tier is the one its record states is counted like any other.
        if (stated.get(r.server_id) or {}).get("published_overall_risk") == r.risk_tier:
            continue
        k = (r.risk_tier, r.registry_source, not int(r.canon))
        out[k] = out.get(k, 0) + 1
    return out


def _compute_hidden_pool_matrix():
    """hidden_pool_matrix_from in its own session. A failed read RAISES, as the alias matrix."""
    from sqlalchemy import text as _text
    from app.db import SessionLocal
    with SessionLocal() as db:
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            db.execute(_text("SELECT set_config('statement_timeout', '60000', true)"))
        return hidden_pool_matrix_from(db)


# err_ttl 300: a failed read is a full registry text scan; retrying it every minute would keep
# one running almost continuously (red-team r11-309). The count fails open meanwhile.
_HIDDEN_POOL = BackgroundValue(_compute_hidden_pool_matrix, ttl=600.0, err_ttl=300.0,
                               first_wait=1.5, name="risk_tiers_hidden_pool_matrix")


def _hidden_pool(aliases_known: bool) -> Dict[tuple, int]:
    """{(raw tier, raw source): hidden pool listings to leave out}, {} when not known (fail open
    to the stale count, the behaviour before r11-309; a count is display only).

    When alias listings are already subtracted (aliases_known), only the pool's NON-alias rows
    are left out here, so a pool alias is never subtracted twice (the r11-215 double count).
    When they are not (identity off, cache cold), every hidden pool listing is left out."""
    try:
        m = _HIDDEN_POOL.get() or {}
    except Exception:  # noqa: BLE001
        log.info("hidden pool matrix unavailable; counting the pool as stored", exc_info=True)
        return {}
    out: Dict[tuple, int] = {}
    for (tier, src, is_alias), n in m.items():
        if is_alias and aliases_known:
            continue
        out[(tier, src)] = out.get((tier, src), 0) + int(n)
    return out

class RiskTierCounts(BaseModel):
    source: str
    tier_counts: Dict[str, int]

@router.get("/report/risk-tiers-by-source", response_model=List[RiskTierCounts])
def get_risk_tiers_by_source(db: Session = Depends(get_session)):
    arm_statement_timeout(db)
    try:
        rows = db.query(McpServerRegistry.registry_source, McpServerRegistry.risk_tier,
                        func.count()).group_by(McpServerRegistry.registry_source,
                                               McpServerRegistry.risk_tier).all()
    except Exception as exc:
        raise timeout_as_503(exc)
    aliases = _alias_matrix()
    pool = _hidden_pool(bool(aliases))
    by_source: Dict[str, Dict[str, int]] = {}
    for source, tier, count in rows:
        # A cached alias count can trail the live count by up to the cache ttl: clamp.
        n = max(0, int(count) - int(aliases.get((tier, source), 0))
                - int(pool.get((tier, source), 0)))
        if n == 0:
            continue
        tiers = by_source.setdefault(source or "unknown", {})
        key = tier or "unassessed"
        tiers[key] = tiers.get(key, 0) + n
    return [RiskTierCounts(source=s, tier_counts=t) for s, t in by_source.items()]

if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db import Base, engine
    from app.models import McpServerRegistry
    from sqlalchemy.orm import Session

    # Override the database session for testing
    test_engine = engine
    Base.metadata.create_all(test_engine)
    app.dependency_overrides[get_session] = lambda: Session(test_engine)

    # Seed test data
    with Session(test_engine) as session:
        session.add_all([
            McpServerRegistry(
                server_id="s1",
                registry_source="source1",
                risk_tier="low"
            ),
            McpServerRegistry(
                server_id="s2",
                registry_source="source1",
                risk_tier="medium"
            ),
            McpServerRegistry(
                server_id="s3",
                registry_source="source1",
                risk_tier="high"
            ),
            McpServerRegistry(
                server_id="s4",
                registry_source="source2",
                risk_tier="low"
            ),
            McpServerRegistry(
                server_id="s5",
                registry_source="source2",
                risk_tier="low"
            ),
            McpServerRegistry(
                server_id="s6",
                registry_source="source2",
                risk_tier="medium"
            ),
        ])
        session.commit()

    # Test the endpoint
    client = TestClient(app)
    response = client.get("/report/risk-tiers-by-source")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2

    source1 = next(item for item in data if item["source"] == "source1")
    assert source1["tier_counts"] == {"low": 1, "medium": 1, "high": 1}

    source2 = next(item for item in data if item["source"] == "source2")
    assert source2["tier_counts"] == {"low": 2, "medium": 1}

    print("PASS")