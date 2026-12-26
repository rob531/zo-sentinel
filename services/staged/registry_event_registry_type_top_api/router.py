"""HTTP surface for registry publication event summaries."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent

try:
    from .logic import registry_event_registry_type_top
except ImportError:
    from .logic import registry_event_registry_type_summary as registry_event_registry_type_top


router = APIRouter(prefix="/api", tags=["registry-events"])


class RegistryNameSummary(BaseModel):
    registry_name: str
    event_count: int


class RegistryTypeSummary(BaseModel):
    registry_type: str | None
    event_count: int
    server_count: int
    last_published_at: datetime | None
    registries: list[RegistryNameSummary] = []


class RegistryEventRegistryTypeResponse(BaseModel):
    limit: int
    count: int
    registry_types: list[RegistryTypeSummary] = []


def _as_payload(result: Any) -> tuple[int, list[dict[str, Any]]]:
    if isinstance(result, dict):
        rows = result.get("registry_types", [])
        return int(result.get("count", len(rows))), list(rows)
    if isinstance(result, tuple) and len(result) == 2:
        count, rows = result
        return int(count), list(rows)
    return len(result), list(result)


@router.get(
    "/registry/events/registry-type",
    response_model=RegistryEventRegistryTypeResponse,
)
def get_registry_event_registry_type(
    limit: int = Query(15, ge=1, le=50),
    db: Session = Depends(get_session),
) -> RegistryEventRegistryTypeResponse:
    result = registry_event_registry_type_top(db, limit)
    count, rows = _as_payload(result)
    return RegistryEventRegistryTypeResponse(
        limit=limit,
        count=count,
        registry_types=rows,
    )


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as session:
        session.add_all(
            [
                McpRegistryEvent(
                    id=1,
                    registry_name="registry-alpha",
                    registry_type="npm",
                    server_id="server-1",
                    version="1.0.0",
                    observed_at=datetime(2025, 1, 1, 12, 0, 0),
                    published_at=datetime(2025, 1, 1, 11, 0, 0),
                ),
                McpRegistryEvent(
                    id=2,
                    registry_name="registry-alpha",
                    registry_type="npm",
                    server_id="server-2",
                    version="1.0.1",
                    observed_at=datetime(2025, 1, 2, 12, 0, 0),
                    published_at=datetime(2025, 1, 2, 11, 0, 0),
                ),
                McpRegistryEvent(
                    id=3,
                    registry_name="registry-alpha",
                    registry_type="npm",
                    server_id="server-1",
                    version="1.0.2",
                    observed_at=datetime(2025, 1, 3, 12, 0, 0),
                    published_at=datetime(2025, 1, 3, 11, 0, 0),
                ),
                McpRegistryEvent(
                    id=4,
                    registry_name="registry-beta",
                    registry_type="pypi",
                    server_id="server-3",
                    version="2.0.0",
                    observed_at=datetime(2025, 1, 4, 12, 0, 0),
                    published_at=datetime(2025, 1, 4, 11, 0, 0),
                ),
            ]
        )
        session.commit()

        response = get_registry_event_registry_type(limit=15, db=session)
        assert response.count == 2
        assert any(
            item.registry_type == "npm" and item.event_count == 3
            for item in response.registry_types
        )
        npm = next(item for item in response.registry_types if item.registry_type == "npm")
        assert npm.server_count == 2

    print("PASS")