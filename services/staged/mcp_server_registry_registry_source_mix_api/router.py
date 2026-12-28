"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for mounting by the service spine. The route delegates to
`logic.py` and uses the application's real database session.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import compute_source_mix

router = APIRouter(prefix="/api/registry", tags=["registry"])


class SourceBucket(BaseModel):
    registry_source: str
    server_count: int
    pct: float


class SourceMixResponse(BaseModel):
    total: int
    sources: list[SourceBucket]
    unknown_count: int


@router.get("/source-mix", response_model=SourceMixResponse)
def get_source_mix(db: Session = Depends(get_session)) -> SourceMixResponse:
    result = compute_source_mix(db)
    return SourceMixResponse(**result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as db:
        db.add(McpServerRegistry(server_id="npm-server", registry_source="npm"))
        db.add(McpServerRegistry(server_id="pypi-server", registry_source="pypi"))
        db.add(McpServerRegistry(server_id="unknown-server", registry_source=None))
        db.commit()

        test_app = FastAPI()
        test_app.include_router(router)

        def override_get_session():
            yield db

        test_app.dependency_overrides[get_session] = override_get_session
        client = TestClient(test_app)
        response = client.get("/api/registry/source-mix")
        payload = response.json()

        assert response.status_code == 200
        assert payload["total"] == 3
        assert payload["unknown_count"] == 1
        assert any(
            source["registry_source"] == "npm" and source["server_count"] == 1
            for source in payload["sources"]
        )

    print("PASS")