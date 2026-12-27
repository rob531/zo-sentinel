"""logic.py -- unauthenticated-access breakdown data and computation layer."""

from __future__ import annotations

from datetime import date, datetime
from typing import Dict, List

from fastapi import Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpUnauthAccess


class UnauthFlagCount(BaseModel):
    unauth_access: str
    count: int


class UnauthSourceCount(BaseModel):
    source: str
    count: int


class UnauthServer(BaseModel):
    server_id: str
    name: str | None
    url: str | None
    unauth_access: str
    source: str
    updated_at: str


class UnauthBreakdownResponse(BaseModel):
    total: int
    by_flag: List[UnauthFlagCount]
    by_source: List[UnauthSourceCount]
    servers: List[UnauthServer]
    generated_at: str


def _iso8601(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def build_unauth_breakdown(db: Session) -> Dict[str, object]:
    """Build the unauthenticated-access breakdown from the application tables."""
    flag_expression = func.coalesce(McpUnauthAccess.unauth_access, "")
    source_expression = func.coalesce(McpUnauthAccess.source, "")

    flag_rows = db.execute(
        select(flag_expression, func.count())
        .select_from(McpUnauthAccess)
        .group_by(flag_expression)
        .order_by(flag_expression)
    ).all()

    source_rows = db.execute(
        select(source_expression, func.count())
        .select_from(McpUnauthAccess)
        .group_by(source_expression)
        .order_by(source_expression)
    ).all()

    detail_rows = db.execute(
        select(
            func.coalesce(McpUnauthAccess.server_id, ""),
            func.coalesce(McpServerRegistry.name, ""),
            func.coalesce(McpUnauthAccess.url, ""),
            flag_expression,
            source_expression,
            McpUnauthAccess.updated_at,
        )
        .select_from(McpUnauthAccess)
        .outerjoin(
            McpServerRegistry,
            McpUnauthAccess.server_id == McpServerRegistry.server_id,
        )
        .order_by(McpUnauthAccess.updated_at.desc().nullslast())
        .limit(200)
    ).all()

    by_flag = [
        {"unauth_access": str(flag or ""), "count": int(count)}
        for flag, count in flag_rows
    ]
    by_source = [
        {"source": str(source or ""), "count": int(count)}
        for source, count in source_rows
    ]
    servers = [
        {
            "server_id": str(server_id or ""),
            "name": str(name) if name is not None else None,
            "url": str(url) if url is not None else None,
            "unauth_access": str(unauth_access or ""),
            "source": str(source or ""),
            "updated_at": _iso8601(updated_at),
        }
        for server_id, name, url, unauth_access, source, updated_at in detail_rows
    ]

    return {
        "total": sum(item["count"] for item in by_flag),
        "by_flag": by_flag,
        "by_source": by_source,
        "servers": servers,
        "generated_at": _iso8601(datetime.utcnow()),
    }


def get_unauth_breakdown(
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    """FastAPI dependency-backed endpoint computation."""
    return build_unauth_breakdown(db)


def create_app() -> FastAPI:
    """Create the service application without performing import-time work."""
    application = FastAPI()

    @application.get("/api/unauth/breakdown", response_model=UnauthBreakdownResponse)
    def unauth_breakdown(
        db: Session = Depends(get_session),
    ) -> Dict[str, object]:
        return build_unauth_breakdown(db)

    return application


if __name__ == "__main__":
    from datetime import datetime, timezone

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
                McpServerRegistry(server_id="server-1", name="Registry One"),
                McpServerRegistry(server_id="server-2", name="Registry Two"),
                McpUnauthAccess(
                    server_id="server-1",
                    url="https://one.example",
                    unauth_access="true",
                    source="probe",
                    updated_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
                ),
                McpUnauthAccess(
                    server_id="server-2",
                    url="https://two.example",
                    unauth_access="true",
                    source="probe",
                    updated_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
                ),
                McpUnauthAccess(
                    server_id="server-3",
                    url="https://three.example",
                    unauth_access="false",
                    source="scan",
                    updated_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                ),
            ]
        )
        session.commit()

        test_app = create_app()

        def override_get_session():
            yield session

        test_app.dependency_overrides[get_session] = override_get_session
        with TestClient(test_app) as client:
            response = client.get("/api/unauth/breakdown")
            assert response.status_code == 200
            payload = response.json()
            assert payload["total"] == 3
            assert any(
                item["unauth_access"] == "true" and item["count"] == 2
                for item in payload["by_flag"]
            )
            assert len(payload["servers"]) == 3

    print("PASS")