"""Logic for the vulnerability ecosystem/package advisory ranking service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


class EcosystemTopRow(BaseModel):
    ecosystem: str | None
    package: str | None
    advisory_count: int
    critical_count: int
    high_count: int
    latest_published_at: str | None
    distinct_aliases: int


class EcosystemTopResponse(BaseModel):
    limit: int
    rows: list[EcosystemTopRow]


def _published_at_iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime,)):
        return value.isoformat()
    return str(value)


def get_ecosystem_top(
    db: Session,
    limit: int = 25,
    feed: str | None = None,
) -> list[dict[str, Any]]:
    """Return the most common ecosystem/package advisory groups."""
    limit = max(1, min(int(limit), 200))

    alias_count = case(
        (
            func.json_typeof(VulnAdvisory.aliases) == "array",
            func.json_array_length(VulnAdvisory.aliases),
        ),
        else_=0,
    )

    query = (
        select(
            VulnAdvisory.ecosystem.label("ecosystem"),
            VulnAdvisory.package.label("package"),
            func.count().label("advisory_count"),
            func.count()
            .filter(VulnAdvisory.severity == "critical")
            .label("critical_count"),
            func.count()
            .filter(VulnAdvisory.severity == "high")
            .label("high_count"),
            func.max(VulnAdvisory.published_at).label("latest_published_at"),
            func.coalesce(func.sum(alias_count), 0).label("distinct_aliases"),
        )
        .where(VulnAdvisory.feed == feed)
        if feed is not None
        else select(
            VulnAdvisory.ecosystem.label("ecosystem"),
            VulnAdvisory.package.label("package"),
            func.count().label("advisory_count"),
            func.count()
            .filter(VulnAdvisory.severity == "critical")
            .label("critical_count"),
            func.count()
            .filter(VulnAdvisory.severity == "high")
            .label("high_count"),
            func.max(VulnAdvisory.published_at).label("latest_published_at"),
            func.coalesce(func.sum(alias_count), 0).label("distinct_aliases"),
        )
    )

    query = (
        query.group_by(VulnAdvisory.ecosystem, VulnAdvisory.package)
        .order_by(
            func.count().desc(),
            VulnAdvisory.ecosystem.asc(),
            VulnAdvisory.package.asc(),
        )
        .limit(limit)
    )

    rows = []
    for row in db.execute(query).all():
        rows.append(
            {
                "ecosystem": row.ecosystem,
                "package": row.package,
                "advisory_count": int(row.advisory_count),
                "critical_count": int(row.critical_count),
                "high_count": int(row.high_count),
                "latest_published_at": _published_at_iso(row.latest_published_at),
                "distinct_aliases": int(row.distinct_aliases or 0),
            }
        )
    return rows


router = APIRouter(prefix="/api")


@router.get("/vuln/ecosystem-top", response_model=EcosystemTopResponse)
def ecosystem_top(
    limit: int = Query(default=25, ge=1, le=200),
    feed: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> EcosystemTopResponse:
    bounded_limit = max(1, min(int(limit), 200))
    return EcosystemTopResponse(
        limit=bounded_limit,
        rows=get_ecosystem_top(db, limit=bounded_limit, feed=feed),
    )


if __name__ == "__main__":
    import json
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import Session, sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _register_json_typeof(dbapi_connection, _connection_record):
        def json_typeof(value):
            if value is None:
                return None
            try:
                parsed = json.loads(value)
            except (TypeError, ValueError):
                return None
            if isinstance(parsed, list):
                return "array"
            if isinstance(parsed, dict):
                return "object"
            return "string"

        dbapi_connection.create_function("json_typeof", 1, json_typeof)

    VulnAdvisory.__table__.create(engine)
    TestingSessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with TestingSessionLocal() as session:
        session.add_all(
            [
                VulnAdvisory(
                    id=1,
                    feed="osv",
                    source_url="https://example.test/1",
                    severity="critical",
                    ecosystem="npm",
                    package="agent-protocol-server",
                    published_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                    fetched_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                    aliases=["CVE-2025-0001", "GHSA-test"],
                ),
                VulnAdvisory(
                    id=2,
                    feed="osv",
                    source_url="https://example.test/2",
                    severity="high",
                    ecosystem="npm",
                    package="agent-protocol-server",
                    published_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                    fetched_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                    aliases=["CVE-2025-0002"],
                ),
                VulnAdvisory(
                    id=3,
                    feed="osv",
                    source_url="https://example.test/3",
                    severity="medium",
                    ecosystem=None,
                    package="agent-protocol-server",
                    published_at=datetime(2025, 1, 3, tzinfo=timezone.utc),
                    fetched_at=datetime(2025, 1, 3, tzinfo=timezone.utc),
                    aliases=[],
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get("/api/vuln/ecosystem-top")

    assert response.status_code == 200
    body = response.json()
    assert len(body["rows"]) == 2
    npm_group = next(row for row in body["rows"] if row["ecosystem"] == "npm")
    assert npm_group["advisory_count"] == 2
    assert npm_group["critical_count"] == 1
    assert any(row["ecosystem"] is None for row in body["rows"])
    assert all(
        {"ecosystem", "package", "advisory_count"}.issubset(row)
        for row in body["rows"]
    )
    print("PASS")