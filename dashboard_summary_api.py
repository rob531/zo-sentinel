"""dashboard_summary_api.py -- GET /api/dashboard/summary (REAL implementation).

Replaces the hollow factory artifact (imported nonexistent app.database /
app.services -- it could never mount, which is why the SPA dashboard sat on
'// loading dashboard...' forever in prod; found in the 2026-07-02 treewalk).
Serves the shape app/static/app.html consumes:
  {scored, unassessed, registry_total, risk_distribution:{TIER:count}, by_source:[{source,count}]}
Published (post-trust-override) tiers straight from mcp_server_registry --
excludes 'unassessed' rows from `scored` and `risk_distribution`, and filters
internal pipeline/canary sources out of public `by_source`.
"""
from __future__ import annotations

from typing import Dict, List

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry
from clerk_m2m_auth import Principal, get_principal

router = APIRouter(prefix="/api", tags=["dashboard"])

_CACHE: dict = {"at": 0.0, "data": None}
CACHE_TTL_SECS = 120
_INTERNAL_SOURCES = ("candidate_promoter", "gate_canary", "test")


def compute_summary(db: Session) -> Dict:
    """Per-server counts: per-listing counts minus alias listings (0018). The alias
    side reads server_identity's alias rows and probes the registry by primary key;
    it is empty (so counts are per listing) if identity is off or unreadable."""
    from app.identity import alias_source_counts, alias_tier_counts
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        from sqlalchemy import text
        db.execute(text("SELECT set_config('statement_timeout', '60000', true)"))
    alias_by_tier = alias_tier_counts(db)
    listings_total = db.execute(
        select(func.count()).select_from(McpServerRegistry)).scalar() or 0
    dist_rows = db.execute(
        select(McpServerRegistry.risk_tier, func.count())
        .where(
            McpServerRegistry.risk_tier.is_not(None),
            func.lower(McpServerRegistry.risk_tier) != "unassessed",
        )
        .group_by(McpServerRegistry.risk_tier)).all()
    risk_distribution: Dict[str, int] = {}
    for t, c in dist_rows:
        if t:
            k = str(t).upper()
            risk_distribution[k] = risk_distribution.get(k, 0) + int(c) - alias_by_tier.get(t, 0)
    risk_distribution = {k: v for k, v in risk_distribution.items() if v > 0}
    scored = sum(risk_distribution.values())
    registry_total = max(0, int(listings_total) - sum(alias_by_tier.values()))
    src_rows = db.execute(
        select(McpServerRegistry.registry_source, func.count())
        .where(
            McpServerRegistry.registry_source.is_not(None),
            ~func.lower(McpServerRegistry.registry_source).in_(_INTERNAL_SOURCES),
        )
        .group_by(McpServerRegistry.registry_source)).all()
    # Per server, like registry_total: an alias listing is counted once, under its
    # canonical's source, not again under its own (else the list sums past the KPI).
    alias_by_source = alias_source_counts(db)
    per_source = sorted(((str(s), int(c) - alias_by_source.get(s, 0)) for s, c in src_rows),
                        key=lambda x: (-x[1], x[0]))
    by_source: List[dict] = [{"source": s, "count": c} for s, c in per_source if c > 0][:10]
    unassessed = max(0, int(registry_total) - int(scored))
    return {
        "scored": scored,
        "unassessed": unassessed,
        "registry_total": registry_total,
        "listings_total": listings_total,
        "risk_distribution": risk_distribution,
        "by_source": by_source,
    }


def _compute_fresh() -> Dict:
    from app.db import SessionLocal
    with SessionLocal() as db:
        return compute_summary(db)


from app.bg_value import BackgroundValue  # noqa: E402

# Served from memory; refreshed off the request path, last good value kept on error.
_SUMMARY = BackgroundValue(_compute_fresh, ttl=CACHE_TTL_SECS, err_ttl=60.0,
                           first_wait=5.0, name="dashboard_summary")


@router.get("/dashboard/summary")
def dashboard_summary(principal: Principal = Depends(get_principal)) -> dict:
    data = _SUMMARY.get()
    if data is None:
        return {"scored": 0, "unassessed": 0, "registry_total": 0, "listings_total": 0,
                "risk_distribution": {}, "by_source": [], "pending": True}
    return data


if __name__ == "__main__":
    import os
    os.environ.setdefault("DATABASE_URL", "sqlite://")
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db import Base
    from app.models import McpServerRegistry as R
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    s.add_all([
        R(server_id="a", risk_tier="HIGH", registry_source="github"),
        R(server_id="b", risk_tier="LOW", registry_source="npm"),
        R(server_id="c", risk_tier="unassessed", registry_source="github"),
        R(server_id="d", registry_source="gate_canary"),
    ])
    s.commit()
    d = compute_summary(s)
    assert d["registry_total"] == 4 and d["scored"] == 2 and d["unassessed"] == 2, d
    assert d["risk_distribution"] == {"HIGH": 1, "LOW": 1}, d
    assert {"source": "github", "count": 2} in d["by_source"], d
    assert all(x["source"] != "gate_canary" for x in d["by_source"]), d
    print("PASS")
