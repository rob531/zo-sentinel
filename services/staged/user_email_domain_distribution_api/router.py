"""HTTP surface for the user email-domain distribution service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Org, User

try:
    from .logic import email_domain_distribution
except ImportError:
    from .logic import get_email_domain_distribution as email_domain_distribution

router = APIRouter(prefix="/api", tags=["users"])


class DomainCount(BaseModel):
    domain: str
    user_count: int


class RoleCount(BaseModel):
    role: str
    count: int


class EmailDomainDistributionResponse(BaseModel):
    total_users: int
    distinct_domains: int
    domains: list[DomainCount]
    roles: list[RoleCount]


@router.get(
    "/users/email-domain-distribution",
    response_model=EmailDomainDistributionResponse,
)
def get_email_domain_distribution(
    db: Session = Depends(get_session),
) -> EmailDomainDistributionResponse:
    result = email_domain_distribution(db)
    return EmailDomainDistributionResponse(**result)


def _self_test() -> None:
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
    User.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    db = TestingSession()
    org = Org(id="org-test", name="Example Organization")
    db.add(org)
    db.flush()
    db.add_all(
        [
            User(
                id="user-1",
                email="first@example.com",
                org_id=org.id,
                password_hash="test",
                role="member",
            ),
            User(
                id="user-2",
                email="second@example.com",
                org_id=org.id,
                password_hash="test",
                role="admin",
            ),
            User(
                id="user-3",
                email="person@acme.io",
                org_id=org.id,
                password_hash="test",
                role="member",
            ),
        ]
    )
    db.commit()

    def override_get_session():
        yield db

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    try:
        response = TestClient(that_app).get(
            "/api/users/email-domain-distribution"
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_users"] == 3, payload
        assert payload["distinct_domains"] == 2, payload
        assert any(
            row["domain"] == "example.com" and row["user_count"] == 2
            for row in payload["domains"]
        ), payload
    finally:
        db.close()
        engine.dispose()

    print("PASS")


if __name__ == "__main__":
    _self_test()