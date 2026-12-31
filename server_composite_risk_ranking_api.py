"""GET /servers/ranked-by-risk -- registry servers, most severe tier first (r11-174).

GR-29 (2026-11-27): rewritten DB-direct. The previous version, for every row, POSTed
an f-string SQL (server id formatted into the text) to the factory write_service on
127.0.0.1:8772 -- a bus that is not in the Fly image -- and read `server.id`, a
column McpServerRegistry does not have. On Fly the route could only answer 500.
`verdict` was briefly the registry's raw verdict column; that column is ~99% the
legacy string 'unknown' and is not served publicly (tests/test_public_verdict_column_leak.py).
The `verdict` KEY is kept for consumers and populated from risk_tier, the same as
server_scorecard_api.py and verdict_axis_detail_api.py.
"""
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from app.bg_value import BackgroundValue
from app.paging import MAX_OFFSET
from pydantic import BaseModel
from sqlalchemy import asc, case, func, or_, text
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

log = logging.getLogger(__name__)
router = APIRouter()


# r11-165 (2026-12-25): this list served one row per directory LISTING. /mcp
# get_assessment, /s/{id} and the sitemap all resolve a listing to its server
# (app/identity.py), so the same server was CRITICAL here and MEDIUM there: on prod
# 87,638 alias listings were ranked under their own per-listing tier, 9,600 of them
# a tier their canonical server does not serve, and `total` counted listings
# (690,678) not servers (603,040). Rows now exclude alias listings with the
# sitemap's predicate (one hash anti-join, about +0.14 s measured on prod). `total`
# subtracts alias counts taken OFF the request path, never an anti-join count per
# request (v177). Both fail open to per-listing, the behaviour before 0018.
def _compute_alias_tier_counts():
    from sqlalchemy import text as _text
    from app.db import SessionLocal
    from app.identity import alias_tier_counts
    with SessionLocal() as db:
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            db.execute(_text("SELECT set_config('statement_timeout', '60000', true)"))
        return alias_tier_counts(db)


_ALIAS_COUNTS = BackgroundValue(_compute_alias_tier_counts, ttl=600.0, err_ttl=60.0,
                                first_wait=1.5, name="ranked_by_risk_alias_counts")


_ORDINARY_CAP = 30000  # one bind per id; Postgres refuses more than 65,535 in a statement


def _outside_pool():
    """SQL test for "this row is not in the held-back pool" (served_tier.held_back).

    _pool_sql is a text superset ("payment", "commerce", "ap2" anywhere), so on its own it
    also left out ordinary servers such as an e-commerce catalog. The off-request pool read
    checks each superset match with held_back() and names the ordinary ones; they stay in.
    A listing not checked yet (cold process, new row) is left out until the next read, so a
    pool row is never ranked by its stored tier. The id list is only probed for superset
    matches: on a 692k-row Postgres copy (3,460 ordinary ids) the tier-filtered list took
    2.4 s before and after, the first unfiltered page 0.8 -> 0.9 s."""
    from server_registry_search_api import _pool_sql
    try:
        ordinary = (_POOL_COUNTS.get() or {}).get("ordinary") or ()
    except Exception:  # noqa: BLE001 -- unknown: the superset alone
        ordinary = ()
    if len(ordinary) > _ORDINARY_CAP:
        log.warning("ranked-by-risk: %d ordinary matches > cap %d", len(ordinary), _ORDINARY_CAP)
        ordinary = ()
    if not ordinary:
        return ~_pool_sql()
    return or_(~_pool_sql(), McpServerRegistry.server_id.in_(ordinary))


