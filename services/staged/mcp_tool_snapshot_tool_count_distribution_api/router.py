"""HTTP surface for MCP tool-count distribution reporting."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterator

from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import tool_count_distribution

router = APIRouter(
    prefix="/api/tool-snapshots",
    tags=["mcp-tool-snapshots"],
)


class ToolCountBand(BaseModel):
    band: str
    servers: int
    servers_pct: float


class TopServer(BaseModel):
    server_id: str
    tool_count: int


class ToolCountDistributionResponse(BaseModel):
    bands: list[ToolCountBand]
    total_servers: int
    top_servers: list[TopServer]


@router.get(
    "/tool-count-distribution",
    response_model=ToolCountDistributionResponse,
)
def get_tool_count_distribution(
    db: Session = Depends(get_session),
) -> ToolCountDistributionResponse:
    return ToolCountDistributionResponse(**tool_count_distribution(db))


def _self_test() -> Iterator[None]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    test_session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    db = test_session_factory()

    seeded_counts = {"server-one": 1, "server-seven": 7, "server-sixty": 60}
    snapshot_id = 1
    now = datetime.now(timezone.utc)

    try:
        for server_id, tool_count in seeded_counts.items():
            for tool_number in range(tool_count):
                db.add(
                    McpToolListSnapshot(
                        id=snapshot_id,
                        server_id=server_id,
                        read_date=now,
                        tool_name=f"{server_id}-tool-{tool_number}",
                        observed_at=now,
                    )
                )
                snapshot_id += 1
        db.commit()

        that_app = FastAPI()
        that_app.include_router(router)
        that_app.dependency_overrides[get_session] = lambda: db

        with TestClient(that_app) as client:
            response = client.get("/api/tool-snapshots/tool-count-distribution")

        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_servers"] == 3

        bands = {item["band"]: item["servers"] for item in payload["bands"]}
        assert bands["1-5"] == 1
        assert bands["6-20"] == 1
        assert bands["51-200"] == 1

        top_servers = payload["top_servers"]
        assert [item["server_id"] for item in top_servers] == [
            "server-sixty",
            "server-seven",
            "server-one",
        ]
        assert [item["tool_count"] for item in top_servers] == [60, 7, 1]
        assert all(
            left["tool_count"] >= right["tool_count"]
            for left, right in zip(top_servers, top_servers[1:])
        )
    finally:
        db.close()
        engine.dispose()

    print("PASS")


if __name__ == "__main__":
    _self_test()