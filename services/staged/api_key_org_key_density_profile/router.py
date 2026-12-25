from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey, Org

try:
    from .logic import org_key_density_profile as _org_key_density_profile
except ImportError:
    from .logic import api_key_org_key_density_profile as _org_key_density_profile

router = APIRouter(prefix="/api", tags=["api-keys"])


class OrgKeyDensity(BaseModel):
    org_id: Any
    name: str
    key_count: int
    unlabeled_count: int


class OrgKeyDensityResponse(BaseModel):
    orgs: list[OrgKeyDensity]
    total_keys: int
    label_bands: dict[str, int]


@router.get("/api-keys/org-density", response_model=OrgKeyDensityResponse)
def get_org_key_density(db: Session = Depends(get_session)) -> OrgKeyDensityResponse:
    profile = _org_key_density_profile(db)
    if isinstance(profile, dict):
        return OrgKeyDensityResponse(**profile)
    orgs, total_keys, label_bands = profile
    return OrgKeyDensityResponse(
        orgs=[OrgKeyDensity(**org) for org in orgs],
        total_keys=total_keys,
        label_bands=label_bands,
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
    Org.__table__.create(test_engine)
    ApiKey.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    test_session = TestSession()
    test_session.add_all(
        [
            Org(id="org-1", name="Alpha"),
            Org(id="org-2", name="Beta"),
            Org(id="org-3", name="Gamma"),
            ApiKey(
                id="key-1",
                org_id="org-1",
                key_hash="hash-1",
                label="short",
            ),
            ApiKey(
                id="key-2",
                org_id="org-1",
                key_hash="hash-2",
                label="",
            ),
            ApiKey(
                id="key-3",
                org_id="org-2",
                key_hash="hash-3",
                label="a label longer than twenty characters",
            ),
            ApiKey(
                id="key-4",
                org_id="org-3",
                key_hash="hash-4",
                label="short",
            ),
        ]
    )
    test_session.commit()

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/api-keys/org-density")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total_keys"] == 4
        assert {
            org["org_id"]: (org["key_count"], org["unlabeled_count"])
            for org in body["orgs"]
        } == {
            "org-1": (2, 1),
            "org-2": (1, 0),
            "org-3": (1, 0),
        }
        assert sum(org["unlabeled_count"] for org in body["orgs"]) == 1
        assert "key_hash" not in response.text

    print("PASS")