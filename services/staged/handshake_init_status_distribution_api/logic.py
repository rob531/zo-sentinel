"""Logic for the handshake init-status distribution service."""

from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def distribution_init_status(
    db: Session, source: Optional[str] = None
) -> Dict[str, object]:
    """Return handshake init-status counts and their distribution."""
    query = select(
        McpHandshakeReading.init_status,
        func.count(McpHandshakeReading.id),
    )

    if source is not None:
        query = query.where(McpHandshakeReading.source == source)

    query = query.group_by(McpHandshakeReading.init_status)
    rows = db.execute(query).all()

    buckets: List[Dict[str, object]] = []
    for init_status, count in rows:
        if init_status is None:
            continue
        buckets.append(
            {
                "init_status": int(init_status),
                "count": int(count),
            }
        )

    buckets.sort(key=lambda bucket: bucket["init_status"])
    total = sum(int(bucket["count"]) for bucket in buckets)

    for bucket in buckets:
        bucket["share"] = (
            float(bucket["count"]) / total if total else 0.0
        )

    return {"total": total, "buckets": buckets}


def _self_test() -> None:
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
    McpHandshakeReading.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    with session_factory() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    read_date="2024-01-01",
                    server_id="server-1",
                    init_status=0,
                    source="test",
                ),
                McpHandshakeReading(
                    id=2,
                    read_date="2024-01-01",
                    server_id="server-2",
                    init_status=0,
                    source="test",
                ),
                McpHandshakeReading(
                    id=3,
                    read_date="2024-01-01",
                    server_id="server-3",
                    init_status=1,
                    source="test",
                ),
            ]
        )
        db.commit()

        local_app = FastAPI()

        @local_app.get("/api/handshake/init-status-distribution")
        def init_status_distribution(
            session: Session = Depends(get_session),
            source: Optional[str] = None,
        ) -> Dict[str, object]:
            return distribution_init_status(session, source)

        local_app.dependency_overrides[get_session] = lambda: db
        response = TestClient(local_app).get(
            "/api/handshake/init-status-distribution"
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        assert payload["buckets"][0]["init_status"] == 0
        assert payload["buckets"][0]["count"] == 2
        assert [
            bucket["init_status"] for bucket in payload["buckets"]
        ] == sorted(bucket["init_status"] for bucket in payload["buckets"])

    print("PASS")


if __name__ == "__main__":
    _self_test()