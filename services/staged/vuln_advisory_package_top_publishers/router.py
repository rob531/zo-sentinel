"""HTTP surface for vulnerability advisory package rankings."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory

from .logic import top_packages

router = APIRouter(prefix="/api", tags=["vuln-advisories"])


class PackageSummary(BaseModel):
    ecosystem: str
    package: str
    count: int
    max_severity: str
    max_severity_rank: int
    latest_published_at: str


class TopPackagesResponse(BaseModel):
    limit: int
    packages: list[PackageSummary]


def _field(item: Any, name: str) -> Any:
    if isinstance(item, Mapping):
        return item[name]
    return getattr(item, name)


def _iso_timestamp(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


@router.get(
    "/vuln-advisories/top-packages",
    response_model=TopPackagesResponse,
)
def get_top_packages(
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_session),
) -> TopPackagesResponse:
    rows = top_packages(db, limit=limit)
    packages = [
        PackageSummary(
            ecosystem=str(_field(row, "ecosystem") or "unknown"),
            package=str(_field(row, "package") or "unknown"),
            count=int(_field(row, "count")),
            max_severity=str(_field(row, "max_severity") or "unknown"),
            max_severity_rank=int(_field(row, "max_severity_rank")),
            latest_published_at=_iso_timestamp(_field(row, "latest_published_at")),
        )
        for row in rows
    ]
    return TopPackagesResponse(limit=limit, packages=packages)


def _run_contract() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as session:
        session.add_all(
            [
                VulnAdvisory(
                    id="contract-lodash-critical",
                    feed="contract",
                    summary="Critical lodash advisory",
                    severity="critical",
                    ecosystem="npm",
                    package="lodash",
                    affected_ranges=[],
                    aliases=[],
                    source_url="https://example.test/lodash-critical",
                    published_at=datetime(2025, 1, 3, 12, 0, 0),
                    fetched_at=datetime(2025, 1, 3, 12, 1, 0),
                    identities=[],
                    content_hash="contract-lodash-critical",
                ),
                VulnAdvisory(
                    id="contract-lodash-medium",
                    feed="contract",
                    summary="Medium lodash advisory",
                    severity="medium",
                    ecosystem="npm",
                    package="lodash",
                    affected_ranges=[],
                    aliases=[],
                    source_url="https://example.test/lodash-medium",
                    published_at=datetime(2025, 1, 2, 12, 0, 0),
                    fetched_at=datetime(2025, 1, 2, 12, 1, 0),
                    identities=[],
                    content_hash="contract-lodash-medium",
                ),
                VulnAdvisory(
                    id="contract-requests-high",
                    feed="contract",
                    summary="High requests advisory",
                    severity="high",
                    ecosystem="pypi",
                    package="requests",
                    affected_ranges=[],
                    aliases=[],
                    source_url="https://example.test/requests-high",
                    published_at=datetime(2025, 1, 1, 12, 0, 0),
                    fetched_at=datetime(2025, 1, 1, 12, 1, 0),
                    identities=[],
                    content_hash="contract-requests-high",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get(
            "/api/vuln-advisories/top-packages",
            params={"limit": 25},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["packages"][0]["package"] == "lodash"
        assert payload["packages"][0]["count"] == 2
        assert payload["packages"][0]["max_severity_rank"] == 4
        assert len(payload["packages"]) == 2

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _run_contract()