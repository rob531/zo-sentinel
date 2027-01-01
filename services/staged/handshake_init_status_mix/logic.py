"""Data and computation layer for handshake initialization status mixes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading, McpServerRegistry


class StatusMixItem(BaseModel):
    init_status: Optional[int]
    tools_status: Optional[int]
    count: int


class RegistrySourceMixItem(BaseModel):
    registry_source: str
    count: int
    failure_count: int


class HandshakeInitStatusMixResponse(BaseModel):
    days: int
    generated_at: str
    total_readings: int
    distinct_servers: int
    status_mix: List[StatusMixItem]
    registry_source_mix: List[RegistrySourceMixItem]
    failure_rate: float


router = APIRouter(prefix="/api")
api_router = router


def _failure_condition():
    return or_(
        McpHandshakeReading.init_status.is_(None),
        McpHandshakeReading.init_status != 200,
        McpHandshakeReading.tools_status.is_(None),
        McpHandshakeReading.tools_status != 200,
    )


def _observed_since(days: int):
    return McpHandshakeReading.observed_at >= (
        datetime.now(timezone.utc) - timedelta(days=days)
    )


def handshake_init_status_mix(db: Session, days: int = 30) -> HandshakeInitStatusMixResponse:
    """Return handshake status and registry-source mixes for the requested window."""
    since = _observed_since(days)
    failure_condition = _failure_condition()

    status_rows = db.execute(
        select(
            McpHandshakeReading.init_status,
            McpHandshakeReading.tools_status,
            func.count(),
        )
        .where(since)
        .group_by(
            McpHandshakeReading.init_status,
            McpHandshakeReading.tools_status,
        )
        .order_by(
            McpHandshakeReading.init_status,
            McpHandshakeReading.tools_status,
        )
    ).all()

    registry_rows = db.execute(
        select(
            McpServerRegistry.registry_source,
            func.count(),
            func.coalesce(
                func.sum(case((failure_condition, 1), else_=0)),
                0,
            ),
        )
        .select_from(McpHandshakeReading)
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == McpHandshakeReading.server_id,
        )
        .where(since)
        .group_by(McpServerRegistry.registry_source)
        .order_by(McpServerRegistry.registry_source)
    ).all()

    totals = db.execute(
        select(
            func.count(),
            func.count(func.distinct(McpHandshakeReading.server_id)),
            func.coalesce(
                func.sum(case((failure_condition, 1), else_=0)),
                0,
            ),
        )
        .where(since)
    ).one()

    total_readings = int(totals[0] or 0)
    distinct_servers = int(totals[1] or 0)
    failure_count = int(totals[2] or 0)

    return HandshakeInitStatusMixResponse(
        days=days,
        generated_at=datetime.now(timezone.utc).isoformat(),
        total_readings=total_readings,
        distinct_servers=distinct_servers,
        status_mix=[
            StatusMixItem(
                init_status=init_status,
                tools_status=tools_status,
                count=int(count),
            )
            for init_status, tools_status, count in status_rows
        ],
        registry_source_mix=[
            RegistrySourceMixItem(
                registry_source=registry_source or "unknown",
                count=int(count),
                failure_count=int(source_failure_count),
            )
            for registry_source, count, source_failure_count in registry_rows
        ],
        failure_rate=(failure_count / total_readings) if total_readings else 0.0,
    )


@router.get(
    "/handshake/init-status-mix",
    response_model=HandshakeInitStatusMixResponse,
)
def get_handshake_init_status_mix(
    days: int = Query(30, ge=0),
    db: Session = Depends(get_session),
) -> HandshakeInitStatusMixResponse:
    return handshake_init_status_mix(db, days)


if __name__ == "__main__":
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
    McpServerRegistry.__table__.create(engine)
    McpHandshakeReading.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    local_db = session_factory()
    local_db.add_all(
        [
            McpServerRegistry(
                server_id="server-1",
                name="healthy",
                registry_source="source-a",
            ),
            McpServerRegistry(
                server_id="server-2",
                name="init-failure",
                registry_source="source-b",
            ),
            McpServerRegistry(
                server_id="server-3",
                name="tools-failure",
                registry_source="source-b",
            ),
            McpHandshakeReading(
                id=1,
                server_id="server-1",
                read_date=datetime.now(timezone.utc),
                init_status=200,
                tools_status=200,
                protocol_version="2024-11-05",
                source="source-a",
                observed_at=datetime.now(timezone.utc),
            ),
            McpHandshakeReading(
                id=2,
                server_id="server-2",
                read_date=datetime.now(timezone.utc),
                init_status=500,
                tools_status=200,
                protocol_version="2024-11-05",
                source="source-b",
                observed_at=datetime.now(timezone.utc),
            ),
            McpHandshakeReading(
                id=3,
                server_id="server-3",
                read_date=datetime.now(timezone.utc),
                init_status=200,
                tools_status=404,
                protocol_version="2024-11-05",
                source="source-b",
                observed_at=datetime.now(timezone.utc),
            ),
        ]
    )
    local_db.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: local_db

    response = TestClient(test_app).get("/api/handshake/init-status-mix")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["status_mix"]) == 3
    assert payload["failure_rate"] > 0
    assert payload["total_readings"] == 3

    local_db.close()
    print("PASS")