"""HTTP surface for listing-history changed-field counts."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import changed_field_count_summary as _changed_field_count_summary
except ImportError:
    try:
        from .logic import changed_field_count_bands as _changed_field_count_summary
    except ImportError:
        try:
            from .logic import get_changed_field_count_bands as _changed_field_count_summary
        except ImportError:
            from .logic import changed_field_count_distribution as _changed_field_count_summary

router = APIRouter(prefix="/api/listing-history", tags=["listing-history"])


class ChangedFieldBand(BaseModel):
    band: str
    listing_count: int
    server_count: int


class ChangedFieldCountResponse(BaseModel):
    bands: list[ChangedFieldBand]
    total_listings: int
    median_changed_fields: float


def _response_data(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        bands = raw.get("bands", [])
        total = raw.get("total_listings", sum(item["listing_count"] for item in bands))
        median = raw.get("median_changed_fields", 0.0)
        return {
            "bands": bands,
            "total_listings": total,
            "median_changed_fields": median,
        }

    if hasattr(raw, "bands"):
        return {
            "bands": raw.bands,
            "total_listings": getattr(
                raw,
                "total_listings",
                sum(item["listing_count"] for item in raw.bands),
            ),
            "median_changed_fields": getattr(raw, "median_changed_fields", 0.0),
        }

    if isinstance(raw, tuple) and len(raw) == 3:
        return {
            "bands": raw[0],
            "total_listings": raw[1],
            "median_changed_fields": raw[2],
        }

    bands = list(raw)
    return {
        "bands": bands,
        "total_listings": sum(item["listing_count"] for item in bands),
        "median_changed_fields": 0.0,
    }


@router.get("/changed-field-count", response_model=ChangedFieldCountResponse)
def get_changed_field_count(
    db: Session = Depends(get_session),
) -> ChangedFieldCountResponse:
    return ChangedFieldCountResponse(
        **_response_data(_changed_field_count_summary(db))
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpListingHistory

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)
    test_db = TestSession()

    test_db.add_all(
        [
            McpListingHistory(
                id=1,
                server_id="server-1",
                listing_sha256="sha-1",
                name="Listing one",
                registry_source="test",
                url="https://example.test/one",
                description="",
                changed_fields="",
                lane="",
                observed_at=datetime.now(timezone.utc),
            ),
            McpListingHistory(
                id=2,
                server_id="server-2",
                listing_sha256="sha-2",
                name="Listing two",
                registry_source="test",
                url="https://example.test/two",
                description="",
                changed_fields="url",
                lane="",
                observed_at=datetime.now(timezone.utc),
            ),
            McpListingHistory(
                id=3,
                server_id="server-3",
                listing_sha256="sha-3",
                name="Listing three",
                registry_source="test",
                url="https://example.test/three",
                description="",
                changed_fields="url,description",
                lane="",
                observed_at=datetime.now(timezone.utc),
            ),
            McpListingHistory(
                id=4,
                server_id="server-4",
                listing_sha256="sha-4",
                name="Listing four",
                registry_source="test",
                url="https://example.test/four",
                description="",
                changed_fields="name,url,description,lane",
                lane="",
                observed_at=datetime.now(timezone.utc),
            ),
        ]
    )
    test_db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        yield test_db

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/listing-history/changed-field-count")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["bands"]
        assert next(
            item["listing_count"]
            for item in payload["bands"]
            if item["band"] == "4+"
        ) == 1
        assert payload["total_listings"] == 4

    print("PASS")