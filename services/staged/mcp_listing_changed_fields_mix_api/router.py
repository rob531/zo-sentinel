"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterator

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpListingHistory

from .logic import changed_fields_mix

router = APIRouter(prefix="/api", tags=["mcp-listing"])


class ChangedFieldsToken(BaseModel):
    token: str
    count: int
    pct: float


class ChangedFieldsMixResponse(BaseModel):
    days: int
    lane: str | None
    total_rows: int
    tokens: list[ChangedFieldsToken]
    unchanged: int


@router.get(
    "/listing/changed-fields-mix",
    response_model=ChangedFieldsMixResponse,
)
def get_changed_fields_mix(
    days: int = Query(default=30, ge=1),
    lane: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> ChangedFieldsMixResponse:
    result = changed_fields_mix(db, days=days, lane=lane)
    return ChangedFieldsMixResponse(**result)


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as db:
        db.add_all(
            [
                McpListingHistory(
                    id=1,
                    server_id="server-1",
                    listing_sha256="sha-1",
                    name="Example",
                    registry_source="test",
                    url="https://example.test",
                    description="Example listing",
                    changed_fields="description,url",
                    lane="primary",
                    observed_at=datetime.utcnow(),
                ),
                McpListingHistory(
                    id=2,
                    server_id="server-2",
                    listing_sha256="sha-2",
                    name="Example 2",
                    registry_source="test",
                    url="https://example.test/2",
                    description=None,
                    changed_fields="name",
                    lane="primary",
                    observed_at=datetime.utcnow(),
                ),
                McpListingHistory(
                    id=3,
                    server_id="server-3",
                    listing_sha256="sha-3",
                    name="Example 3",
                    registry_source="test",
                    url="https://example.test/3",
                    description=None,
                    changed_fields=None,
                    lane="primary",
                    observed_at=datetime.utcnow(),
                ),
            ]
        )
        db.commit()

    def override_get_session() -> Iterator[Session]:
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/listing/changed-fields-mix")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total_rows"] == 3, payload
    assert payload["unchanged"] == 1, payload
    token_counts = {item["token"]: item["count"] for item in payload["tokens"]}
    assert token_counts.get("description") == 1, payload
    assert token_counts.get("url") == 1, payload
    print("PASS")