"""Data and computation layer for model-version score mixing."""

from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def model_version_mix(db: Session) -> List[Dict[str, Any]]:
    """Return score-row, server, and axis counts grouped by model version."""
    rows = db.execute(
        select(
            McpLlmAxisScore.model_version,
            func.count(McpLlmAxisScore.id),
            func.count(McpLlmAxisScore.server_id.distinct()),
            func.count(McpLlmAxisScore.axis_name.distinct()),
        )
        .group_by(McpLlmAxisScore.model_version)
        .order_by(func.count(McpLlmAxisScore.id).desc(), McpLlmAxisScore.model_version)
    ).all()

    return [
        {
            "model_version": model_version,
            "score_rows": int(score_rows),
            "servers": int(servers),
            "axes": int(axes),
        }
        for model_version, score_rows, servers, axes in rows
    ]


def _self_test() -> None:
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
    session_factory = sessionmaker(bind=engine)

    with session_factory() as db:
        row_id = 1
        for model_version in ("model-a", "model-b"):
            for server_number in range(1, 4):
                for axis_name in ("safety", "quality"):
                    db.add(
                        McpLlmAxisScore(
                            id=row_id,
                            model_version=model_version,
                            server_id=f"server-{server_number}",
                            axis_name=axis_name,
                        )
                    )
                    row_id += 1
        db.commit()

        def override_get_session():
            yield db

        test_app = FastAPI()
        test_app.dependency_overrides[get_session] = override_get_session

        @test_app.get("/api/scores/model-version-mix")
        def model_version_mix_endpoint(db: Session = Depends(get_session)):
            return {"model_versions": model_version_mix(db)}

        response = TestClient(test_app).get("/api/scores/model-version-mix")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["model_versions"]) == 2
        assert payload["model_versions"][0]["model_version"] == "model-a"
        assert payload["model_versions"][0]["score_rows"] == 6
        assert payload["model_versions"][0]["servers"] == 3
        assert payload["model_versions"][0]["axes"] == 2

    print("PASS")


if __name__ == "__main__":
    _self_test()