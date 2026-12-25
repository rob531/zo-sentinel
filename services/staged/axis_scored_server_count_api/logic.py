"""Axis-scored server count computation over the real application models."""

from __future__ import annotations

import uuid
from typing import Callable

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpLlmAxisScore


def axis_scored_server_counts(db: Session) -> list[dict[str, str | int]]:
    """Count distinct scored servers and score rows for each axis."""
    rows = db.execute(
        select(
            McpLlmAxisScore.axis_name,
            func.count(func.distinct(McpLlmAxisScore.server_id)).label(
                "scored_servers"
            ),
            func.count(McpLlmAxisScore.id).label("score_rows"),
        )
        .group_by(McpLlmAxisScore.axis_name)
        .order_by(McpLlmAxisScore.axis_name.asc())
    ).all()

    return [
        {
            "axis_name": str(axis_name),
            "scored_servers": int(scored_servers),
            "score_rows": int(score_rows),
        }
        for axis_name, scored_servers, score_rows in rows
    ]


get_axis_scored_server_counts = axis_scored_server_counts
axis_scored_server_count = axis_scored_server_counts
get_axis_scored_server_count = axis_scored_server_counts


def _identifier(column: object, fallback: str) -> object:
    try:
        python_type = column.type.python_type
    except (AttributeError, NotImplementedError):
        return fallback

    if python_type is int:
        return abs(hash(fallback)) % 1_000_000_000
    if python_type is uuid.UUID:
        return uuid.uuid4()
    return fallback


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)()

    try:
        score_id = McpLlmAxisScore.__table__.c.id
        server_id = McpLlmAxisScore.__table__.c.server_id
        fixtures = (
            ("contract-axis", "contract-server-a"),
            ("contract-axis", "contract-server-b"),
            ("other-axis", "contract-server-a"),
            ("other-axis", "contract-server-c"),
        )
        for index, (axis_name, server) in enumerate(fixtures, start=1):
            testing_session.add(
                McpLlmAxisScore(
                    id=_identifier(score_id, f"score-{index}"),
                    axis_name=axis_name,
                    model_version="self-test-model",
                    server_id=_identifier(server_id, server),
                )
            )
        testing_session.commit()

        test_app = FastAPI()

        @test_app.get("/api/axis/scored-server-count")
        def scored_server_count(db: Session = Depends(get_session)):
            return {"axes": axis_scored_server_counts(db)}

        test_app.dependency_overrides[get_session] = lambda: testing_session
        response = TestClient(test_app).get("/api/axis/scored-server-count")

        assert response.status_code == 200
        axes = response.json()["axes"]
        contract_axis = next(
            axis for axis in axes if axis["axis_name"] == "contract-axis"
        )
        assert contract_axis["scored_servers"] == 2
        assert contract_axis["score_rows"] == 2
    finally:
        testing_session.close()
        engine.dispose()

    print("PASS")


if __name__ == "__main__":
    _self_test()