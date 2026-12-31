"""router.py -- the service's HTTP surface (one concern, one file).

Thin APIRouter exposing `router`. Delegates to logic.py and injects the real
SQLAlchemy Session via Depends(get_session). Mirrors the structure of
services/_exemplar/router.py.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import param_coverage

router = APIRouter(prefix="/api", tags=["tool_param_coverage"])


class ParamInfo(BaseModel):
    param: str
    server_count: int
    tool_count: int


class ParamCoverageResponse(BaseModel):
    days: int
    param_count: int
    top_params: list[ParamInfo]


@router.get(
    "/tools/params/coverage",
    response_model=ParamCoverageResponse,
    summary="Parameter coverage across tools",
)
def get_coverage(
    days: int = Query(90, ge=1, le=3650, description="Number of days to look back"),
    db: Session = Depends(get_session),
) -> ParamCoverageResponse:
    """Return coverage statistics for tool parameters observed in the last *days*."""
    result = param_coverage(db, days)
    return ParamCoverageResponse(**result)


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from datetime import datetime, timedelta

    from app.db import Base
    from app.models import McpToolListSnapshot

    # ------------------------------------------------------------------- #
    # In‑memory SQLite setup (overrides the real DB dependency)
    # ------------------------------------------------------------------- #
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestSession = sessionmaker(bind=engine)

    def get_test_session() -> Session:  # pragma: no cover
        return TestSession()

    # ------------------------------------------------------------------- #
    # Populate test data
    # ------------------------------------------------------------------- #
    now = datetime.utcnow()
    snapshots = [
        McpToolListSnapshot(
            id=1,
            observed_at=now - timedelta(days=10),
            param_names=["alpha", "beta"],
            read_date=now,
            server_id=1,
            source="test",
            title="tool A",
            tool_name="tool_A",
            tool_sha256="sha256_a",
        ),
        McpToolListSnapshot(
            id=2,
            observed_at=now - timedelta(days=5),
            param_names=["alpha", "gamma"],
            read_date=now,
            server_id=2,
            source="test",
            title="tool B",
            tool_name="tool_B",
            tool_sha256="sha256_b",
        ),
        McpToolListSnapshot(
            id=3,
            observed_at=now - timedelta(days=2),
            param_names=["delta"],
            read_date=now,
            server_id=1,
            source="test",
            title="tool C",
            tool_name="tool_C",
            tool_sha256="sha256_c",
        ),
        McpToolListSnapshot(
            id=4,
            observed_at=now - timedelta(days=1),
            param_names=["epsilon", "beta"],
            read_date=now,
            server_id=3,
            source="test",
            title="tool D",
            tool_name="tool_D",
            tool_sha256="sha256_d",
        ),
    ]

    with TestSession() as sess:
        sess.add_all(snapshots)
        sess.commit()

    # ------------------------------------------------------------------- #
    # Build FastAPI app and mount router
    # ------------------------------------------------------------------- #
    app = FastAPI()
    app.dependency_overrides[get_session] = get_test_session
    app.include_router(router)

    client = TestClient(app)

    # ------------------------------------------------------------------- #
    # Execute test request
    # ------------------------------------------------------------------- #
    resp = client.get("/api/tools/params/coverage?days=365")
    assert resp.status_code == 200, f"Unexpected status {resp.status_code}"
    data = resp.json()

    # Basic contract checks
    assert "days" in data and data["days"] == 365
    assert "param_count" in data and isinstance(data["param_count"], int)
    assert "top_params" in data and isinstance(data["top_params"], list)

    # Verify shared parameter "alpha" appears with server_count == 2
    alpha_entry = next((p for p in data["top_params"] if p["param"] == "alpha"), None)
    assert alpha_entry is not None, "alpha param missing in top_params"
    assert alpha_entry["server_count"] == 2, f"alpha server_count={alpha_entry['server_count']}"

    print("PASS")