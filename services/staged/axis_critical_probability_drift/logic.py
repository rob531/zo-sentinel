"""services/staged/axis_critical_probability_drift/logic.py

Data/computation layer for the *axis_critical_probability_drift* service.
Provides a single pure function that operates over a SQLAlchemy Session.
"""

from __future__ import annotations

from typing import Dict, List, Any

from sqlalchemy import func, select, case
from sqlalchemy.orm import Session

from app.db import get_session, Base
from app.models import McpLlmAxisScore


VALID_AXES = {
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
}


def axis_critical_probability_drift(db: Session) -> Dict[str, Any]:
    """
    Compute drift statistics per axis.

    Returns a mapping with three keys:
        * ``axes`` – a list of dicts, one per valid axis present in the data,
          each containing:
            - axis_name
            - rows
            - mean_p_critical
            - max_p_critical
            - critical_over_top
            - escalated_rows
            - escalated_to_values (list of distinct non‑null values)
        * ``unexpected_axes`` – list of distinct axis_name values not in
          ``VALID_AXES``.
        * ``total_rows`` – total number of rows in ``mcp_llm_axis_scores``.
    """
    # ----- aggregate numeric statistics per axis -----
    agg_stmt = (
        select(
            McpLlmAxisScore.axis_name,
            func.count().label("rows"),
            func.avg(McpLlmAxisScore.p_critical).label("mean_p_critical"),
            func.max(McpLlmAxisScore.p_critical).label("max_p_critical"),
            func.sum(
                case(
                    (McpLlmAxisScore.p_critical > McpLlmAxisScore.p_top, 1),
                    else_=0,
                )
            ).label("critical_over_top"),
            func.sum(
                case(
                    (McpLlmAxisScore.escalated.is_(True), 1),
                    else_=0,
                )
            ).label("escalated_rows"),
        )
        .group_by(McpLlmAxisScore.axis_name)
    )
    agg_rows = db.execute(agg_stmt).all()

    # ----- collect distinct escalated_to per axis -----
    escalated_to_map: Dict[str, List[Any]] = {}
    for axis_name, *_ in agg_rows:
        esc_stmt = (
            select(McpLlmAxisScore.escalated_to)
            .where(
                McpLlmAxisScore.axis_name == axis_name,
                McpLlmAxisScore.escalated_to.is_not(None),
            )
            .distinct()
        )
        values = [v for (v,) in db.execute(esc_stmt).all()]
        escalated_to_map[axis_name] = values

    # ----- build result structures -----
    axes_out: List[Dict[str, Any]] = []
    unexpected_axes_set: set[str] = set()
    total_rows = 0

    for (
        axis_name,
        rows,
        mean_p_critical,
        max_p_critical,
        critical_over_top,
        escalated_rows,
    ) in agg_rows:
        total_rows += rows
        if axis_name in VALID_AXES:
            axes_out.append(
                {
                    "axis_name": axis_name,
                    "rows": int(rows),
                    "mean_p_critical": float(mean_p_critical) if mean_p_critical is not None else None,
                    "max_p_critical": float(max_p_critical) if max_p_critical is not None else None,
                    "critical_over_top": int(critical_over_top),
                    "escalated_rows": int(escalated_rows),
                    "escalated_to_values": escalated_to_map.get(axis_name, []),
                }
            )
        else:
            unexpected_axes_set.add(axis_name)

    return {
        "axes": axes_out,
        "unexpected_axes": sorted(unexpected_axes_set),
        "total_rows": total_rows,
    }


# --------------------------------------------------------------------------- #
# Self‑test (executed when the module is run directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import sys
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from fastapi import FastAPI, Depends
    from contextlib import contextmanager

    # In‑memory SQLite engine (Postgres‑compatible for the subset we use)
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=__import__("sqlalchemy.pool").pool.StaticPool,
    )
    Base.metadata.create_all(bind=engine)

    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    @contextmanager
    def test_session():
        sess = SessionLocal()
        try:
            yield sess
            sess.commit()
        finally:
            sess.close()

    # FastAPI app to demonstrate dependency override (mirrors real usage)
    app = FastAPI()

    async def get_test_session() -> Session:
        with test_session() as s:
            yield s

    app.dependency_overrides[get_session] = get_test_session

    # Seed data
    with test_session() as db:
        rows_to_add = [
            McpLlmAxisScore(
                id=1,
                server_id=1,
                axis_name="overall_risk",
                label="low",
                label_index=0,
                probs="{}",
                p_top=0.6,
                p_critical=0.4,
                p_danger=0.2,
                escalated=False,
                escalated_to=None,
                decision_rule_version="v1",
                model_version="m1",
            ),
            McpLlmAxisScore(
                id=2,
                server_id=2,
                axis_name="overall_risk",
                label="high",
                label_index=2,
                probs="{}",
                p_top=0.5,
                p_critical=0.7,  # critical > top
                p_danger=0.3,
                escalated=True,
                escalated_to="team_a",
                decision_rule_version="v1",
                model_version="m1",
            ),
            McpLlmAxisScore(
                id=3,
                server_id=3,
                axis_name="auth_strength",
                label="medium",
                label_index=1,
                probs="{}",
                p_top=0.8,
                p_critical=0.1,
                p_danger=0.05,
                escalated=False,
                escalated_to=None,
                decision_rule_version="v1",
                model_version="m1",
            ),
            McpLlmAxisScore(
                id=4,
                server_id=4,
                axis_name="auth_strength",
                label="high",
                label_index=2,
                probs="{}",
                p_top=0.4,
                p_critical=0.5,
                p_danger=0.2,
                escalated=True,
                escalated_to="team_b",
                decision_rule_version="v1",
                model_version="m1",
            ),
            McpLlmAxisScore(
                id=5,
                server_id=5,
                axis_name="unknown_axis",  # unexpected
                label="low",
                label_index=0,
                probs="{}",
                p_top=0.3,
                p_critical=0.2,
                p_danger=0.1,
                escalated=False,
                escalated_to=None,
                decision_rule_version="v1",
                model_version="m1",
            ),
        ]
        db.add_all(rows_to_add)

    # Run the computation
    with test_session() as db:
        result = axis_critical_probability_drift(db)

    # Assertions per contract
    try:
        assert result["total_rows"] == 5, "total rows mismatch"
        assert len(result["unexpected_axes"]) == 1, "unexpected_axes length mismatch"
        # Find the overall_risk entry
        overall = next(ax for ax in result["axes"] if ax["axis_name"] == "overall_risk")
        assert overall["critical_over_top"] == 1, "critical_over_top count mismatch"
        print("PASS")
    except AssertionError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        sys.exit(1)