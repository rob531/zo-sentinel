"""Logic for the unauthenticated-access classification mix service."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List

from sqlalchemy import func, literal, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


def get_unauth_access_class_mix(db: Session) -> Dict[str, object]:
    """Return the classification mix, source counts, and freshness metrics."""
    classification = func.coalesce(
        McpUnauthAccess.unauth_access, literal("none")
    ).label("classification")
    source = func.coalesce(
        McpUnauthAccess.source, literal("unknown")
    ).label("source")

    class_rows = db.execute(
        select(
            classification,
            func.count().label("rows"),
            func.count(func.distinct(McpUnauthAccess.server_id)).label("servers"),
        )
        .group_by(classification)
        .order_by(classification)
    ).all()

    source_rows = db.execute(
        select(
            source,
            func.count().label("rows"),
        )
        .group_by(source)
        .order_by(func.count().desc(), source)
        .limit(10)
    ).all()

    total_rows = int(
        db.execute(select(func.count()).select_from(McpUnauthAccess)).scalar() or 0
    )

    flagged_servers = int(
        db.execute(
            select(func.count(func.distinct(McpUnauthAccess.server_id)))
            .select_from(McpUnauthAccess)
            .where(classification != literal("none"))
        ).scalar()
        or 0
    )

    stale_cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    stale_rows = int(
        db.execute(
            select(func.count())
            .select_from(McpUnauthAccess)
            .where(McpUnauthAccess.updated_at < stale_cutoff)
        ).scalar()
        or 0
    )

    classes: List[Dict[str, object]] = [
        {
            "unauth_access": str(row.classification),
            "rows": int(row.rows),
            "servers": int(row.servers),
        }
        for row in class_rows
    ]
    sources: List[Dict[str, object]] = [
        {
            "source": str(row.source),
            "rows": int(row.rows),
        }
        for row in source_rows
    ]

    return {
        "classes": classes,
        "sources": sources,
        "flagged_servers": flagged_servers,
        "stale_rows": stale_rows,
        "total_rows": total_rows,
    }


# Compatibility names for consumers of the staged service.
get_class_mix = get_unauth_access_class_mix
unauth_access_class_mix = get_unauth_access_class_mix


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
    McpUnauthAccess.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    seeded_session = SessionLocal()
    seeded_session.add_all(
        [
            McpUnauthAccess(
                server_id="selftest-1",
                source="source-a",
                unauth_access="none",
                updated_at=datetime.now(timezone.utc),
            ),
            McpUnauthAccess(
                server_id="selftest-2",
                source="source-a",
                unauth_access="partial",
                updated_at=datetime.now(timezone.utc) - timedelta(days=8),
            ),
            McpUnauthAccess(
                server_id="selftest-3",
                source="source-b",
                unauth_access="none",
                updated_at=datetime.now(timezone.utc),
            ),
            McpUnauthAccess(
                server_id="selftest-4",
                source="source-b",
                unauth_access="partial",
                updated_at=datetime.now(timezone.utc) - timedelta(days=8),
            ),
        ]
    )
    seeded_session.commit()
    seeded_session.close()

    test_app = FastAPI()

    @test_app.get("/api/unauth-access/class-mix")
    def class_mix_endpoint(db: Session = Depends(get_session)):
        return get_unauth_access_class_mix(db)

    def override_session():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_session
    response = TestClient(test_app).get("/api/unauth-access/class-mix")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_rows"] == 4
    assert len(payload["classes"]) == 2
    assert payload["sources"]
    print("PASS")