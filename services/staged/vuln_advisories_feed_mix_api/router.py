"""HTTP surface for the vulnerability advisory feed mix service."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory

from .logic import get_feed_mix

router = APIRouter(prefix="/api", tags=["advisories"])


class FeedMixResponse(BaseModel):
    total: int
    by_feed: list[dict[str, Any]]
    by_severity: list[dict[str, Any]]
    by_ecosystem: list[dict[str, Any]]
    unmapped_identities: int
    median_fetch_lag_hours: float


def _normalize_feed_mix(result: Any) -> dict[str, Any]:
    if hasattr(result, "model_dump"):
        result = result.model_dump()
    elif hasattr(result, "_asdict"):
        result = result._asdict()
    elif not isinstance(result, dict):
        result = dict(result)

    return {
        "total": int(result["total"]),
        "by_feed": [
            {"feed": str(item["feed"]), "count": int(item["count"])}
            for item in result["by_feed"]
        ],
        "by_severity": [
            {"severity": str(item["severity"]), "count": int(item["count"])}
            for item in result["by_severity"]
        ],
        "by_ecosystem": [
            {"ecosystem": str(item["ecosystem"]), "count": int(item["count"])}
            for item in result["by_ecosystem"]
        ],
        "unmapped_identities": int(result["unmapped_identities"]),
        "median_fetch_lag_hours": float(result["median_fetch_lag_hours"]),
    }


@router.get("/advisories/feed-mix", response_model=FeedMixResponse)
def get_advisories_feed_mix(
    db: Session = Depends(get_session),
) -> FeedMixResponse:
    return FeedMixResponse(**_normalize_feed_mix(get_feed_mix(db)))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    published_at = datetime.utcnow() - timedelta(hours=2)
    fetched_at = datetime.utcnow()
    rows = [
        VulnAdvisory(
            id=1,
            feed="osv",
            summary="Advisory 1",
            severity="high",
            ecosystem="pypi",
            package="package-a",
            affected_ranges=["<1.0.0"],
            aliases=["CVE-2024-0001"],
            source_url="https://example.test/1",
            published_at=published_at,
            fetched_at=fetched_at,
            identities=["GHSA-test-0001"],
            content_hash="hash-1",
        ),
        VulnAdvisory(
            id=2,
            feed="osv",
            summary="Advisory 2",
            severity="low",
            ecosystem="npm",
            package="package-b",
            affected_ranges=["<2.0.0"],
            aliases=["CVE-2024-0002"],
            source_url="https://example.test/2",
            published_at=published_at,
            fetched_at=fetched_at,
            identities=[],
            content_hash="hash-2",
        ),
        VulnAdvisory(
            id=3,
            feed="github",
            summary="Advisory 3",
            severity="high",
            ecosystem="pypi",
            package="package-c",
            affected_ranges=["<3.0.0"],
            aliases=["CVE-2024-0003"],
            source_url="https://example.test/3",
            published_at=published_at,
            fetched_at=fetched_at,
            identities=["GHSA-test-0003"],
            content_hash="hash-3",
        ),
        VulnAdvisory(
            id=4,
            feed="github",
            summary="Advisory 4",
            severity="low",
            ecosystem="npm",
            package="package-d",
            affected_ranges=["<4.0.0"],
            aliases=["CVE-2024-0004"],
            source_url="https://example.test/4",
            published_at=published_at,
            fetched_at=fetched_at,
            identities=["GHSA-test-0004"],
            content_hash="hash-4",
        ),
        VulnAdvisory(
            id=5,
            feed="github",
            summary="Advisory 5",
            severity="high",
            ecosystem="npm",
            package="package-e",
            affected_ranges=["<5.0.0"],
            aliases=["CVE-2024-0005"],
            source_url="https://example.test/5",
            published_at=published_at,
            fetched_at=fetched_at,
            identities=["GHSA-test-0005"],
            content_hash="hash-5",
        ),
    ]

    with TestSession() as test_db:
        test_db.add_all(rows)
        test_db.commit()

        test_app = FastAPI()
        test_app.include_router(router)

        def override_get_session():
            with TestSession() as db:
                yield db

        test_app.dependency_overrides[get_session] = override_get_session
        response = TestClient(test_app).get("/api/advisories/feed-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 5
        assert len(payload["by_feed"]) == 2
        assert sum(item["count"] for item in payload["by_feed"]) == 5
        assert len(payload["by_severity"]) == 2
        assert len(payload["by_ecosystem"]) == 2
        assert payload["unmapped_identities"] == 1
        assert payload["median_fetch_lag_hours"] >= 0

    print("PASS")