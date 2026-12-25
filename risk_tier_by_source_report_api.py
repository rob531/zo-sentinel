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
from typing import Dict, List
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
    by_source: Dict[str, Dict[str, int]] = {}
    for source, tier, count in rows:
        # A cached alias count can trail the live count by up to the cache ttl: clamp.
        n = max(0, int(count) - int(aliases.get((tier, source), 0)))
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