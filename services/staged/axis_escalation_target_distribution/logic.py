"""services/staged/axis_escalation_target_distribution/logic.py

Data/computation layer for the axis_escalation_target_distribution service.
Provides a single pure function that aggregates escalated axis scores.
"""

from __future__ import annotations

from typing import List, Dict, Any

from sqlalchemy import func, select, distinct
from sqlalchemy.orm import Session

from app.models import McpLlmAxisScore


def escalation_target_distribution(db: Session) -> Dict[str, Any]:
    """Return aggregated escalation target data.

    The query groups escalated rows by ``escalated_to`` and ``axis_name`` and
    computes:

    * ``count`` – number of rows in the group
    * ``server_count`` – distinct ``server_id`` values in the group
    * ``mean_p_critical`` – average of ``p_critical`` for the group

    Rows where ``escalated`` is false are excluded.
    """
    stmt = (
        select(
            McpLlmAxisScore.escalated_to,
            McpLlmAxisScore.axis_name,
            func.count().label("count"),
            func.count(distinct(McpLlmAxisScore.server_id)).label("server_count"),
            func.avg(McpLlmAxisScore.p_critical).label("mean_p_critical"),
        )
        .where(McpLlmAxisScore.escalated.is_(True))
        .group_by(McpLlmAxisScore.escalated_to, McpLlmAxisScore.axis_name)
    )

    rows = db.execute(stmt).all()

    targets: List[Dict[str, Any]] = []
    total_escalated = 0

    for escalated_to, axis_name, count, server_count, mean_p_critical in rows:
        total_escalated += int(count)
        targets.append(
            {
                "escalated_to": escalated_to,
                "axis_name": axis_name,
                "count": int(count),
                "server_count": int(server_count),
                "mean_p_critical": float(mean_p_critical) if mean_p_critical is not None else None,
            }
        )

    return {"total_escalated": total_escalated, "targets": targets}


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.db import Base  # type: ignore

    # In‑memory SQLite engine (Postgres‑compatible for the subset we use)
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    SessionLocal = sessionmaker(bind=engine)
    db: Session = SessionLocal()

    # Seed data
    rows = [
        McpLlmAxisScore(
            id=1,
            axis_name="breadth",
            model_version="v1",
            server_id="srv-1",
            escalated=True,
            escalated_to="capability_breadth",
            p_critical=0.9,
            p_top=0.95,
        ),
        McpLlmAxisScore(
            id=2,
            axis_name="egress",
            model_version="v1",
            server_id="srv-2",
            escalated=True,
            escalated_to="network_egress",
            p_critical=0.5,
            p_top=0.55,
        ),
        McpLlmAxisScore(
            id=3,
            axis_name="breadth",
            model_version="v1",
            server_id="srv-3",
            escalated=False,
            escalated_to=None,
            p_critical=0.2,
            p_top=0.25,
        ),
    ]

    db.add_all(rows)
    db.commit()

    result = escalation_target_distribution(db)

    assert result["total_escalated"] == 2, "total_escalated mismatch"
    # Expect two distinct targets, each with count 1 and server_count 1
    for target in result["targets"]:
        assert target["count"] == 1, "per‑target count mismatch"
        assert target["server_count"] == 1, "per‑target server_count mismatch"

    print("PASS")