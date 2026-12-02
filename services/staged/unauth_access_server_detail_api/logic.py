"""Logic layer for unauthenticated-access server listings."""

from __future__ import annotations

from collections import Counter
from typing import Dict

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpUnauthAccess


_UNAUTH_FILTER = or_(
    McpUnauthAccess.unauth_access != "none",
    McpUnauthAccess.unauth_access.is_(None),
)


def list_unauth_access_servers(
    db: Session,
    limit: int = 50,
    offset: int = 0,
) -> Dict:
    """Return a paginated listing of servers with unauthenticated access."""
    limit = max(0, int(limit))
    offset = max(0, int(offset))

    total = int(
        db.execute(
            select(func.count())
            .select_from(McpUnauthAccess)
            .where(_UNAUTH_FILTER)
        ).scalar_one()
    )

    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
            McpServerRegistry.verdict,
            McpServerRegistry.trust_score,
            McpUnauthAccess.unauth_access,
            McpUnauthAccess.source,
            McpUnauthAccess.updated_at,
            McpUnauthAccess.url,
        )
        .join(McpUnauthAccess, McpUnauthAccess.server_id == McpServerRegistry.server_id)
        .where(_UNAUTH_FILTER)
        .order_by(McpServerRegistry.server_id, McpUnauthAccess.url)
        .offset(offset)
        .limit(limit)
    ).all()

    url_counts = dict(
        db.execute(
            select(McpUnauthAccess.server_id, func.count(McpUnauthAccess.url))
            .where(_UNAUTH_FILTER)
            .group_by(McpUnauthAccess.server_id)
        ).all()
    )

    servers = []
    for row in rows:
        servers.append(
            {
                "server_id": row.server_id,
                "name": row.name,
                "risk_tier": row.risk_tier,
                "verdict": row.verdict,
                "trust_score": row.trust_score,
                "unauth_access": row.unauth_access,
                "source": row.source,
                "updated_at": row.updated_at,
                "url_count": int(url_counts.get(row.server_id, 1)),
            }
        )

    source_rows = db.execute(
        select(McpUnauthAccess.source, func.count())
        .where(_UNAUTH_FILTER)
        .group_by(McpUnauthAccess.source)
    ).all()
    kind_rows = db.execute(
        select(McpUnauthAccess.unauth_access, func.count())
        .where(_UNAUTH_FILTER)
        .group_by(McpUnauthAccess.unauth_access)
    ).all()

    by_source = {source or "unknown": int(count) for source, count in source_rows}
    by_unauth_access = {
        kind or "unknown": int(count) for kind, count in kind_rows
    }

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "servers": servers,
        "summary": {
            "by_source": by_source,
            "by_unauth_access": by_unauth_access,
        },
    }


def get_unauth_access_servers(
    db: Session,
    limit: int = 50,
    offset: int = 0,
) -> Dict:
    """Compatibility wrapper for the listing service."""
    return list_unauth_access_servers(db, limit=limit, offset=offset)


def fetch_unauth_access_servers(
    db: Session,
    limit: int = 50,
    offset: int = 0,
) -> Dict:
    """Compatibility wrapper for the listing service."""
    return list_unauth_access_servers(db, limit=limit, offset=offset)


def get_unauth_access_summary(db: Session) -> Dict:
    """Return source and unauthenticated-access-kind counts."""
    source_rows = db.execute(
        select(McpUnauthAccess.source, func.count())
        .where(_UNAUTH_FILTER)
        .group_by(McpUnauthAccess.source)
    ).all()
    kind_rows = db.execute(
        select(McpUnauthAccess.unauth_access, func.count())
        .where(_UNAUTH_FILTER)
        .group_by(McpUnauthAccess.unauth_access)
    ).all()
    return {
        "by_source": {
            source or "unknown": int(count) for source, count in source_rows
        },
        "by_unauth_access": {
            kind or "unknown": int(count) for kind, count in kind_rows
        },
    }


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
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="server-1",
                    name="Server One",
                    risk_tier="high",
                    verdict="unsafe",
                    trust_score=20,
                ),
                McpServerRegistry(
                    server_id="server-2",
                    name="Server Two",
                    risk_tier="medium",
                    verdict="unknown",
                    trust_score=50,
                ),
                McpServerRegistry(
                    server_id="server-3",
                    name="Server Three",
                    risk_tier="low",
                    verdict="safe",
                    trust_score=90,
                ),
                McpUnauthAccess(
                    server_id="server-1",
                    url="https://server-1.example",
                    unauth_access="read",
                    source="shodan",
                ),
                McpUnauthAccess(
                    server_id="server-2",
                    url="https://server-2.example",
                    unauth_access="write",
                    source="shodan",
                ),
                McpUnauthAccess(
                    server_id="server-3",
                    url="https://server-3.example",
                    unauth_access="none",
                    source="internal",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/unauth-access/servers")
    def unauth_access_servers():
        with SessionLocal() as session:
            return list_unauth_access_servers(session)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/unauth-access/servers")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 2
    assert payload["summary"]["by_source"]["shodan"] == 2
    print("PASS")