"""HTTP surface for the API-key-by-organization service."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey, Org

try:
    from .logic import api_keys_by_org
except ImportError:
    from .logic import get_api_keys_by_org as api_keys_by_org

router = APIRouter(prefix="/api", tags=["api-keys"])


class OrgApiKeyMetrics(BaseModel):
    org_id: str
    org_name: str | None
    key_count: int
    oldest_created_at: datetime | None
    newest_created_at: datetime | None


class ApiKeysByOrgResponse(BaseModel):
    generated_at: datetime
    total_keys: int
    org_count: int
    by_org: list[OrgApiKeyMetrics]


@router.get("/api-keys/by-org", response_model=ApiKeysByOrgResponse)
def get_api_keys_by_org(
    db: Session = Depends(get_session),
) -> ApiKeysByOrgResponse:
    result = api_keys_by_org(db)

    if isinstance(result, dict):
        payload = dict(result)
        rows = payload.get("by_org", [])
    else:
        payload = {}
        rows = result

    by_org = [OrgApiKeyMetrics.model_validate(row) for row in rows]
    total_keys = int(payload.get("total_keys", sum(row.key_count for row in by_org)))
    org_count = int(payload.get("org_count", len(by_org)))
    generated_at = payload.get("generated_at") or datetime.now(timezone.utc)

    return ApiKeysByOrgResponse(
        generated_at=generated_at,
        total_keys=total_keys,
        org_count=org_count,
        by_org=by_org,
    )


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
    ApiKey.metadata.create_all(test_engine)
    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestingSession() as session:
        session.add_all(
            [
                Org(id="org-1", name="First Org", created_at=datetime.now(timezone.utc)),
                Org(id="org-2", name="Second Org", created_at=datetime.now(timezone.utc)),
            ]
        )
        session.add_all(
            [
                ApiKey(
                    id="key-1",
                    org_id="org-1",
                    key_hash="hash-value-1",
                    label="Key 1",
                    created_at=datetime.now(timezone.utc),
                ),
                ApiKey(
                    id="key-2",
                    org_id="org-1",
                    key_hash="hash-value-2",
                    label="Key 2",
                    created_at=datetime.now(timezone.utc),
                ),
                ApiKey(
                    id="key-3",
                    org_id="org-2",
                    key_hash="hash-value-3",
                    label="Key 3",
                    created_at=datetime.now(timezone.utc),
                ),
                ApiKey(
                    id="key-4",
                    org_id="org-2",
                    key_hash="hash-value-4",
                    label="Key 4",
                    created_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    def override_get_session() -> Any:
        with TestingSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/api-keys/by-org")
    assert response.status_code == 200
    body = response.json()
    assert body["total_keys"] == 4
    assert len(body["by_org"]) == 2
    assert "key_hash" not in response.text
    assert all(
        hash_value not in response.text
        for hash_value in ("hash-value-1", "hash-value-2", "hash-value-3", "hash-value-4")
    )
    print("PASS")