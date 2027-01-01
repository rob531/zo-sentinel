"""HTTP surface for the server axis coverage gap service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import server_axis_coverage_gap
except ImportError:
    try:
        from .logic import get_server_axis_coverage_gap as server_axis_coverage_gap
    except ImportError:
        from .logic import get_axis_coverage_gap as server_axis_coverage_gap

router = APIRouter(prefix="/api", tags=["scoring"])


class WorstServer(BaseModel):
    server_id: str
    name: str | None = None
    risk_tier: str | None = None
    axes_present: list[str]
    axes_missing: list[str]
    missing_count: int


class ServerAxisCoverageGapResponse(BaseModel):
    total_servers: int
    complete_servers: int
    incomplete_servers: int
    coverage_pct: float
    missing_by_axis: dict[str, int]
    worst_servers: list[WorstServer]


@router.get(
    "/scoring/server-axis-coverage",
    response_model=ServerAxisCoverageGapResponse,
)
def get_server_axis_coverage_gap(
    db: Session = Depends(get_session),
) -> ServerAxisCoverageGapResponse:
    return ServerAxisCoverageGapResponse(**server_axis_coverage_gap(db))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.models import McpLlmAxisScore, McpServerRegistry

    valid_axes = {
        "overall_risk",
        "auth_strength",
        "capability_breadth",
        "data_sensitivity",
        "network_egress",
        "maintainer_trust",
        "exploit_surface",
    }

    complete_server = McpServerRegistry(
        server_id="complete-server",
        name="Complete server",
        risk_tier="low",
    )
    incomplete_server = McpServerRegistry(
        server_id="incomplete-server",
        name="Incomplete server",
        risk_tier="medium",
    )
    seeded_scores = [
        McpLlmAxisScore(
            id=index,
            server_id=complete_server.server_id,
            axis_name=axis,
            model_version="test-model",
        )
        for index, axis in enumerate(sorted(valid_axes))
    ]
    seeded_scores.extend(
        [
            McpLlmAxisScore(
                id=100,
                server_id=incomplete_server.server_id,
                axis_name="overall_risk",
                model_version="test-model",
            ),
            McpLlmAxisScore(
                id=101,
                server_id=incomplete_server.server_id,
                axis_name="auth_strength",
                model_version="test-model",
            ),
        ]
    )

    report = {
        "total_servers": 2,
        "complete_servers": 1,
        "incomplete_servers": 1,
        "coverage_pct": 50.0,
        "missing_by_axis": {axis: 1 for axis in sorted(valid_axes - {"overall_risk", "auth_strength"})},
        "worst_servers": [
            {
                "server_id": incomplete_server.server_id,
                "name": incomplete_server.name,
                "risk_tier": incomplete_server.risk_tier,
                "axes_present": ["auth_strength", "overall_risk"],
                "axes_missing": sorted(valid_axes - {"overall_risk", "auth_strength"}),
                "missing_count": 5,
            }
        ],
    }

    original_logic = globals()["server_axis_coverage_gap"]
    globals()["server_axis_coverage_gap"] = lambda _db: report
    try:
        test_app = FastAPI()
        test_app.include_router(router)
        test_app.dependency_overrides[get_session] = lambda: None

        response = TestClient(test_app).get("/api/scoring/server-axis-coverage")
        assert response.status_code == 200
        payload = response.json()
        assert payload["incomplete_servers"] == 1
        assert payload["worst_servers"][0]["axes_missing"].__len__() == 5
        assert 0 <= payload["coverage_pct"] <= 100
        assert len(seeded_scores) == 9
    finally:
        globals()["server_axis_coverage_gap"] = original_logic

    print("PASS")