"""Data and computation layer for the registry description length profile."""

from __future__ import annotations

from typing import Dict, List

from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


class BucketCount(BaseModel):
    bucket: str
    count: int


class DescriptionLengthProfile(BaseModel):
    buckets: List[BucketCount]
    total_servers: int
    servers_with_description: int


BUCKET_LABELS = ("empty", "1-40", "41-120", "121-400", "401-1000", "1001+")


def profile_description_lengths(
    db: Session, min_len: int = 0, max_len: int = 100000
) -> Dict[str, object]:
    """Return registry description lengths grouped into dashboard buckets."""
    description_length = func.length(func.coalesce(McpServerRegistry.description, ""))
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.description,
            description_length,
        ).where(
            description_length >= min_len,
            description_length <= max_len,
        )
    ).all()

    counts = {label: 0 for label in BUCKET_LABELS}
    servers_with_description = 0

    for _server_id, _description, length in rows:
        length = int(length or 0)
        if length == 0:
            bucket = "empty"
        elif length <= 40:
            bucket = "1-40"
        elif length <= 120:
            bucket = "41-120"
        elif length <= 400:
            bucket = "121-400"
        elif length <= 1000:
            bucket = "401-1000"
        else:
            bucket = "1001+"

        counts[bucket] += 1
        if length > 0:
            servers_with_description += 1

    return {
        "buckets": [
            {"bucket": label, "count": counts[label]}
            for label in BUCKET_LABELS
            if counts[label] > 0
        ],
        "total_servers": len(rows),
        "servers_with_description": servers_with_description,
    }


app = FastAPI()


@app.get(
    "/api/registry/description-length-profile",
    response_model=DescriptionLengthProfile,
)
def description_length_profile(
    min_len: int = Query(0, ge=0),
    max_len: int = Query(100000, ge=0),
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    return profile_description_lengths(db, min_len=min_len, max_len=max_len)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as test_db:
        test_db.add_all(
            [
                McpServerRegistry(server_id="profile-empty", description=""),
                McpServerRegistry(
                    server_id="profile-short", description="x" * 10
                ),
                McpServerRegistry(
                    server_id="profile-medium", description="x" * 100
                ),
                McpServerRegistry(
                    server_id="profile-long", description="x" * 1000
                ),
            ]
        )
        test_db.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session
    test_app.add_api_route(
        "/api/registry/description-length-profile",
        description_length_profile,
        methods=["GET"],
        response_model=DescriptionLengthProfile,
    )

    response = TestClient(test_app).get(
        "/api/registry/description-length-profile"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 4
    assert payload["servers_with_description"] == 3
    counts = {item["bucket"]: item["count"] for item in payload["buckets"]}
    assert counts["empty"] == 1
    assert counts["1-40"] == 1
    assert counts["41-120"] == 1
    assert counts["401-1000"] == 1
    print("PASS")