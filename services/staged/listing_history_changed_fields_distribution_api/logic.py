"""logic.py -- the service's data/computation layer for listing-history change sets."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def changed_fields_distribution(db: Session) -> Dict[str, Any]:
    """Count listing-history rows and servers grouped by changed-fields value."""
    total_rows = int(
        db.execute(select(func.count()).select_from(McpListingHistory)).scalar_one()
    )

    rows = db.execute(
        select(
            McpListingHistory.changed_fields,
            func.count().label("rows"),
            func.count(func.distinct(McpListingHistory.server_id)).label(
                "distinct_servers"
            ),
            func.max(McpListingHistory.observed_at).label("last_observed_at"),
        )
        .group_by(McpListingHistory.changed_fields)
        .order_by(func.count().desc())
    ).all()

    buckets = [
        {
            "changed_fields": changed_fields,
            "rows": int(row_count),
            "distinct_servers": int(distinct_servers),
            "last_observed_at": last_observed_at,
        }
        for changed_fields, row_count, distinct_servers, last_observed_at in rows
    ]

    return {"total_rows": total_rows, "buckets": buckets}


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
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
    McpListingHistory.__table__.create(engine)

    with TestingSession() as db:
        db.add_all(
            [
                McpListingHistory(
                    server_id=1,
                    listing_sha256="sha-1",
                    changed_fields="name,description",
                    observed_at=datetime(2024, 1, 1),
                ),
                McpListingHistory(
                    server_id=1,
                    listing_sha256="sha-2",
                    changed_fields="name,description",
                    observed_at=datetime(2024, 1, 2),
                ),
                McpListingHistory(
                    server_id=2,
                    listing_sha256="sha-3",
                    changed_fields="url",
                    observed_at=datetime(2024, 1, 3),
                ),
            ]
        )
        db.commit()

        local_app = FastAPI()

        @local_app.get("/api/listing-history/changed-fields")
        def endpoint(session: Session = Depends(get_session)):
            return changed_fields_distribution(session)

        def override_session():
            yield db

        local_app.dependency_overrides[get_session] = override_session
        with TestClient(local_app) as client:
            response = client.get("/api/listing-history/changed-fields")
            assert response.status_code == 200
            payload = response.json()
            assert payload["total_rows"] == 3
            assert any(
                bucket["changed_fields"] == "name,description"
                and bucket["rows"] == 2
                for bucket in payload["buckets"]
            )

    print("PASS")


if __name__ == "__main__":
    _self_test()