def _page_without_pool(session, base, order, limit, offset, n):
    """One page of `base` in `order`, agent-payments pool rows left out (r11-174).

    Rows are ranked by tier, and a pool row's stored tier is stale and hidden, so a pool
    row's RANK would give that tier away; the unfiltered list now leaves the pool out, as
    the tier-filtered list (r11-170) and the sitemap already do. The pool test (_outside_pool,
    a text match) costs ~3 s over all 692k rows on prod, so it runs only on a sorted
    PREFIX: the first m rows in `order`, m a little past offset+limit, widened x4 until the
    page is full or the prefix holds every row (n). Pool rows are ~1.4% of rows, so one
    pass almost always fills the page. The outer query re-applies `order`, and the prefix is
    a prefix of the same total order, so the page equals `base - pool` paged exactly."""
    from sqlalchemy import select
    if offset >= n:  # no row can be there; never pay the full pool scan for an empty page
        return []
    outside = _outside_pool()
    need = offset + limit
    m = need + max(need // 4, 200)
    while True:
        prefix = (base.with_entities(McpServerRegistry.server_id)
                      .order_by(*order).limit(m).subquery())
        rows = (session.query(McpServerRegistry)
                .filter(McpServerRegistry.server_id.in_(select(prefix.c.server_id)), outside)
                .order_by(*order).limit(limit).offset(offset).all())
        if len(rows) >= limit or m >= n:
            return rows
        m *= 4


def _compute_pool_counts() -> dict:
    """Held-back pool rows by identity class, in ONE off-request read (one ~3 s pool scan).

    {"canonical": canonical pool rows, "alias_by_tier": {raw registry tier: pool ALIAS rows},
    "ordinary": ids whose text matches _pool_sql but that held_back() says are not in the pool}.
    Counts and ids come from one read, so the rows left out and `total` agree.
    r11-215 (2026-12-26): the tier-filtered list excludes the pool in SQL, so its alias
    listings are already out of `listings`; _alias_count(tier) counts ALL alias listings of
    the tier, pool ones included, so without the pool-alias term they were subtracted twice
    (prod: CRITICAL total 20,149 for 20,267 served rows, 118 = pool CRITICAL aliases)."""
    from sqlalchemy import text as _text
    from app.db import SessionLocal
    with SessionLocal() as db:
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            db.execute(_text("SELECT set_config('statement_timeout', '60000', true)"))
        return pool_counts_from(db)


def pool_counts_from(db) -> dict:
    """The _compute_pool_counts read on an open session (tests run it on their own DB)."""
    from sqlalchemy import text as _text
    from app.identity import not_alias_sql
    from served_tier import held_back
    from server_registry_search_api import _pool_sql
    canon = case((_text(not_alias_sql("mcp_server_registry.server_id")), 1), else_=0)
    out = {"canonical": 0, "alias_by_tier": {}, "ordinary": []}
    for sid, name, description, url, tier, is_canon in (
            db.query(McpServerRegistry.server_id, McpServerRegistry.name, McpServerRegistry.description,
                     McpServerRegistry.url, McpServerRegistry.risk_tier, canon.label("canon"))
            .filter(_pool_sql())):
        if not held_back(name, description, url):
            out["ordinary"].append(sid)
        elif int(is_canon):
            out["canonical"] += 1
        else:
            out["alias_by_tier"][tier] = out["alias_by_tier"].get(tier, 0) + 1
    out["ordinary"].sort()
    return out


_POOL_COUNTS = BackgroundValue(_compute_pool_counts, ttl=600.0, err_ttl=60.0,
                               first_wait=1.5, name="ranked_by_risk_pool_count")


def _pool_count() -> int:
    """Canonical pool rows left out of the unfiltered list, or 0 when not known yet (fail open:
    `total` is display only, the same rule as _alias_count)."""
    try:
        return int((_POOL_COUNTS.get() or {}).get("canonical", 0))
    except Exception:  # noqa: BLE001
        return 0


def _pool_alias_count(risk_tier: str) -> int:
    """Pool ALIAS listings of `risk_tier` (already excluded in SQL from the filtered list, but
    counted by _alias_count), or 0 when not known yet (fail open, the pre-r11-215 total)."""
    try:
        return int(((_POOL_COUNTS.get() or {}).get("alias_by_tier") or {}).get(risk_tier, 0))
    except Exception:  # noqa: BLE001
        return 0


def _alias_count(risk_tier: Optional[str]) -> int:
    """Alias listings inside the filtered set, or 0 when not known yet (fail open)."""
    try:
        counts = _ALIAS_COUNTS.get() or {}
    except Exception:  # noqa: BLE001 -- a count is display only; never fail the list
        return 0
    if risk_tier:
        return int(counts.get(risk_tier, 0))
    return int(sum(counts.values()))


class ServerRiskRanking(BaseModel):
    server_id: str
    name: Optional[str] = None
    url: Optional[str] = None
    trust_score: Optional[float] = None
    risk_tier: Optional[str] = None
    last_scanned: Optional[str] = None
    verdict: Optional[str] = None
    # True when the public page hides this server's tier (held-back agent-payments pool,
    # not hybrid-released): risk_tier and verdict are then null, never the stored tier.
    tier_withheld: bool = False


class RiskRankingResponse(BaseModel):
    servers: List[ServerRiskRanking]
    total: int


@router.get("/servers/ranked-by-risk", response_model=RiskRankingResponse)
def get_servers_ranked_by_risk(
    limit: int = Query(10, ge=1, le=100),
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    risk_tier: Optional[str] = None,
    session: Session = Depends(get_session),
):
    query = session.query(McpServerRegistry)
    if risk_tier:
        # r11-170: the agent-payments pool is excluded from a tier-filtered list IN SQL,
        # before count/LIMIT/OFFSET. Its stored tier is stale (see _shown_pool_tiers), so a
        # pool row must never be selected by it: dropped after the LIMIT, the hole it left
        # (an empty offset with total > offset) said "a hidden server is stored CRITICAL
        # here" (red-team r11-170). Released pool rows are left out too (sitemap precedent):
        # the list is incomplete for them, never wrong. Text match, +0.5-0.9 s on prod.
        query = query.filter(McpServerRegistry.risk_tier == risk_tier, _outside_pool())
    listings = query.count()
    # r11-174 (2026-12-25): rank by TIER SEVERITY first. The list used to rank by
    # trust_score alone, a legacy column that says nothing about risk: on prod 607,526 of
    # 692,446 rows are NULL, 80,539 of the rest are 0.0, values run 0..89, and CRITICAL
    # rows average 5.0 where unassessed rows average 48.9. With server_id as the next key
    # (#18848) the top 100 was 52 MEDIUM / 38 HIGH / 7 CRITICAL / 3 LOW, and 18,005 of the
    # 23,031 CRITICAL rows (NULL trust) ranked below every row with a trust value.
    # trust_score (NULL last, portably: Postgres NULLS LAST is not SQLite syntax) still
    # orders rows inside a tier. server_id (the PK) is the final key: offset paging needs a
    # TOTAL order (r11-147: a ?limit=10 walk of the top 100 returned 27 duplicates).
    tier = func.upper(McpServerRegistry.risk_tier)
    severity = case(
        (tier == "CRITICAL", 0),
        (tier == "HIGH", 1),
        (tier == "MEDIUM", 2),
        (tier == "LOW", 3),
        else_=4,  # unassessed, NULL or any other label: last, never ranked as risky
    )
    order = (severity, McpServerRegistry.trust_score.is_(None), asc(McpServerRegistry.trust_score),
             McpServerRegistry.server_id)

    def page(base):
        if risk_tier:  # the pool is already out of `base`, in SQL
            return base.order_by(*order).limit(limit).offset(offset).all()
        return _page_without_pool(session, base, order, limit, offset, listings)

    from app.identity import not_alias_sql
    try:
        with session.begin_nested():
            servers = page(query.filter(text(not_alias_sql("mcp_server_registry.server_id"))))
        if risk_tier:  # pool rows (aliases too) are out of `listings`: subtract non-pool aliases only
            # clamped: an unknown alias count (0, fail open) never ADDS the pool term back
            total = max(0, listings - max(0, _alias_count(risk_tier) - _pool_alias_count(risk_tier)))
        else:
            total = max(0, listings - _alias_count(None) - _pool_count())
    except Exception as e:  # noqa: BLE001 -- identity overlay unreadable: per-listing list, never none
        if getattr(getattr(e, "orig", None), "sqlstate", None) == "57014":
            raise  # timed out: the unfiltered scan is as heavy, so do not run it twice (sitemap precedent)
        log.warning("ranked-by-risk identity filter failed open", exc_info=True)
        servers = page(query)
        total = listings  # rows and total fail open together
    shown = _shown_pool_tiers(session, servers)
    rows = []
    for s in servers:
        tier = shown[s.server_id] if s.server_id in shown else s.risk_tier
        rows.append({
            "server_id": s.server_id,
            "name": s.name,
            "url": s.url,
            "trust_score": s.trust_score,
            "risk_tier": tier,
            "last_scanned": s.last_scanned.isoformat() if s.last_scanned else None,
            "verdict": tier,
            "tier_withheld": s.server_id in shown and tier is None,
        })
    return {"servers": rows, "total": total}


def _shown_pool_tiers(session, servers) -> dict:
    """{server_id: tier its public page shows (None = hidden)} for the held-back pool rows.

    r11-170 (2026-12-25): served_tier.registry_target leaves mcp_server_registry.risk_tier
    UNTOUCHED for the agent-payments pool, so the column holds a stale pre-recalibration
    tier for 1,230 scored servers (540 HIGH/CRITICAL). /s/{id}, /mcp, /servers/search and
    /verdict_summary hide it; this list served it raw (prod: 324d4b6d... ranked CRITICAL).
    Same rule as /servers/search (allowlist-aware release, published tier when released).
    Rows are canonical here (alias listings excluded), so no identity lookup is needed.
    Residual (documented, as on /servers/search): on the fail-open branch (server_identity
    unreadable) alias listings come back and are matched by their OWN text only.
    A failed release lookup fails CLOSED: every pool row on the page is withheld."""
    from served_tier import held_back
    pool = [s for s in servers if held_back(s.name, s.description, s.url)]
    if not pool:
        return {}
    try:
        from server_registry_search_api import _payments_pool_tiers
        with session.begin_nested():
            return _payments_pool_tiers(session, pool)
    except Exception:  # noqa: BLE001 -- never fall back to the stored tier
        log.warning("ranked-by-risk pool tier lookup failed closed", exc_info=True)
        return dict.fromkeys(s.server_id for s in pool)


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    s = TS()
    s.add_all([
        McpServerRegistry(server_id="a", name="A", url="https://a", trust_score=0.8, risk_tier="LOW",
                          verdict="TRUSTED_RESEARCH", last_scanned=datetime(2023, 1, 1, tzinfo=timezone.utc)),
        McpServerRegistry(server_id="b", name="B", url="https://b", trust_score=0.3, risk_tier="HIGH",
                          verdict="CAUTION_LIMITED"),
        McpServerRegistry(server_id="c", name="C", url="https://c", trust_score=None, risk_tier="HIGH"),
    ])
    s.commit(); s.close()

    def _override():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app = FastAPI(); app.include_router(router)
    app.dependency_overrides[get_session] = _override
    c = TestClient(app)
    r = c.get("/servers/ranked-by-risk")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["total"] == 3 and [x["server_id"] for x in j["servers"]] == ["b", "c", "a"], j  # r11-174: HIGH before LOW
    assert j["servers"][0]["verdict"] == "HIGH", "verdict is derived from risk_tier"
    assert "CAUTION_LIMITED" not in r.text and "TRUSTED_RESEARCH" not in r.text, "raw verdict column leaked"
    r = c.get("/servers/ranked-by-risk?risk_tier=HIGH")
    assert r.json()["total"] == 2
    print("PASS")
