"""Data and computation layer for the unauthenticated-access state mix."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpUnauthAccess


def get_unauth_access_mix(db: Session) -> Dict[str, object]:
    """Return the unauthenticated-access distribution for known servers."""
    total_servers = int(
        db.execute(
            select(func.count(func.distinct(McpUnauthAccess.server_id)))
            .join(
                McpServerRegistry,
                McpServerRegistry.server_id == McpUnauthAccess.server_id,
            )
        ).scalar_one()
    )

    bucket_value = func.coalesce(
        func.nullif(McpUnauthAccess.unauth_access, ""), "unknown"
    )
    bucket_count = func.count(McpUnauthAccess.server_id)
    rows = db.execute(
        select(bucket_value.label("unauth_access"), bucket_count.label("count"))
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == McpUnauthAccess.server_id,
        )
        .group_by(bucket_value)
        .order_by(bucket_count.desc(), bucket_value.asc())
    ).all()

    buckets: List[Dict[str, object]] = []
    for unauth_access, count in rows:
        row_count = int(count)
        buckets.append(
            {
                "unauth_access": str(unauth_access),
                "count": row_count,
                "share": round(row_count / total_servers, 4)
                if total_servers
                else 0.0,
            }
        )

    return {
        "total_servers": total_servers,
        "buckets": buckets,
        "computed_at": datetime.now(timezone.utc).isoformat(),
    }


compute_unauth_access_mix = get_unauth_access_mix


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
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
    TestSession = sessionmaker(bind=engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(server_id="known-open-1"),
                McpServerRegistry(server_id="known-open-2"),
                McpServerRegistry(server_id="known-partial"),
                McpUnauthAccess(
                    server_id="known-open-1",
                    unauth_access="open",
                    source="self-test",
                ),
                McpUnauthAccess(
                    server_id="known-open-2",
                    unauth_access="open",
                    source="self-test",
                ),
                McpUnauthAccess(
                    server_id="known-partial",
                    unauth_access="partial",
                    source="self-test",
                ),
                McpUnauthAccess(
                    server_id="not-in-registry",
                    unauth_access="open",
                    source="self-test",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/unauth-access/mix")
    def unauth_access_mix_route(db: Session = Depends(get_session)):
        return get_unauth_access_mix(db)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/unauth-access/mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 3
    counts = [bucket["count"] for bucket in payload["buckets"]]
    assert counts == sorted(counts, reverse=True)
    assert {
        bucket["unauth_access"]: bucket["count"] for bucket in payload["buckets"]
    }["open"] == 2
    assert all(
        bucket["unauth_access"] != "not-in-registry"
        for bucket in payload["buckets"]
    )
    print("PASS")