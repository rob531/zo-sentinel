"""logic.py -- verdict reasoning coverage computation over the real app registry."""
from __future__ import annotations

from typing import Dict

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def get_reason_coverage(db: Session) -> Dict[str, object]:
    """Return reasoning coverage and mean confidence grouped by registry verdict."""
    rows = db.execute(
        select(
            McpServerRegistry.verdict,
            func.count().label("server_count"),
            func.sum(
                case(
                    (
                        or_(
                            McpServerRegistry.verdict_reasoning.is_(None),
                            func.trim(McpServerRegistry.verdict_reasoning) == "",
                        ),
                        0,
                    ),
                    else_=1,
                )
            ).label("with_reasoning_count"),
            func.avg(McpServerRegistry.confidence).label("mean_confidence"),
        )
        .group_by(McpServerRegistry.verdict)
    ).all()

    verdicts = []
    total_servers = 0
    for verdict, server_count, with_reasoning_count, mean_confidence in rows:
        server_count = int(server_count)
        with_reasoning_count = int(with_reasoning_count or 0)
        total_servers += server_count
        verdicts.append(
            {
                "verdict": verdict or "unknown",
                "server_count": server_count,
                "with_reasoning_count": with_reasoning_count,
                "reasoning_coverage_pct": (
                    round(100.0 * with_reasoning_count / server_count, 2)
                    if server_count
                    else 0.0
                ),
                "mean_confidence": (
                    float(mean_confidence) if mean_confidence is not None else None
                ),
            }
        )

    return {"verdicts": verdicts, "total_servers": total_servers}


get_verdict_reason_coverage = get_reason_coverage
reason_coverage = get_reason_coverage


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
    test_session_factory = sessionmaker(bind=engine)

    with test_session_factory() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="trusted-1",
                    verdict="TRUSTED_GENERAL",
                    verdict_reasoning="",
                    confidence=0.8,
                ),
                McpServerRegistry(
                    server_id="trusted-2",
                    verdict="TRUSTED_GENERAL",
                    verdict_reasoning="Validated source and ownership.",
                    confidence=0.6,
                ),
                McpServerRegistry(
                    server_id="high-risk-1",
                    verdict="HIGH_RISK",
                    verdict_reasoning="Untrusted registry entry.",
                    confidence=0.4,
                ),
                McpServerRegistry(
                    server_id="unknown-confidence-1",
                    verdict="REVIEW",
                    verdict_reasoning="Requires additional review.",
                    confidence=None,
                ),
            ]
        )
        db.commit()

    that_app = FastAPI()

    @that_app.get("/api/verdict/reason-coverage")
    def reason_coverage_endpoint(db: Session = Depends(get_session)):
        return get_reason_coverage(db)

    def override_get_session():
        with test_session_factory() as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(that_app).get("/api/verdict/reason-coverage")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 4
    trusted = next(
        item for item in payload["verdicts"] if item["verdict"] == "TRUSTED_GENERAL"
    )
    assert trusted["server_count"] == 2
    assert trusted["with_reasoning_count"] == 1
    assert trusted["reasoning_coverage_pct"] == 50
    assert trusted["mean_confidence"] == 0.7
    print("PASS")