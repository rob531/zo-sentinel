"""logic.py -- the service's data/computation layer (one concern, one file).

The registry is read through the real application database session. Reasoning
lengths are calculated with SQLAlchemy expressions using portable length().
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def verdict_reasoning_length(db: Session) -> Dict[str, Any]:
    """Return reasoning-length statistics grouped by non-null registry verdict."""
    rows = db.execute(
        select(
            McpServerRegistry.verdict,
            func.count(McpServerRegistry.server_id),
            func.sum(
                case(
                    (func.length(McpServerRegistry.verdict_reasoning) > 0, 1),
                    else_=0,
                )
            ),
            func.min(func.length(McpServerRegistry.verdict_reasoning)),
            func.avg(func.length(McpServerRegistry.verdict_reasoning)),
            func.max(func.length(McpServerRegistry.verdict_reasoning)),
        )
        .where(McpServerRegistry.verdict.is_not(None))
        .group_by(McpServerRegistry.verdict)
        .order_by(McpServerRegistry.verdict)
    ).all()

    by_verdict: List[Dict[str, Any]] = []
    for verdict, servers, with_reasoning, min_len, avg_len, max_len in rows:
        by_verdict.append(
            {
                "verdict": verdict,
                "servers": int(servers),
                "with_reasoning": int(with_reasoning or 0),
                "min_len": int(min_len) if min_len is not None else None,
                "avg_len": float(avg_len) if avg_len is not None else None,
                "max_len": int(max_len) if max_len is not None else None,
            }
        )

    unscored = db.execute(
        select(func.count(McpServerRegistry.server_id)).where(
            McpServerRegistry.verdict.is_(None)
        )
    ).scalar_one()

    return {"by_verdict": by_verdict, "unscored": int(unscored)}


def _self_test() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine)

    test_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/self-test")
    def _self_test_route(db: Session = Depends(get_session)):
        return verdict_reasoning_length(db)

    with SessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(server_id="s1", verdict="safe", verdict_reasoning="ok"),
                McpServerRegistry(server_id="s2", verdict="safe", verdict_reasoning=None),
                McpServerRegistry(server_id="s3", verdict="unsafe", verdict_reasoning="bad"),
                McpServerRegistry(server_id="s4", verdict=None, verdict_reasoning="ignored"),
            ]
        )
        session.commit()

        result = verdict_reasoning_length(session)

    assert result["unscored"] == 1
    assert result["by_verdict"] == [
        {
            "verdict": "safe",
            "servers": 2,
            "with_reasoning": 1,
            "min_len": 2,
            "avg_len": 2.0,
            "max_len": 2,
        },
        {
            "verdict": "unsafe",
            "servers": 1,
            "with_reasoning": 1,
            "min_len": 3,
            "avg_len": 3.0,
            "max_len": 3,
        },
    ]
    print("PASS")


if __name__ == "__main__":
    _self_test()