from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpUnauthAccess


class ServerDetail(BaseModel):
    server_id: str
    name: Optional[str] = None
    risk_tier: Optional[str] = None
    url: Optional[str] = None
    updated_at: Optional[str] = None


class AccessModeBucket(BaseModel):
    unauth_access: str
    registry_source: str
    count: int
    servers: List[ServerDetail]


class AccessModeSplitResponse(BaseModel):
    registry_source: Optional[str]
    total_servers: int
    buckets: List[AccessModeBucket]
    buckets_count: int
    generated_at: str


def _as_iso(value: object) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def get_access_mode_split(
    db: Session,
    registry_source: Optional[str] = None,
    min_count: int = 1,
) -> Dict[str, object]:
    """Return unauthenticated registry exposure grouped by mode and source."""
    statement = (
        select(
            McpUnauthAccess.server_id,
            McpUnauthAccess.url,
            McpUnauthAccess.unauth_access,
            McpUnauthAccess.updated_at,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
            McpServerRegistry.registry_source,
        )
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == McpUnauthAccess.server_id,
        )
        .order_by(McpUnauthAccess.server_id)
    )
    if registry_source is not None:
        statement = statement.where(
            McpServerRegistry.registry_source == registry_source
        )

    rows = db.execute(statement).all()
    grouped: Dict[tuple[str, str], List[ServerDetail]] = defaultdict(list)

    for row in rows:
        access_mode = row.unauth_access or "unknown"
        source = row.registry_source or "unknown"
        grouped[(access_mode, source)].append(
            ServerDetail(
                server_id=str(row.server_id),
                name=row.name,
                risk_tier=row.risk_tier,
                url=row.url,
                updated_at=_as_iso(row.updated_at),
            )
        )

    buckets: List[AccessModeBucket] = []
    for (access_mode, source), servers in grouped.items():
        if len(servers) < min_count:
            continue
        servers.sort(key=lambda server: server.server_id)
        buckets.append(
            AccessModeBucket(
                unauth_access=access_mode,
                registry_source=source,
                count=len(servers),
                servers=servers,
            )
        )

    buckets.sort(
        key=lambda bucket: (
            -bucket.count,
            bucket.unauth_access,
            bucket.registry_source,
        )
    )

    return {
        "registry_source": registry_source,
        "total_servers": len(rows),
        "buckets": buckets,
        "buckets_count": len(buckets),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def access_mode_split(
    db: Session = Depends(get_session),
    registry_source: Optional[str] = Query(default=None),
    min_count: int = Query(default=1),
) -> AccessModeSplitResponse:
    result = get_access_mode_split(
        db,
        registry_source=registry_source,
        min_count=min_count,
    )
    return AccessModeSplitResponse(**result)


router = APIRouter(prefix="/api")
router.get(
    "/unauth/access-mode-split",
    response_model=AccessModeSplitResponse,
)(access_mode_split)


if __name__ == "__main__":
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
    McpServerRegistry.__table__.create(engine)
    McpUnauthAccess.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    with TestingSession() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="server-a",
                    name="Server A",
                    registry_source="official",
                    risk_tier="low",
                ),
                McpServerRegistry(
                    server_id="server-b",
                    name="Server B",
                    registry_source="official",
                    risk_tier="medium",
                ),
                McpServerRegistry(
                    server_id="server-c",
                    name="Server C",
                    registry_source="community",
                    risk_tier="high",
                ),
                McpServerRegistry(
                    server_id="server-d",
                    name="Server D",
                    registry_source="community",
                    risk_tier="low",
                ),
                McpUnauthAccess(
                    server_id="server-a",
                    url="https://a.example",
                    unauth_access="none",
                    source="scan",
                ),
                McpUnauthAccess(
                    server_id="server-b",
                    url="https://b.example",
                    unauth_access="none",
                    source="scan",
                ),
                McpUnauthAccess(
                    server_id="server-c",
                    url="https://c.example",
                    unauth_access="basic",
                    source="scan",
                ),
                McpUnauthAccess(
                    server_id="server-d",
                    url="https://d.example",
                    unauth_access="bearer",
                    source="scan",
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with TestingSession() as db:
            yield db

    local_app = FastAPI()
    local_app.include_router(router)
    local_app.dependency_overrides[get_session] = override_get_session

    with TestClient(local_app) as client:
        response = client.get("/api/unauth/access-mode-split")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_servers"] == 4
        assert payload["buckets_count"] == 3
        none_bucket = next(
            bucket
            for bucket in payload["buckets"]
            if bucket["unauth_access"] == "none"
        )
        assert none_bucket["count"] == 2

        filtered = client.get(
            "/api/unauth/access-mode-split",
            params={"min_count": 2},
        )
        assert filtered.status_code == 200
        filtered_payload = filtered.json()
        assert filtered_payload["buckets_count"] == 1
        assert filtered_payload["buckets"][0]["unauth_access"] == "none"

    print("PASS")