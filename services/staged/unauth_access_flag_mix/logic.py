"""logic.py -- the service's data/computation layer (one concern, one file)."""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.models import McpUnauthAccess


def get_flag_mix(db: Session) -> Dict[str, object]:
    """Group unauthenticated-access values and count their rows and servers."""
    normalised_flag = case(
        (McpUnauthAccess.unauth_access.is_(None), "unknown"),
        (McpUnauthAccess.unauth_access == "", "unknown"),
        else_=McpUnauthAccess.unauth_access,
    )

    rows = db.execute(
        select(
            normalised_flag.label("unauth_access"),
            func.count(McpUnauthAccess.server_id).label("count"),
            func.count(func.distinct(McpUnauthAccess.server_id)).label(
                "distinct_servers"
            ),
        )
        .group_by(normalised_flag)
        .order_by(normalised_flag)
    ).all()

    flags: List[Dict[str, object]] = [
        {
            "unauth_access": str(unauth_access),
            "count": int(count),
            "distinct_servers": int(distinct_servers),
        }
        for unauth_access, count, distinct_servers in rows
    ]

    return {
        "flags": flags,
        "total_flags": len(flags),
        "total_rows": sum(int(flag["count"]) for flag in flags),
    }


flag_mix = get_flag_mix
unauth_access_flag_mix = get_flag_mix


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpUnauthAccess(
                    server_id="server-1",
                    unauth_access="allowed",
                    source="test",
                    url="https://server-1.example",
                ),
                McpUnauthAccess(
                    server_id="server-2",
                    unauth_access="allowed",
                    source="test",
                    url="https://server-2.example",
                ),
                McpUnauthAccess(
                    server_id="server-3",
                    unauth_access="",
                    source="test",
                    url="https://server-3.example",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/unauth-access/flag-mix")
    def flag_mix_endpoint(db: Session = Depends(get_session)):
        return get_flag_mix(db)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/unauth-access/flag-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_rows"] == 3
        assert payload["total_flags"] == 2
        assert all(flag["unauth_access"] for flag in payload["flags"])
        repeated = next(
            flag for flag in payload["flags"] if flag["unauth_access"] == "allowed"
        )
        assert repeated["count"] == 2
        assert repeated["distinct_servers"] == 2

    print("PASS")