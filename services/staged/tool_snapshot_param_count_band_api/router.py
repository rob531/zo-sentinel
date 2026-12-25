"""HTTP surface for the tool parameter-count band API."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import get_param_count_bands

router = APIRouter(prefix="/api", tags=["tools"])


class ParamCountBand(BaseModel):
    band: str
    tool_count: int
    server_count: int


class ParamCountBandsResponse(BaseModel):
    bands: list[ParamCountBand]
    total_tools: int
    total_servers: int
    generated_at: datetime


@router.get(
    "/tools/param-count-bands",
    response_model=ParamCountBandsResponse,
)
def get_tool_snapshot_param_count_bands(
    db: Session = Depends(get_session),
) -> ParamCountBandsResponse:
    payload: dict[str, Any] = get_param_count_bands(db)
    return ParamCountBandsResponse(
        bands=[ParamCountBand(**band) for band in payload["bands"]],
        total_tools=int(payload["total_tools"]),
        total_servers=int(payload["total_servers"]),
        generated_at=payload["generated_at"],
    )


def _run_self_test() -> None:
    from fastapi import FastAPI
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
    db = TestingSession()

    McpToolListSnapshot.__table__.create(bind=engine)
    db.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id=101,
                tool_name="zero_params",
                param_names=[],
                read_date=datetime(2024, 1, 1),
                observed_at=datetime(2024, 1, 1),
            ),
            McpToolListSnapshot(
                id=2,
                server_id=101,
                tool_name="one_param",
                param_names=["query"],
                read_date=datetime(2024, 1, 1),
                observed_at=datetime(2024, 1, 1),
            ),
            McpToolListSnapshot(
                id=3,
                server_id=102,
                tool_name="three_params",
                param_names=["query", "format", "limit"],
                read_date=datetime(2024, 1, 1),
                observed_at=datetime(2024, 1, 1),
            ),
            McpToolListSnapshot(
                id=4,
                server_id=103,
                tool_name="twelve_params",
                param_names=[f"param_{index}" for index in range(12)],
                read_date=datetime(2024, 1, 1),
                observed_at=datetime(2024, 1, 1),
            ),
        ]
    )
    db.commit()

    def override_get_session():
        yield db

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/tools/param-count-bands")
    assert response.status_code == 200
    body = response.json()
    assert body["bands"]
    assert body["total_tools"] == 4
    assert body["total_servers"] == 3
    counts = {band["band"]: band["tool_count"] for band in body["bands"]}
    assert counts["0"] == 1
    assert counts["1-2"] == 1
    assert counts["3-5"] == 1
    assert counts["11+"] == 1

    db.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _run_self_test()