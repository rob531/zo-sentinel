"""logic.py -- proposed tier-shift mix over the real application data layer."""

from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute, McpServerRegistry


TIER_ORDER = (
    "TRUSTED_GENERAL",
    "TRUSTED_RESEARCH",
    "ENTERPRISE_CONTROLLED",
    "CAUTION_LIMITED",
    "HIGH_RISK_ISOLATED",
    "KNOWN_THREAT",
    "INSUFFICIENT",
)
_TIER_INDEX = {tier: index for index, tier in enumerate(TIER_ORDER)}


def _direction(current_tier: Optional[str], proposed_tier: str) -> str:
    if current_tier not in _TIER_INDEX or proposed_tier not in _TIER_INDEX:
        return "unknown"
    current_index = _TIER_INDEX[current_tier]
    proposed_index = _TIER_INDEX[proposed_tier]
    if proposed_index < current_index:
        return "upgrade"
    if proposed_index > current_index:
        return "downgrade"
    return "same"


def proposed_tier_shift_mix(db: Session) -> Dict[str, object]:
    """Count disputes by server-side transition into each proposed risk tier."""
    rows = db.execute(
        select(
            McpScoreDispute.server_id,
            McpServerRegistry.risk_tier,
            McpScoreDispute.proposed_overall_risk,
            func.count(McpScoreDispute.id),
        )
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == McpScoreDispute.server_id,
        )
        .group_by(
            McpScoreDispute.server_id,
            McpServerRegistry.risk_tier,
            McpScoreDispute.proposed_overall_risk,
        )
        .order_by(McpScoreDispute.server_id, McpScoreDispute.proposed_overall_risk)
    ).all()

    shifts: List[Dict[str, object]] = []
    for server_id, current_tier, proposed_tier, disputes in rows:
        current = str(current_tier) if current_tier is not None else None
        proposed = str(proposed_tier)
        shifts.append(
            {
                "server_id": str(server_id),
                "current_tier": current,
                "proposed_tier": proposed,
                "direction": _direction(current, proposed),
                "disputes": int(disputes),
            }
        )

    return {"total": int(sum(shift["disputes"] for shift in shifts)), "shifts": shifts}


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    McpScoreDispute.__table__.create(engine)
    local_session = sessionmaker(bind=engine)()

    local_session.add(
        McpServerRegistry(
            server_id="server-self-test",
            risk_tier="ENTERPRISE_CONTROLLED",
            name="Self-test server",
        )
    )
    local_session.add_all(
        [
            McpScoreDispute(
                server_id="server-self-test",
                proposed_overall_risk="HIGH_RISK_ISOLATED",
                reason_category="test",
                explanation="downgrade",
                submitted_by="self-test",
                status="open",
            ),
            McpScoreDispute(
                server_id="server-self-test",
                proposed_overall_risk="TRUSTED_RESEARCH",
                reason_category="test",
                explanation="upgrade",
                submitted_by="self-test",
                status="open",
            ),
            McpScoreDispute(
                server_id="server-self-test",
                proposed_overall_risk="ENTERPRISE_CONTROLLED",
                reason_category="test",
                explanation="same",
                submitted_by="self-test",
                status="open",
            ),
        ]
    )
    local_session.commit()

    that_app = FastAPI()

    @that_app.get("/self-test")
    def self_test(session: Session = Depends(get_session)):
        return proposed_tier_shift_mix(session)

    that_app.dependency_overrides[get_session] = lambda: local_session

    with TestClient(that_app) as client:
        response = client.get("/self-test")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        assert len(payload["shifts"]) == 3
        assert any(
            shift["direction"] == "downgrade" for shift in payload["shifts"]
        )

    print("PASS")