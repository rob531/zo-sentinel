"""logic.py -- model pairing aggregation for axis scores."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def _timestamp_key(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def model_pairing_report(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return axis-score counts grouped by decision-rule and model versions."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(0, int(days)))
    rows = db.execute(
        select(McpLlmAxisScore).where(McpLlmAxisScore.scored_at >= cutoff)
    ).scalars().all()

    groups: Dict[tuple, Dict[str, Any]] = {}
    for row in rows:
        key = (row.decision_rule_version, row.model_version)
        group = groups.setdefault(
            key,
            {
                "decision_rule_version": row.decision_rule_version,
                "model_version": row.model_version,
                "score_count": 0,
                "server_ids": set(),
                "adapter_sha256s": set(),
                "axes": set(),
                "first_scored_at": None,
                "last_scored_at": None,
            },
        )
        group["score_count"] += 1
        if row.server_id is not None:
            group["server_ids"].add(row.server_id)
        if row.adapter_sha256 is not None:
            group["adapter_sha256s"].add(row.adapter_sha256)
        if row.axis_name is not None:
            group["axes"].add(row.axis_name)
        if row.scored_at is not None:
            if group["first_scored_at"] is None or _timestamp_key(row.scored_at) < _timestamp_key(
                group["first_scored_at"]
            ):
                group["first_scored_at"] = row.scored_at
            if group["last_scored_at"] is None or _timestamp_key(row.scored_at) > _timestamp_key(
                group["last_scored_at"]
            ):
                group["last_scored_at"] = row.scored_at

    pairs = []
    for group in groups.values():
        pairs.append(
            {
                "decision_rule_version": group["decision_rule_version"],
                "model_version": group["model_version"],
                "score_count": group["score_count"],
                "server_count": len(group["server_ids"]),
                "adapter_sha256s": sorted(group["adapter_sha256s"]),
                "axes": sorted(group["axes"]),
                "first_scored_at": group["first_scored_at"],
                "last_scored_at": group["last_scored_at"],
            }
        )

    pairs.sort(
        key=lambda pair: (
            str(pair["decision_rule_version"] or ""),
            str(pair["model_version"] or ""),
        )
    )
    return {
        "days": int(days),
        "pairs": pairs,
        "total_pairs": len(pairs),
        "generated_at": datetime.now(timezone.utc),
    }


def model_pairing(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return the model-pairing report."""
    return model_pairing_report(db, days)


def get_model_pairing(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return the model-pairing report."""
    return model_pairing_report(db, days)


def model_pairing_summary(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return the model-pairing report."""
    return model_pairing_report(db, days)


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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    McpLlmAxisScore.__table__.create(bind=engine)
    testing_session = TestingSession()
    now = datetime.now(timezone.utc)
    rows = [
        McpLlmAxisScore(
            id=1,
            server_id=1,
            axis_name="security",
            decision_rule_version="rules-v1",
            model_version="model-a",
            adapter_sha256="adapter-a",
            scored_at=now - timedelta(minutes=5),
        ),
        McpLlmAxisScore(
            id=2,
            server_id=1,
            axis_name="privacy",
            decision_rule_version="rules-v1",
            model_version="model-a",
            adapter_sha256="adapter-b",
            scored_at=now - timedelta(minutes=4),
        ),
        McpLlmAxisScore(
            id=3,
            server_id=1,
            axis_name="security",
            decision_rule_version="rules-v2",
            model_version="model-b",
            adapter_sha256="adapter-c",
            scored_at=now - timedelta(minutes=3),
        ),
        McpLlmAxisScore(
            id=4,
            server_id=2,
            axis_name="privacy",
            decision_rule_version="rules-v2",
            model_version="model-b",
            adapter_sha256="adapter-d",
            scored_at=now - timedelta(minutes=2),
        ),
        McpLlmAxisScore(
            id=5,
            server_id=3,
            axis_name="reliability",
            decision_rule_version="rules-v2",
            model_version="model-b",
            adapter_sha256="adapter-e",
            scored_at=now - timedelta(minutes=1),
        ),
    ]
    testing_session.add_all(rows)
    testing_session.commit()

    def override_get_session():
        with TestingSession() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/axes/model-pairing")
    def pairing(days: int = 30, db: Session = Depends(get_session)):
        return model_pairing_report(db, days)

    response = TestClient(that_app).get("/api/axes/model-pairing")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_pairs"] == 2
    multi_axis_pair = next(
        pair
        for pair in payload["pairs"]
        if pair["decision_rule_version"] == "rules-v1"
        and pair["model_version"] == "model-a"
    )
    assert len(multi_axis_pair["axes"]) == 2
    assert multi_axis_pair["server_count"] == 1
    assert multi_axis_pair["last_scored_at"]
    print("PASS")