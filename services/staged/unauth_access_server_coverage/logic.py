"""logic.py -- unauthenticated-access coverage service.

Reads the real application models through the application database session and
exposes the coverage endpoint on /api/unauth-access/coverage.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, Iterable, List, Optional, Set

from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import Base, get_session
from app.models import McpServerRegistry, McpUnauthAccess


class FlagBreakdown(BaseModel):
    unauth_access: str
    records: int
    servers: int


class SourceBreakdown(BaseModel):
    source: str
    servers: int


class CoverageResponse(BaseModel):
    servers_total: int
    servers_with_record: int
    coverage_ratio: float
    by_flag: List[FlagBreakdown]
    by_source: List[SourceBreakdown]
    stale_records: int


app = FastAPI(title="Unauthenticated Access Coverage")


def _normalise_flag(value: object) -> str:
    """Return the response label for an unauth_access value."""
    if value is None:
        return "null"

    token = str(value).strip().lower()
    if token in {"yes", "no"}:
        return token
    if token in {
        "",
        "null",
        "none",
        "nil",
        "n/a",
        "na",
        "not applicable",
        "not-applicable",
        "not_applicable",
        "unset",
    }:
        return "null"
    return "unknown"


def _source_label(value: object) -> str:
    if value is None:
        return "unknown"
    text = str(value).strip()
    return text or "unknown"


def _server_ids(rows: Iterable[tuple]) -> Set[str]:
    return {str(row[0]) for row in rows if row[0] is not None}


def coverage_data(db: Session, source: Optional[str] = None) -> CoverageResponse:
    """Compute coverage and breakdowns from the real application tables."""
    servers_total = int(
        db.execute(select(func.count()).select_from(McpServerRegistry)).scalar() or 0
    )

    query = select(
        McpUnauthAccess.server_id,
        McpUnauthAccess.source,
        McpUnauthAccess.unauth_access,
        McpUnauthAccess.updated_at,
    )
    if source is not None:
        query = query.where(McpUnauthAccess.source == source)

    rows = db.execute(query).all()

    record_servers: Set[str] = set()
    flag_records: Dict[str, int] = defaultdict(int)
    flag_servers: Dict[str, Set[str]] = defaultdict(set)
    source_servers: Dict[str, Set[str]] = defaultdict(set)
    newest_by_server: Dict[str, object] = {}

    for server_id, row_source, flag, updated_at in rows:
        if server_id is None:
            continue

        server_key = str(server_id)
        record_servers.add(server_key)

        flag_key = _normalise_flag(flag)
        flag_records[flag_key] += 1
        flag_servers[flag_key].add(server_key)

        source_key = _source_label(row_source)
        source_servers[source_key].add(server_key)

        if updated_at is not None:
            previous = newest_by_server.get(server_key)
            if previous is None or updated_at > previous:
                newest_by_server[server_key] = updated_at

    stale_records = 0
    for server_id, row_source, flag, updated_at in rows:
        if server_id is None or updated_at is None:
            continue
        newest = newest_by_server.get(str(server_id))
        if newest is not None and updated_at < newest:
            stale_records += 1

    by_flag = [
        FlagBreakdown(
            unauth_access=flag,
            records=flag_records[flag],
            servers=len(flag_servers[flag]),
        )
        for flag in sorted(flag_records)
    ]
    by_source = [
        SourceBreakdown(source=label, servers=len(source_servers[label]))
        for label in sorted(source_servers)
    ]

    coverage_ratio = (
        float(len(record_servers)) / float(servers_total)
        if servers_total
        else 0.0
    )

    return CoverageResponse(
        servers_total=servers_total,
        servers_with_record=len(record_servers),
        coverage_ratio=coverage_ratio,
        by_flag=by_flag,
        by_source=by_source,
        stale_records=stale_records,
    )


@app.get("/api/unauth-access/coverage", response_model=CoverageResponse)
def unauth_access_coverage(
    source: Optional[str] = Query(default=None),
    db: Session = Depends(get_session),
) -> CoverageResponse:
    return coverage_data(db, source=source)


def _self_test() -> None:
    """Exercise the endpoint against a temporary in-memory SQLite store."""
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        engine,
        tables=[McpServerRegistry.__table__, McpUnauthAccess.__table__],
    )
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="server-1",
                    name="Server 1",
                    registry_source="registry",
                    risk_tier="low",
                    verdict="ok",
                ),
                McpServerRegistry(
                    server_id="server-2",
                    name="Server 2",
                    registry_source="registry",
                    risk_tier="medium",
                    verdict="ok",
                ),
                McpServerRegistry(
                    server_id="server-3",
                    name="Server 3",
                    registry_source="registry",
                    risk_tier="high",
                    verdict="ok",
                ),
                McpServerRegistry(
                    server_id="server-4",
                    name="Server 4",
                    registry_source="registry",
                    risk_tier="low",
                    verdict="ok",
                ),
                McpUnauthAccess(
                    server_id="server-1",
                    url="http://server-1",
                    unauth_access="yes",
                    source="crawler",
                ),
                McpUnauthAccess(
                    server_id="server-2",
                    url="http://server-2",
                    unauth_access="no",
                    source="crawler",
                ),
                McpUnauthAccess(
                    server_id="server-3",
                    url="http://server-3",
                    unauth_access="maybe",
                    source="manual",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    try:
        with TestClient(app) as client:
            response = client.get("/api/unauth-access/coverage")
            assert response.status_code == 200
            payload = response.json()
            assert payload["servers_total"] == 4
            assert payload["servers_with_record"] == 3
            assert payload["coverage_ratio"] == 0.75
            assert sum(item["records"] for item in payload["by_flag"]) == 3
    finally:
        app.dependency_overrides.pop(get_session, None)
        engine.dispose()

    print("PASS")


if __name__ == "__main__":
    _self_test()