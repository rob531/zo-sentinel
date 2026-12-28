"""HTTP surface for unauthenticated-access registry risk joins."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpUnauthAccess

try:
    from .logic import get_unauth_access_risk_join
except ImportError:
    get_unauth_access_risk_join = None

router = APIRouter(prefix="/api", tags=["unauth-access-risk"])


class RiskTierCount(BaseModel):
    risk_tier: str | None
    count: int


class UnauthAccessCount(BaseModel):
    unauth_access: str
    count: int


class UnauthRiskRow(BaseModel):
    server_id: str
    name: str | None
    risk_tier: str | None
    unauth_access: str
    source: str | None
    updated_at: str


class UnauthAccessRiskResponse(BaseModel):
    source: str | None
    total_servers: int
    by_risk_tier: list[RiskTierCount]
    by_unauth_access: list[UnauthAccessCount]
    rows: list[UnauthRiskRow]


def _iso8601(value: Any) -> str:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if value is None:
        return ""
    return str(value)


def _load_rows(db: Session, source: str | None) -> list[UnauthRiskRow]:
    query = (
        select(
            McpUnauthAccess.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
            McpUnauthAccess.unauth_access,
            McpUnauthAccess.source,
            McpUnauthAccess.updated_at,
        )
        .select_from(McpUnauthAccess)
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == McpUnauthAccess.server_id,
        )
        .order_by(McpUnauthAccess.server_id)
    )
    if source is not None:
        query = query.where(McpUnauthAccess.source == source)

    result: list[UnauthRiskRow] = []
    for server_id, name, risk_tier, unauth_access, row_source, updated_at in db.execute(query):
        result.append(
            UnauthRiskRow(
                server_id=str(server_id),
                name=name,
                risk_tier=risk_tier,
                unauth_access="" if unauth_access is None else str(unauth_access),
                source=row_source,
                updated_at=_iso8601(updated_at),
            )
        )
    return result


@router.get("/registry/unauth-risk", response_model=UnauthAccessRiskResponse)
def get_unauth_risk(
    source: str | None = None,
    db: Session = Depends(get_session),
) -> UnauthAccessRiskResponse:
    rows = _load_rows(db, source)

    risk_counts: dict[str | None, int] = {}
    unauth_counts: dict[str, int] = {}
    for row in rows:
        risk_counts[row.risk_tier] = risk_counts.get(row.risk_tier, 0) + 1
        unauth_counts[row.unauth_access] = unauth_counts.get(row.unauth_access, 0) + 1

    by_risk_tier = [
        RiskTierCount(risk_tier=risk_tier, count=count)
        for risk_tier, count in sorted(
            risk_counts.items(), key=lambda item: (item[0] is not None, item[0] or "")
        )
    ]
    by_unauth_access = [
        UnauthAccessCount(unauth_access=unauth_access, count=count)
        for unauth_access, count in sorted(unauth_counts.items())
    ]

    return UnauthAccessRiskResponse(
        source=source,
        total_servers=len(rows),
        by_risk_tier=by_risk_tier,
        by_unauth_access=by_unauth_access,
        rows=rows,
    )


if __name__ == "__main__":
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
    McpUnauthAccess.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    with TestingSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="server-1",
                    name="Server One",
                    risk_tier="high",
                    registry_source="registry",
                ),
                McpServerRegistry(
                    server_id="server-2",
                    name="Server Two",
                    risk_tier="low",
                    registry_source="registry",
                ),
                McpUnauthAccess(
                    server_id="server-1",
                    url="http://server-1",
                    unauth_access="allowed",
                    source="probe",
                ),
                McpUnauthAccess(
                    server_id="server-2",
                    url="http://server-2",
                    unauth_access="denied",
                    source="probe",
                ),
                McpUnauthAccess(
                    server_id="server-3",
                    url="http://server-3",
                    unauth_access="allowed",
                    source="probe",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: TestingSession()

    with TestClient(test_app) as client:
        response = client.get("/api/registry/unauth-risk", params={"source": "probe"})
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_servers"] == 3
        assert sum(item["count"] for item in payload["by_unauth_access"]) == 3
        assert any(
            row["server_id"] == "server-3" and row["risk_tier"] is None
            for row in payload["rows"]
        )

    print("PASS")