"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_role_distribution

router = APIRouter(prefix="/api", tags=["users_role_distribution"])


class RoleStat(BaseModel):
    role: str
    count: int
    orgs: int


class OrgStat(BaseModel):
    org_id: str
    name: str
    total: int
    by_role: dict[str, int] = Field(default_factory=dict)


class RoleDistributionResponse(BaseModel):
    total: int
    roles: list[RoleStat]
    orgs: list[OrgStat]


@router.get(
    "/users/role-distribution",
    response_model=RoleDistributionResponse,
    summary="Distribution of user roles per organisation",
)
def role_distribution_endpoint(db: Session = Depends(get_session)) -> RoleDistributionResponse:
    data = get_role_distribution(db)
    return RoleDistributionResponse(**data)


# --------------------------------------------------------------------------- #
# Self‑test ----------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import datetime
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base  # declarative base used by the real models
    from app.models import Org, User

    # --------------------------------------------------------------------- #
    # Test session that uses an in‑memory SQLite database
    # --------------------------------------------------------------------- #
    def get_test_session() -> Session:
        engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=engine)
        TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        return TestSession()

    # --------------------------------------------------------------------- #
    # Seed the in‑memory DB
    # --------------------------------------------------------------------- #
    test_db = get_test_session()
    org1 = Org(id="org1", name="Org One", created_at=datetime.datetime.utcnow())
    org2 = Org(id="org2", name="Org Two", created_at=datetime.datetime.utcnow())
    test_db.add_all([org1, org2])
    test_db.flush()  # ensure orgs are persisted before users reference them

    users = [
        User(
            id=1,
            org_id=org1.id,
            email="admin@example.com",
            role="admin",
            password_hash="hash",
            created_at=datetime.datetime.utcnow(),
        ),
        User(
            id=2,
            org_id=org1.id,
            email="member@example.com",
            role="member",
            password_hash="hash",
            created_at=datetime.datetime.utcnow(),
        ),
        User(
            id=3,
            org_id=org2.id,
            email="viewer@example.com",
            role="viewer",
            password_hash="hash",
            created_at=datetime.datetime.utcnow(),
        ),
    ]
    test_db.add_all(users)
    test_db.commit()

    # --------------------------------------------------------------------- #
    # Build FastAPI app with dependency override
    # --------------------------------------------------------------------- #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = lambda: test_db

    client = TestClient(app)

    # --------------------------------------------------------------------- #
    # Execute request and validate contract
    # --------------------------------------------------------------------- #
    resp = client.get("/api/users/role-distribution")
    assert resp.status_code == 200, f"Unexpected status {resp.status_code}"
    payload = resp.json()

    # total must be present and equal sum of role counts
    total = payload["total"]
    role_counts_sum = sum(r["count"] for r in payload["roles"])
    assert total == role_counts_sum, "Total does not match sum of role counts"

    # there must be exactly three distinct roles
    assert len(payload["roles"]) == 3, "Expected three role entries"

    # each org entry must contain a by_role mapping
    for org_entry in payload["orgs"]:
        assert isinstance(org_entry.get("by_role"), dict), "org entry missing by_role dict"

    print("PASS")