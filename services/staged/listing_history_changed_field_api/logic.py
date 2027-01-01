"""Logic for the listing history changed-field distribution API."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def _parse_changed_fields(value: str | None) -> List[str]:
    if value is None:
        return []
    return [token.strip() for token in value.split(",") if token.strip()]


def changed_field_distribution(db: Session) -> Dict[str, Any]:
    """Return changed-field token counts and the number of servers per token."""
    rows = db.execute(
        select(McpListingHistory.changed_fields, McpListingHistory.server_id)
    ).all()

    total_observations = len(rows)
    field_sets = {changed_fields for changed_fields, _ in rows}
    token_observations: Dict[str, int] = {}
    token_servers: Dict[str, set[str]] = {}

    for changed_fields, server_id in rows:
        tokens = _parse_changed_fields(changed_fields)
        if not tokens:
            tokens = ["unknown"]

        for token in set(tokens):
            token_observations[token] = token_observations.get(token, 0) + 1
            if server_id is not None:
                token_servers.setdefault(token, set()).add(str(server_id))

    field_token_counts = [
        {
            "field": field,
            "observations": int(token_observations[field]),
            "servers": int(len(token_servers.get(field, set()))),
        }
        for field in sorted(token_observations)
    ]

    return {
        "total_observations": int(total_observations),
        "distinct_field_sets": int(len(field_sets)),
        "field_token_counts": field_token_counts,
    }


def get_changed_field_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility alias for callers using the resource-style name."""
    return changed_field_distribution(db)


def compute_changed_field_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility alias for callers using the computation-style name."""
    return changed_field_distribution(db)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(bind=engine)

    that_app = FastAPI()

    def override_get_session():
        with Session(engine) as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/listing/changed-field-distribution")
    def listing_changed_field_distribution(db: Session = Depends(get_session)):
        return changed_field_distribution(db)

    with Session(engine) as db:
        db.add_all(
            [
                McpListingHistory(
                    id=1,
                    listing_sha256="listing-1",
                    server_id="server-a",
                    changed_fields="url,description",
                ),
                McpListingHistory(
                    id=2,
                    listing_sha256="listing-2",
                    server_id="server-b",
                    changed_fields="description",
                ),
                McpListingHistory(
                    id=3,
                    listing_sha256="listing-3",
                    server_id="server-c",
                    changed_fields=None,
                ),
            ]
        )
        db.commit()

    response = TestClient(that_app).get("/api/listing/changed-field-distribution")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_observations"] == 3
    description = next(
        item for item in payload["field_token_counts"] if item["field"] == "description"
    )
    assert description["observations"] >= 2
    print("PASS")