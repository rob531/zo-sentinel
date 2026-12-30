"""HTTP surface for advisory package-concentration analytics."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import VulnAdvisory

from .logic import compute_package_concentration

router = APIRouter(prefix="/api/advisories", tags=["advisories"])


class PackageConcentrationEntry(BaseModel):
    package: str
    ecosystem: str
    advisories: int
    critical: int
    high: int
    medium: int
    low: int
    distinct_feeds: int
    latest_published_at: str


class PackageConcentrationResponse(BaseModel):
    packages: list[PackageConcentrationEntry]
    total_advisories: int
    distinct_packages: int
    top_package_share: float


def _as_json_value(value: Any) -> Any:
    if value is None:
        return []
    return value


def _as_timestamp(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


@router.get(
    "/package-concentration",
    response_model=PackageConcentrationResponse,
)
def get_package_concentration(
    limit: int = 50,
    ecosystem: str | None = None,
    severity: str | None = None,
    db: Session = Depends(get_session),
) -> PackageConcentrationResponse:
    statement = select(
        VulnAdvisory.id,
        VulnAdvisory.feed,
        VulnAdvisory.summary,
        VulnAdvisory.severity,
        VulnAdvisory.ecosystem,
        VulnAdvisory.package,
        VulnAdvisory.affected_ranges,
        VulnAdvisory.aliases,
        VulnAdvisory.published_at,
        VulnAdvisory.fetched_at,
        VulnAdvisory.content_hash,
    )

    if ecosystem is not None:
        statement = statement.where(
            func.lower(func.coalesce(VulnAdvisory.ecosystem, "")) == ecosystem.lower()
        )
    if severity is not None:
        statement = statement.where(
            func.lower(func.coalesce(VulnAdvisory.severity, "")) == severity.lower()
        )

    result = db.execute(statement)
    rows: list[dict[str, Any]] = []
    for row in result:
        values = row._mapping
        rows.append(
            {
                "id": values["id"],
                "feed": values["feed"],
                "summary": values["summary"],
                "severity": values["severity"],
                "ecosystem": values["ecosystem"],
                "package": values["package"],
                "affected_ranges": _as_json_value(values["affected_ranges"]),
                "aliases": _as_json_value(values["aliases"]),
                "published_at": _as_timestamp(values["published_at"]),
                "fetched_at": _as_timestamp(values["fetched_at"]),
                "content_hash": values["content_hash"],
            }
        )

    return PackageConcentrationResponse(
        **compute_package_concentration(rows, limit=limit)
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    test_session = TestSession()

    now = datetime.now(timezone.utc)
    test_session.add_all(
        [
            VulnAdvisory(
                id=1,
                feed="test-feed",
                summary="requests advisory one",
                severity="high",
                ecosystem="PyPI",
                package="requests",
                affected_ranges=[{"introduced": "0"}],
                aliases=[],
                published_at=now,
                fetched_at=now,
                content_hash="hash-1",
                source_url="https://example.invalid/advisory/1",
            ),
            VulnAdvisory(
                id=2,
                feed="test-feed",
                summary="requests advisory two",
                severity="medium",
                ecosystem="PyPI",
                package="requests",
                affected_ranges=[{"introduced": "0"}],
                aliases=[],
                published_at=now,
                fetched_at=now,
                content_hash="hash-2",
                source_url="https://example.invalid/advisory/2",
            ),
            VulnAdvisory(
                id=3,
                feed="test-feed",
                summary="flask advisory",
                severity="high",
                ecosystem="PyPI",
                package="flask",
                affected_ranges=[{"introduced": "0"}],
                aliases=[],
                published_at=now,
                fetched_at=now,
                content_hash="hash-3",
                source_url="https://example.invalid/advisory/3",
            ),
            VulnAdvisory(
                id=4,
                feed="test-feed",
                summary="lodash advisory",
                severity="critical",
                ecosystem="npm",
                package="lodash",
                affected_ranges=[{"introduced": "0"}],
                aliases=[],
                published_at=now,
                fetched_at=now,
                content_hash="hash-4",
                source_url="https://example.invalid/advisory/4",
            ),
        ]
    )
    test_session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: test_session

    response = TestClient(test_app).get("/api/advisories/package-concentration")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_advisories"] == 4
    assert payload["distinct_packages"] == 3
    requests_entry = next(
        item for item in payload["packages"] if item["package"].lower() == "requests"
    )
    assert requests_entry["advisories"] == 2
    assert requests_entry["high"] == 1

    print("PASS")