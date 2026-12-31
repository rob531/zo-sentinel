"""Logic for the registry verdict reasoning profile service."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def get_verdict_reasoning_profile(db: Session) -> Dict[str, Any]:
    """Compute reasoning, confidence, and risk-tier coverage by verdict."""
    reasoning = McpServerRegistry.verdict_reasoning
    has_reasoning = and_(
        reasoning.is_not(None),
        func.trim(reasoning) != "",
    )
    reasoning_length = func.length(reasoning)
    missing_risk_tier = or_(
        McpServerRegistry.risk_tier.is_(None),
        func.trim(McpServerRegistry.risk_tier) == "",
    )

    rows = db.execute(
        select(
            McpServerRegistry.verdict,
            func.count(),
            func.coalesce(
                func.sum(case((has_reasoning, 1), else_=0)),
                0,
            ),
            func.coalesce(
                func.avg(case((has_reasoning, reasoning_length), else_=None)),
                0.0,
            ),
            func.coalesce(
                func.max(case((has_reasoning, reasoning_length), else_=None)),
                0,
            ),
            func.coalesce(
                func.sum(
                    case((McpServerRegistry.confidence.is_(None), 1), else_=0)
                ),
                0,
            ),
            func.coalesce(
                func.sum(case((missing_risk_tier, 1), else_=0)),
                0,
            ),
        )
        .group_by(McpServerRegistry.verdict)
        .order_by(McpServerRegistry.verdict)
    ).all()

    verdicts = [
        {
            "verdict": verdict,
            "servers": int(servers),
            "with_reasoning": int(with_reasoning),
            "avg_reasoning_chars": float(avg_reasoning_chars or 0.0),
            "max_reasoning_chars": int(max_reasoning_chars or 0),
            "missing_confidence": int(missing_confidence or 0),
            "missing_risk_tier": int(missing_risk_tier or 0),
        }
        for (
            verdict,
            servers,
            with_reasoning,
            avg_reasoning_chars,
            max_reasoning_chars,
            missing_confidence,
            missing_risk_tier,
        ) in rows
    ]

    return {
        "verdicts": verdicts,
        "total_servers": sum(item["servers"] for item in verdicts),
    }


def build_verdict_reasoning_profile(db: Session) -> Dict[str, Any]:
    """Alias for callers that use the build-style function name."""
    return get_verdict_reasoning_profile(db)


def compute_verdict_reasoning_profile(db: Session) -> Dict[str, Any]:
    """Alias for callers that use the compute-style function name."""
    return get_verdict_reasoning_profile(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as test_db:
        test_db.add_all(
            [
                McpServerRegistry(
                    server_id="self-test-a-1",
                    name="Self-test A 1",
                    verdict="A",
                    verdict_reasoning="abc",
                    confidence=0.9,
                    risk_tier="low",
                ),
                McpServerRegistry(
                    server_id="self-test-a-2",
                    name="Self-test A 2",
                    verdict="A",
                    verdict_reasoning="12345",
                    confidence=0.8,
                    risk_tier="low",
                ),
                McpServerRegistry(
                    server_id="self-test-b-1",
                    name="Self-test B 1",
                    verdict="B",
                    verdict_reasoning="",
                    confidence=None,
                    risk_tier="",
                ),
            ]
        )
        test_db.commit()

    that_app = FastAPI()

    def override_get_session():
        with TestSession() as test_db:
            yield test_db

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/verdict-reasoning-profile")
    def self_test_profile(db: Session = Depends(get_session)):
        profile = get_verdict_reasoning_profile(db)
        profile["generated_at"] = datetime.now(timezone.utc).isoformat()
        return profile

    with TestSession() as test_db:
        profile = get_verdict_reasoning_profile(test_db)
        verdict_a = next(
            item for item in profile["verdicts"] if item["verdict"] == "A"
        )
        assert len(profile["verdicts"]) == 2
        assert verdict_a["servers"] == 2
        assert verdict_a["with_reasoning"] == 2
        assert verdict_a["avg_reasoning_chars"] == 4.0
        assert verdict_a["max_reasoning_chars"] == 5
        assert verdict_a["missing_confidence"] == 0
        assert verdict_a["missing_risk_tier"] == 0
        assert profile["total_servers"] == 3
        assert profile["verdicts"][1]["missing_confidence"] == 1
        assert profile["verdicts"][1]["missing_risk_tier"] == 1

    print("PASS")