"""GET /risk_tier_summary: servers per registry risk tier (public, unauthenticated).

r11-172 (2026-12-25): this summary counted one row per directory LISTING, while its own
docstring (and every per-server surface: /mcp get_assessment, /s/{id}, the sitemap,
/servers/ranked-by-risk) counts a SERVER, resolving an alias listing to its canonical
server (app/identity.py). On prod the tiers summed to 692,446 for 604,805 servers:
87,641 alias listings, 2,308 of the 22,994 CRITICAL. Each tier now subtracts its alias
listings, from the SAME off-request (tier, source) matrix /report/risk-tiers-by-source
already reads (r11-167, PR#18844), so the two public reports agree and no new query
runs on the request path. When the alias counts are not known (IDENTITY_RESOLVE=0, table
missing, cache cold) the summary fails open to per-listing, the behaviour before.

r11-309 (2026-12-27): hidden agent-payments pool listings (served_tier.is_hidden) are left out
too. Their registry tier is stale on purpose and every per-server surface withholds it, but
this public summary still published it as a count. See risk_tier_by_source_report_api.
"""
from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.db import get_session
from app.models import McpServerRegistry
from app.read_surface_guard import arm_statement_timeout, timeout_as_503
from typing import Dict

router = APIRouter()


def _alias_by_tier() -> Dict[object, int]:
    """{raw tier: listings to leave out} summed over sources, {} when not known (fail open):
    alias listings (r11-172) plus hidden agent-payments pool listings (r11-309), from the same
    two off-request matrices /report/risk-tiers-by-source subtracts, so the reports agree."""
    try:
        from risk_tier_by_source_report_api import _alias_matrix, _hidden_pool
        matrix = _alias_matrix()
        pool = _hidden_pool(bool(matrix))
    except Exception:  # noqa: BLE001 -- a count is display only; never fail the summary
        return {}
    by_tier: Dict[object, int] = {}
    for m in (matrix, pool):
        for (tier, _src), n in m.items():
            by_tier[tier] = by_tier.get(tier, 0) + int(n)
    return by_tier


def get_risk_tier_summary(db: Session) -> Dict[str, int]:
    """
    Aggregates risk tier counts across all MCP servers by grouping by risk_tier
    and counting servers in each tier. risk_tier is a column of the server
    registry; alias listings of one server are subtracted so a server counts once,
    under its canonical listing's tier.
    """
    arm_statement_timeout(db)
    try:
        rows = db.query(McpServerRegistry.risk_tier, func.count()).group_by(
            McpServerRegistry.risk_tier).all()
    except Exception as exc:
        raise timeout_as_503(exc)
    aliases = _alias_by_tier()
    summary: Dict[str, int] = {}
    for tier, count in rows:
        # A cached alias count can trail the live count by up to the cache ttl: clamp.
        n = max(0, int(count) - int(aliases.get(tier, 0)))
        if n == 0:
            continue
        key = tier or "unassessed"
        summary[key] = summary.get(key, 0) + n
    return summary

@router.get("/risk_tier_summary", response_model=Dict[str, int])
def risk_tier_summary(db: Session = Depends(get_session)) -> Dict[str, int]:
    return get_risk_tier_summary(db)

if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db import get_session
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Override the session for testing
    test_engine = create_engine("sqlite:///:memory:")
    TestSession = sessionmaker(bind=test_engine)
    app.dependency_overrides[get_session] = lambda: TestSession()

    # Create test data
    from app.models import McpServerRegistry
    test_session = TestSession()
    test_session.add_all([
        McpServerRegistry(server_id="1", risk_tier="TRUSTED_GENERAL"),
        McpServerRegistry(server_id="2", risk_tier="TRUSTED_GENERAL"),
        McpServerRegistry(server_id="3", risk_tier="HIGH_RISK_ISOLATED"),
        McpServerRegistry(server_id="4", risk_tier="HIGH_RISK_ISOLATED"),
        McpServerRegistry(server_id="5", risk_tier="HIGH_RISK_ISOLATED"),
    ])
    test_session.commit()

    client = TestClient(app)
    response = client.get("/risk_tier_summary")
    assert response.status_code == 200
    result = response.json()
    assert "TRUSTED_GENERAL" in result and isinstance(result["TRUSTED_GENERAL"], int)
    assert "HIGH_RISK_ISOLATED" in result and isinstance(result["HIGH_RISK_ISOLATED"], int)
    print("PASS")