"""logic.py -- the service's data/computation layer (one concern, one file)."""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute, McpServerRegistry, Org, User


_TIER_VALUES = {
    "minimal": 1.0,
    "low": 1.0,
    "safe": 1.0,
    "medium": 2.0,
    "moderate": 2.0,
    "high": 3.0,
    "severe": 3.0,
    "critical": 4.0,
}


def _numeric_value(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value).strip().lower()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return _TIER_VALUES.get(text)


def get_submitter_distribution(db: Session) -> Dict[str, Any]:
    """Return dispute counts and tier shifts grouped by submitter and org."""
    rows = db.execute(
        select(
            McpScoreDispute.submitted_by,
            McpScoreDispute.status,
            McpScoreDispute.proposed_overall_risk,
            User.org_id,
            Org.name,
            McpServerRegistry.risk_tier,
        )
        .outerjoin(User, User.id == McpScoreDispute.submitted_by)
        .outerjoin(Org, Org.id == User.org_id)
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == McpScoreDispute.server_id,
        )
        .order_by(McpScoreDispute.submitted_by)
    ).all()

    grouped: Dict[Tuple[Any, Any], Dict[str, Any]] = {}

    for submitted_by, status, proposed_risk, org_id, org_name, risk_tier in rows:
        key = (submitted_by, org_id)
        if key not in grouped:
            grouped[key] = {
                "submitted_by": submitted_by,
                "total": 0,
                "by_status": {},
                "_shifts": [],
            }
        item = grouped[key]
        item["total"] += 1
        status_key = status or "unknown"
        item["by_status"][status_key] = item["by_status"].get(status_key, 0) + 1

        proposed_value = _numeric_value(proposed_risk)
        tier_value = _numeric_value(risk_tier)
        if proposed_value is not None and tier_value is not None:
            item["_shifts"].append(abs(proposed_value - tier_value))

    submitters = []
    for item in grouped.values():
        shifts = item.pop("_shifts")
        item["avg_tier_shift"] = (
            sum(shifts) / len(shifts) if shifts else None
        )
        submitters.append(item)

    return {
        "submitters": submitters,
        "total": len(submitters),
    }


def get_disputes_by_submitter(db: Session) -> Dict[str, Any]:
    return get_submitter_distribution(db)


def disputes_by_submitter(db: Session) -> Dict[str, Any]:
    return get_submitter_distribution(db)


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:")
    Org.__table__.create(engine)
    User.__table__.create(engine)
    McpServerRegistry.__table__.create(engine)
    McpScoreDispute.__table__.create(engine)
    Session = sessionmaker(bind=engine)

    with Session() as session:
        session.add(Org(id="org-1", name="Example Org"))
        session.add(
            User(
                id="user-alice",
                email="alice@example.com",
                org_id="org-1",
                password_hash="test",
                role="member",
            )
        )
        session.add(
            User(
                id="user-bob",
                email="bob@example.com",
                org_id="org-1",
                password_hash="test",
                role="member",
            )
        )
        session.add(
            McpServerRegistry(
                server_id="server-1",
                name="Example Server",
                risk_tier="medium",
            )
        )
        session.add(
            McpServerRegistry(
                server_id="server-2",
                name="Example Server 2",
                risk_tier="high",
            )
        )
        session.add(
            McpScoreDispute(
                explanation="First dispute",
                proposed_overall_risk=2.0,
                reason_category="accuracy",
                server_id="server-1",
                status="open",
                submitted_by="user-alice",
            )
        )
        session.add(
            McpScoreDispute(
                explanation="Second dispute",
                proposed_overall_risk=3.0,
                reason_category="accuracy",
                server_id="server-2",
                status="resolved",
                submitted_by="user-alice",
            )
        )
        session.add(
            McpScoreDispute(
                explanation="Third dispute",
                proposed_overall_risk=3.0,
                reason_category="accuracy",
                server_id="server-2",
                status="open",
                submitted_by="user-bob",
            )
        )
        session.commit()

        result = get_submitter_distribution(session)
        assert result["submitters"][0]["total"] == 2
        assert sum(result["submitters"][0]["by_status"].values()) == 2

    print("PASS")