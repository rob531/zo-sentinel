from __future__ import annotations

from typing import Any, Dict

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpUnauthAccess


def compute_category_mix(db: Session) -> Dict[str, Any]:
    """Compute the distribution of unauthenticated-access categories."""
    total_rows = int(
        db.execute(select(func.count()).select_from(McpUnauthAccess)).scalar_one()
    )
    distinct_servers = int(
        db.execute(
            select(func.count(func.distinct(McpUnauthAccess.server_id)))
            .select_from(McpUnauthAccess)
        ).scalar_one()
    )

    rows = db.execute(
        select(
            McpUnauthAccess.unauth_access,
            func.count(func.distinct(McpUnauthAccess.server_id)),
            func.count(),
            func.count(func.distinct(McpUnauthAccess.source)),
        )
        .group_by(McpUnauthAccess.unauth_access)
        .order_by(McpUnauthAccess.unauth_access)
    ).all()

    categories = []
    for unauth_access, servers, row_count, sources in rows:
        server_count = int(servers)
        categories.append(
            {
                "unauth_access": unauth_access or "unknown",
                "servers": server_count,
                "rows": int(row_count),
                "share": (
                    server_count / distinct_servers if distinct_servers else 0.0
                ),
                "sources": int(sources),
            }
        )

    return {
        "total_rows": total_rows,
        "distinct_servers": distinct_servers,
        "categories": categories,
    }


def unauth_access_category_mix(db: Session) -> Dict[str, Any]:
    """Compatibility wrapper for the category-mix service."""
    return compute_category_mix(db)


def get_category_mix(db: Session) -> Dict[str, Any]:
    """Compatibility wrapper for the category-mix service."""
    return compute_category_mix(db)


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    with TestingSession() as db:
        db.add_all(
            [
                McpUnauthAccess(
                    server_id="server-1",
                    source="registry-a",
                    unauth_access="public",
                ),
                McpUnauthAccess(
                    server_id="server-2",
                    source="registry-b",
                    unauth_access="public",
                ),
                McpUnauthAccess(
                    server_id="server-3",
                    source="registry-a",
                    unauth_access="private",
                ),
                McpUnauthAccess(
                    server_id="server-4",
                    source="registry-b",
                    unauth_access="private",
                ),
            ]
        )
        db.commit()

    that_app = FastAPI()

    def override_get_session():
        with TestingSession() as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/unauth-access/category-mix")
    def category_mix_route(db: Session = Depends(get_session)):
        return compute_category_mix(db)

    from fastapi.testclient import TestClient

    with TestClient(that_app) as client:
        response = client.get("/api/registry/unauth-access/category-mix")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["categories"]) == 2
        assert any(
            category["servers"] == 2 for category in payload["categories"]
        )
        assert abs(
            sum(category["share"] for category in payload["categories"]) - 1.0
        ) < 1e-6

    print("PASS")