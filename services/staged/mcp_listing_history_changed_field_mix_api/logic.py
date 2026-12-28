"""logic.py -- changed-field mix computation for MCP listing history.

Reads the real application model through the SQLAlchemy session and keeps
field splitting in Python so the query remains portable across databases.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def _split_changed_fields(value: str | None) -> List[str]:
    """Return the individual field names represented by a listing row."""
    if value is None:
        return []

    text = value.strip()
    if not text:
        return []

    if text.startswith("["):
        try:
            decoded = json.loads(text)
        except (TypeError, ValueError):
            decoded = None
        if isinstance(decoded, list):
            return [
                str(item).strip()
                for item in decoded
                if item is not None and str(item).strip()
            ]

    fields = []
    for item in text.split(","):
        field = item.strip().strip("\"'")
        if field:
            fields.append(field)
    return fields


def changed_field_mix(db: Session) -> Dict[str, Any]:
    """Compute field frequencies and unchanged re-listing counts."""
    rows = db.execute(
        select(
            McpListingHistory.server_id,
            McpListingHistory.changed_fields,
            McpListingHistory.observed_at,
        )
    ).all()

    counts: Counter[str] = Counter()
    unchanged_rows = 0
    sample: List[Dict[str, Any]] = []

    for server_id, changed_fields, observed_at in rows:
        fields = _split_changed_fields(changed_fields)
        if not fields:
            unchanged_rows += 1
        else:
            counts.update(fields)

        if len(sample) < 20:
            sample.append(
                {
                    "server_id": server_id,
                    "changed_fields": changed_fields,
                    "observed_at": observed_at,
                }
            )

    return {
        "total_rows": len(rows),
        "field_counts": [
            {"field": field, "count": count}
            for field, count in sorted(counts.items())
        ],
        "unchanged_rows": unchanged_rows,
        "sample": sample,
    }


get_changed_field_mix = changed_field_mix
compute_changed_field_mix = changed_field_mix


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry/listings/changed-field-mix")
    def changed_field_mix_endpoint(db: Session = Depends(get_session)):
        return changed_field_mix(db)

    with SessionLocal() as db:
        db.add_all(
            [
                McpListingHistory(
                    server_id="server-one",
                    listing_sha256="sha-one",
                    changed_fields="name,description",
                    observed_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                ),
                McpListingHistory(
                    server_id="server-two",
                    listing_sha256="sha-two",
                    changed_fields="url",
                    observed_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
                ),
                McpListingHistory(
                    server_id="server-three",
                    listing_sha256="sha-three",
                    changed_fields="",
                    observed_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
                ),
            ]
        )
        db.commit()

    with TestClient(test_app) as client:
        response = client.get("/api/registry/listings/changed-field-mix")
        assert response.status_code == 200
        payload = response.json()
        field_counts = {
            item["field"]: item["count"] for item in payload["field_counts"]
        }
        assert field_counts["name"] == 1
        assert field_counts["url"] == 1
        assert payload["unchanged_rows"] == 1

    print("PASS")