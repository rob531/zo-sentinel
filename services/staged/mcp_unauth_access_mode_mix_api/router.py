"""HTTP surface for unauthenticated-access mode distribution."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import unauth_access_mode_mix

router = APIRouter(prefix="/api/unauth-access", tags=["mcp-unauth-access"])


class ModeCount(BaseModel):
    mode: str
    count: int


class SourceModeMix(BaseModel):
    source: str
    total: int
    modes: list[ModeCount]


class ModeMixResponse(BaseModel):
    total_rows: int
    distinct_servers: int
    by_source: list[SourceModeMix]


@router.get("/mode-mix", response_model=ModeMixResponse)
def get_mode_mix(db: Session = Depends(get_session)) -> ModeMixResponse:
    return ModeMixResponse(**unauth_access_mode_mix(db))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpUnauthAccess

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(test_engine)
    test_session_factory = sessionmaker(bind=test_engine)
    test_db = test_session_factory()

    test_db.add_all(
        [
            McpUnauthAccess(server_id="server-1", source="registry", unauth_access="none"),
            McpUnauthAccess(server_id="server-2", source="registry", unauth_access="optional"),
            McpUnauthAccess(server_id="server-3", source="registry", unauth_access="required"),
            McpUnauthAccess(server_id="server-4", source="scan", unauth_access="none"),
            McpUnauthAccess(server_id="server-5", source="scan", unauth_access="optional"),
        ]
    )
    test_db.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: test_db

    response = TestClient(test_app).get("/api/unauth-access/mode-mix")
    response.raise_for_status()
    payload = response.json()

    assert payload["total_rows"] == 5
    assert payload["distinct_servers"] == 5
    for source in payload["by_source"]:
        assert source["total"] == sum(mode["count"] for mode in source["modes"])

    print("PASS")