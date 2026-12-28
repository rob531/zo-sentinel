"""HTTP surface for registry seen-staleness reporting."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

try:
    from .logic import get_seen_staleness as _get_seen_staleness
except ImportError:
    from .logic import seen_staleness as _get_seen_staleness


router = APIRouter(prefix="/api/registry", tags=["registry"])


class StalenessBucket(BaseModel):
    bucket: str
    servers: int


class SeenStalenessResponse(BaseModel):
    last_seen: list[StalenessBucket]
    last_assessed: list[StalenessBucket]
    never_assessed: int


@router.get("/seen-staleness", response_model=SeenStalenessResponse)
def get_seen_staleness(db: Session = Depends(get_session)) -> SeenStalenessResponse:
    result = _get_seen_staleness(db)
    return SeenStalenessResponse(**result)


def _self_test() -> None:
    from datetime import datetime, timedelta, timezone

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
    session_factory = sessionmaker(bind=engine)

    now = datetime.now(timezone.utc)
    with session_factory() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="self-test-1",
                    name="self-test-1",
                    url="http://self-test-1",
                    last_seen=now - timedelta(days=1),
                    last_assessed=now - timedelta(days=2),
                ),
                McpServerRegistry(
                    server_id="self-test-2",
                    name="self-test-2",
                    url="http://self-test-2",
                    last_seen=now - timedelta(days=10),
                    last_assessed=now - timedelta(days=40),
                ),
                McpServerRegistry(
                    server_id="self-test-3",
                    name="self-test-3",
                    url="http://self-test-3",
                    last_seen=now - timedelta(days=120),
                    last_assessed=None,
                ),
            ]
        )
        session.commit()

    application = FastAPI()
    application.include_router(router)

    def override_get_session():
        with session_factory() as session:
            yield session

    application.dependency_overrides[get_session] = override_get_session

    with TestClient(application) as client:
        response = client.get("/api/registry/seen-staleness")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["never_assessed"] == 1, payload
        assert sum(item["servers"] for item in payload["last_seen"]) == 3, payload
        assert sum(item["servers"] for item in payload["last_assessed"]) == 2, payload

    print("PASS")


if __name__ == "__main__":
    _self_test()