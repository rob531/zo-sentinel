"""Read-only computation for the unauthenticated-access value mix."""
from __future__ import annotations

from typing import Dict

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


def access_value_mix(db: Session) -> Dict[str, object]:
    """Return the counts and percentage share for each access value."""
    rows = db.execute(
        select(McpUnauthAccess.unauth_access, func.count())
        .group_by(McpUnauthAccess.unauth_access)
    ).all()

    total = sum(int(count) for _, count in rows)
    groups = []
    for raw_value, count in rows:
        value = raw_value if raw_value is not None else "unknown"
        count = int(count)
        groups.append(
            {
                "value": str(value),
                "count": count,
                "pct": round((count / total) * 100.0, 2) if total else 0.0,
            }
        )

    groups.sort(key=lambda group: (-group["count"], group["value"]))
    return {"total": total, "groups": groups}


unauth_access_value_mix = access_value_mix
get_access_value_mix = access_value_mix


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
    McpUnauthAccess.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    seeded = [
        ("server-1", "open"),
        ("server-2", "open"),
        ("server-3", "protected"),
        ("server-4", "unknown"),
    ]
    with SessionLocal() as session:
        for server_id, value in seeded:
            session.add(
                McpUnauthAccess(
                    server_id=server_id,
                    unauth_access=value,
                    source="self-test",
                )
            )
        session.commit()

    that_app = FastAPI()

    @that_app.get("/api/unauth/access-value-mix")
    def read_access_value_mix(db: Session = Depends(get_session)):
        return access_value_mix(db)

    def override_get_session():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/unauth/access-value-mix")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["groups"]) == 3
        assert max(group["count"] for group in payload["groups"]) == 2

    print("PASS")