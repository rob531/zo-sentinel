"""Data and API logic for organisation registry coverage."""
from __future__ import annotations

from typing import Dict, Iterator

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey, McpServerRegistry, Org, User


class RegistryCoverageOrg(BaseModel):
    org_id: str
    org_name: str
    created_at: str | None
    user_count: int
    api_key_count: int
    assayed_servers: int
    unassayed_servers: int
    risk_tier_mix: Dict[str, int]


class RegistryCoverageResponse(BaseModel):
    total: int
    limit: int
    offset: int
    orgs: list[RegistryCoverageOrg]


router = APIRouter(prefix="/api", tags=["org-account-registry-coverage"])


def get_registry_coverage(
    db: Session,
    limit: int = 50,
    offset: int = 0,
) -> RegistryCoverageResponse:
    """Return registry coverage and account counts for each organisation."""
    total = int(db.execute(select(func.count()).select_from(Org)).scalar_one())

    registry_totals = db.execute(
        select(
            func.coalesce(
                func.sum(
                    case(
                        (McpServerRegistry.last_assessed.is_not(None), 1),
                        else_=0,
                    )
                ),
                0,
            ).label("assayed_servers"),
            func.coalesce(
                func.sum(
                    case(
                        (McpServerRegistry.last_assessed.is_(None), 1),
                        else_=0,
                    )
                ),
                0,
            ).label("unassayed_servers"),
        )
        .select_from(McpServerRegistry)
        .where(McpServerRegistry.server_id != "")
    ).one()

    assayed_servers = int(registry_totals.assayed_servers)
    unassayed_servers = int(registry_totals.unassayed_servers)

    tier_rows = db.execute(
        select(McpServerRegistry.risk_tier, func.count())
        .where(McpServerRegistry.server_id != "")
        .group_by(McpServerRegistry.risk_tier)
    ).all()
    risk_tier_mix: Dict[str, int] = {}
    for tier, count in tier_rows:
        key = (tier or "UNKNOWN").upper()
        risk_tier_mix[key] = risk_tier_mix.get(key, 0) + int(count)

    user_counts = dict(
        db.execute(
            select(User.org_id, func.count(User.id)).group_by(User.org_id)
        ).all()
    )
    api_key_counts = dict(
        db.execute(
            select(ApiKey.org_id, func.count(ApiKey.id)).group_by(ApiKey.org_id)
        ).all()
    )

    organisations = db.execute(
        select(Org)
        .order_by(Org.id)
        .offset(offset)
        .limit(limit)
    ).scalars().all()

    rows = []
    for org in organisations:
        created_at = (
            org.created_at.isoformat()
            if org.created_at is not None
            else None
        )
        rows.append(
            RegistryCoverageOrg(
                org_id=str(org.id),
                org_name=org.name,
                created_at=created_at,
                user_count=int(user_counts.get(org.id, 0)),
                api_key_count=int(api_key_counts.get(org.id, 0)),
                assayed_servers=assayed_servers,
                unassayed_servers=unassayed_servers,
                risk_tier_mix=dict(risk_tier_mix),
            )
        )

    return RegistryCoverageResponse(
        total=total,
        limit=limit,
        offset=offset,
        orgs=rows,
    )


@router.get("/orgs/registry-coverage", response_model=RegistryCoverageResponse)
def registry_coverage_endpoint(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_session),
) -> RegistryCoverageResponse:
    return get_registry_coverage(db=db, limit=limit, offset=offset)


if __name__ == "__main__":
    from datetime import datetime, timezone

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
    Org.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    with testing_session() as db:
        db.add_all(
            [
                Org(id="org-1", name="Organisation One"),
                Org(id="org-2", name="Organisation Two"),
                McpServerRegistry(
                    server_id="server-1",
                    name="Assayed server",
                    last_assessed=datetime.now(timezone.utc),
                    verdict="approved",
                    risk_tier="HIGH",
                ),
                McpServerRegistry(
                    server_id="server-2",
                    name="Unassayed server",
                    last_assessed=None,
                    risk_tier="MEDIUM",
                ),
                McpServerRegistry(
                    server_id="",
                    name="Placeholder registry row",
                    last_assessed=None,
                ),
                User(
                    id="user-1",
                    email="user@example.test",
                    password_hash="test-password-hash",
                    org_id="org-1",
                    role="member",
                ),
                ApiKey(
                    id="api-key-1",
                    key_hash="test-key-hash",
                    label="Test key",
                    org_id="org-1",
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_session() -> Iterator[Session]:
        with testing_session() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_session

    with TestClient(test_app) as client:
        response = client.get(
            "/api/orgs/registry-coverage",
            params={"limit": 50, "offset": 0},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 2
        assert payload["limit"] == 50
        assert payload["offset"] == 0
        assert payload["orgs"][0]["assayed_servers"] == 1
        assert payload["orgs"][0]["unassayed_servers"] == 1
        assert payload["orgs"][0]["user_count"] == 1
        assert payload["orgs"][0]["api_key_count"] == 1
        assert payload["orgs"][0]["risk_tier_mix"]["HIGH"] == 1

    print("PASS")