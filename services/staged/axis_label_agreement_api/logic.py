"""logic.py -- axis label agreement computation over the real score model."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


LEGAL_AXIS_NAMES: Tuple[str, ...] = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)


def _as_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _probability_values(probs: Any) -> List[float]:
    """Return probability values in label-index order where possible."""
    if probs is None:
        return []

    if isinstance(probs, str):
        try:
            probs = json.loads(probs)
        except (TypeError, ValueError, json.JSONDecodeError):
            return []

    if isinstance(probs, dict):
        numeric_items: List[Tuple[int, float]] = []
        for key, value in probs.items():
            try:
                numeric_items.append((int(key), float(value)))
            except (TypeError, ValueError):
                continue
        if numeric_items:
            numeric_items.sort(key=lambda item: item[0])
            return [value for _, value in numeric_items]
        return [
            float(value)
            for value in probs.values()
            if _as_float(value) is not None
        ]

    if isinstance(probs, Sequence) and not isinstance(probs, (bytes, bytearray)):
        values: List[float] = []
        for value in probs:
            number = _as_float(value)
            if number is not None:
                values.append(number)
        return values

    return []


def _argmax_index(probs: Any) -> Optional[int]:
    values = _probability_values(probs)
    if not values:
        return None
    return max(range(len(values)), key=lambda index: values[index])


def get_axis_label_agreement(db: Session) -> List[Dict[str, Any]]:
    """Compute label distributions and agreement statistics per legal axis."""
    rows = db.execute(
        select(McpLlmAxisScore).where(
            McpLlmAxisScore.axis_name.in_(LEGAL_AXIS_NAMES)
        )
    ).scalars().all()

    grouped: Dict[str, List[McpLlmAxisScore]] = {}
    for row in rows:
        axis_name = row.axis_name
        if axis_name not in LEGAL_AXIS_NAMES:
            continue
        grouped.setdefault(axis_name, []).append(row)

    output: List[Dict[str, Any]] = []
    for axis_name in LEGAL_AXIS_NAMES:
        axis_rows = grouped.get(axis_name)
        if not axis_rows:
            continue

        label_counts: Dict[str, int] = {}
        p_top_values: List[float] = []
        agreement_count = 0
        decision_rule_versions = set()

        for row in axis_rows:
            label = row.label if row.label is not None else "unknown"
            label_counts[str(label)] = label_counts.get(str(label), 0) + 1

            p_top = _as_float(row.p_top)
            if p_top is not None:
                p_top_values.append(p_top)

            argmax = _argmax_index(row.probs)
            try:
                label_index = int(row.label_index) if row.label_index is not None else None
            except (TypeError, ValueError):
                label_index = None

            if (
                p_top is not None
                and p_top >= 0.5
                and argmax is not None
                and label_index == argmax
            ):
                agreement_count += 1

            if row.decision_rule_version is not None:
                decision_rule_versions.add(str(row.decision_rule_version))

        output.append(
            {
                "axis_name": axis_name,
                "n_rows": len(axis_rows),
                "label_counts": label_counts,
                "mean_p_top": (
                    sum(p_top_values) / len(p_top_values)
                    if p_top_values
                    else 0.0
                ),
                "agreement_rate": agreement_count / len(axis_rows),
                "decision_rule_versions": sorted(decision_rule_versions),
            }
        )

    return output


def axis_label_agreement(db: Session) -> List[Dict[str, Any]]:
    """Compatibility alias for callers using the endpoint name."""
    return get_axis_label_agreement(db)


def compute_axis_label_agreement(db: Session) -> List[Dict[str, Any]]:
    """Compatibility alias for computation-oriented callers."""
    return get_axis_label_agreement(db)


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
    McpLlmAxisScore.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = TestingSession()
    try:
        for server_id in range(3):
            for axis_name in (
                "overall_risk",
                "auth_strength",
                "capability_breadth",
            ):
                matching = axis_name != "auth_strength"
                db.add(
                    McpLlmAxisScore(
                        id=server_id * 10 + LEGAL_AXIS_NAMES.index(axis_name),
                        server_id=server_id,
                        axis_name=axis_name,
                        label="high" if matching else "low",
                        label_index=0 if matching else 1,
                        probs=[0.85, 0.15],
                        p_top=0.9,
                        p_critical=0.1,
                        p_danger=0.1,
                        decision_rule_version="test-v1",
                        model_version="test-model",
                    )
                )
        db.commit()

        test_app = FastAPI()

        @test_app.get("/api/axes/label-agreement")
        def axis_label_agreement_endpoint(
            session: Session = Depends(get_session),
        ) -> Dict[str, Any]:
            return {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "axes": get_axis_label_agreement(session),
            }

        test_app.dependency_overrides[get_session] = lambda: db
        with TestClient(test_app) as client:
            response = client.get("/api/axes/label-agreement")
            assert response.status_code == 200
            payload = response.json()
            assert len(LEGAL_AXIS_NAMES) == 7
            assert all(
                axis["axis_name"] in LEGAL_AXIS_NAMES
                for axis in payload["axes"]
            )
            assert len(payload["axes"]) == 3
            by_axis = {axis["axis_name"]: axis for axis in payload["axes"]}
            assert by_axis["overall_risk"]["agreement_rate"] == 1.0
            assert by_axis["auth_strength"]["agreement_rate"] < 1.0
            assert by_axis["capability_breadth"]["agreement_rate"] == 1.0
            assert all(
                sum(axis["label_counts"].values()) == axis["n_rows"]
                for axis in payload["axes"]
            )
    finally:
        db.close()
        engine.dispose()

    print("PASS")