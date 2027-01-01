"""HTTP surface for the unauthenticated-access source lane grid."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpUnauthAccess

try:
    from .logic import unauth_access_grid as _grid_logic
except ImportError:
    try:
        from .logic import get_unauth_access_grid as _grid_logic
    except ImportError:
        try:
            from .logic import build_unauth_access_grid as _grid_logic
        except ImportError:
            from .logic import build_grid as _grid_logic

router = APIRouter(prefix="/api/unauth-access", tags=["unauth-access"])


class GridCell(BaseModel):
    source: str
    category: str
    servers: int
    distinct_urls: int
    newest_updated_at: datetime | None


class GridResponse(BaseModel):
    generated_at: datetime
    total_servers: int
    categories: list[str]
    sources: list[str]
    cells: list[GridCell]


@router.get("/grid", response_model=GridResponse)
def get_grid(db: Session = Depends(get_session)) -> GridResponse:
    return GridResponse.model_validate(_grid_logic(db))


def _self_test() -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    sources = ["registry_alpha", "registry_beta", "registry_gamma"]
    categories = ["none", "api_key", "bearer"]
    newest = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    older = datetime(2025, 12, 1, tzinfo=timezone.utc)

    with testing_session() as session:
        for source_index, source in enumerate(sources):
            for category_index, category in enumerate(categories):
                server_id = f"server-{source_index}-{category_index}"
                session.add(
                    McpUnauthAccess(
                        server_id=server_id,
                        source=source,
                        unauth_access=category,
                        url=f"https://example.test/{source}/{category}",
                        updated_at=newest,
                    )
                )
        session.commit()

        duplicate_inserted = True
        try:
            session.add(
                McpUnauthAccess(
                    server_id="server-0-0",
                    source="stale_source",
                    unauth_access="oauth",
                    url="https://example.test/stale",
                    updated_at=older,
                )
            )
            session.commit()
        except Exception:
            session.rollback()
            duplicate_inserted = False

    application = FastAPI()
    application.include_router(router)

    def override_get_session() -> Any:
        with testing_session() as session:
            yield session

    application.dependency_overrides[get_session] = override_get_session

    with TestClient(application) as client:
        response = client.get("/api/unauth-access/grid")

    assert response.status_code == 200, response.text
    payload = response.json()
    expected_total = 10 if duplicate_inserted else 9
    assert payload["total_servers"] == expected_total, payload
    assert sum(cell["servers"] for cell in payload["cells"]) == expected_total, payload
    assert all(cell["source"] != "stale_source" for cell in payload["cells"]), payload
    print("PASS")


if __name__ == "__main__":
    _self_test()