"""HTTP surface for the server identity class profile service."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity

from .logic import class_profile

router = APIRouter(prefix="/api", tags=["server-identity"])


class IdentityClassCount(BaseModel):
    identity_class: str
    count: int


class RuleCount(BaseModel):
    rule: str
    count: int


class LargestFamily(BaseModel):
    canonical_server_id: str
    member_count: int


class ClassProfileResponse(BaseModel):
    total_rows: int
    distinct_canonical: int
    canonical_self_count: int
    alias_count: int
    by_identity_class: list[IdentityClassCount]
    by_rule: list[RuleCount]
    largest_families: list[LargestFamily]


@router.get(
    "/server-identity/class-profile",
    response_model=ClassProfileResponse,
)
def get_class_profile(db: Session = Depends(get_session)) -> ClassProfileResponse:
    profile = class_profile(db)
    return ClassProfileResponse.parse_obj(profile)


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
    ServerIdentity.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                ServerIdentity(
                    server_id="pkg:canonical",
                    base_key="pkg",
                    identity_key="canonical",
                    identity_class="package",
                    canonical_server_id="pkg:canonical",
                    rule="pypi_name",
                ),
                ServerIdentity(
                    server_id="pkg:alias-a",
                    base_key="pkg",
                    identity_key="alias-a",
                    identity_class="package",
                    canonical_server_id="pkg:canonical",
                    rule="pypi_name",
                ),
                ServerIdentity(
                    server_id="pkg:alias-b",
                    base_key="pkg",
                    identity_key="alias-b",
                    identity_class="package",
                    canonical_server_id="pkg:canonical",
                    rule="pypi_name",
                ),
                ServerIdentity(
                    server_id="domain:one",
                    base_key="domain",
                    identity_key="one",
                    identity_class="domain",
                    canonical_server_id="domain:one",
                    rule="hostname",
                ),
                ServerIdentity(
                    server_id="domain:two",
                    base_key="domain",
                    identity_key="two",
                    identity_class="domain",
                    canonical_server_id="domain:two",
                    rule="hostname",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/server-identity/class-profile")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 5
    assert payload["distinct_canonical"] == 3
    assert any(
        item["identity_class"] == "package" and item["count"] == 3
        for item in payload["by_identity_class"]
    )

    print("PASS")