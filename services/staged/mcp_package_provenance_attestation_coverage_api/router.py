"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance, McpServerRegistry

try:
    from .logic import attestation_coverage as _attestation_coverage
except ImportError:
    try:
        from .logic import get_attestation_coverage as _attestation_coverage
    except ImportError:
        try:
            from .logic import compute_attestation_coverage as _attestation_coverage
        except ImportError:
            from .logic import build_attestation_coverage as _attestation_coverage


router = APIRouter(prefix="/api/provenance", tags=["provenance"])


class EcosystemCoverage(BaseModel):
    ecosystem: str
    total_rows: int
    attested_rows: int
    coverage_pct: float
    distinct_servers: int
    distinct_packages: int
    median_days_since_checked: float


class CoverageSummary(BaseModel):
    total_rows: int
    attested_rows: int
    coverage_pct: float
    distinct_servers: int


class AttestationCoverageResponse(BaseModel):
    generated_at: str
    summary: CoverageSummary
    by_ecosystem: list[EcosystemCoverage]


def _coverage_result(result: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if isinstance(result, dict):
        return result.get("summary", {}), result.get("by_ecosystem", [])
    if isinstance(result, (tuple, list)) and len(result) == 2:
        return result[0], result[1]
    if hasattr(result, "summary") and hasattr(result, "by_ecosystem"):
        return result.summary, result.by_ecosystem
    raise TypeError("invalid attestation coverage result")


@router.get(
    "/attestation-coverage",
    response_model=AttestationCoverageResponse,
)
def get_attestation_coverage(
    db: Session = Depends(get_session),
) -> AttestationCoverageResponse:
    summary, by_ecosystem = _coverage_result(_attestation_coverage(db))
    return AttestationCoverageResponse(
        generated_at=datetime.now(timezone.utc).isoformat(),
        summary=CoverageSummary(**summary),
        by_ecosystem=[EcosystemCoverage(**item) for item in by_ecosystem],
    )


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    McpServerRegistry.__table__.create(engine)
    McpPackageProvenance.__table__.create(engine)

    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(server_id="npm-1", name="npm server one"),
                McpServerRegistry(server_id="npm-2", name="npm server two"),
                McpServerRegistry(server_id="pypi-1", name="pypi server"),
            ]
        )
        session.add_all(
            [
                McpPackageProvenance(
                    server_id="npm-1",
                    ecosystem="npm",
                    package="package-one",
                    package_version="1.0.0",
                    attestation="sigstore",
                    trail="npm",
                    checked_at=now - timedelta(days=2),
                ),
                McpPackageProvenance(
                    server_id="npm-2",
                    ecosystem="npm",
                    package="package-two",
                    package_version="2.0.0",
                    attestation=None,
                    trail="npm",
                    checked_at=now - timedelta(days=4),
                ),
                McpPackageProvenance(
                    server_id="pypi-1",
                    ecosystem="pypi",
                    package="package-three",
                    package_version="3.0.0",
                    attestation="sigstore",
                    trail="pypi",
                    checked_at=now - timedelta(days=6),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/provenance/attestation-coverage")
    assert response.status_code == 200
    payload = response.json()
    assert payload["summary"]["total_rows"] == 3
    npm = next(
        item for item in payload["by_ecosystem"] if item["ecosystem"] == "npm"
    )
    assert npm["coverage_pct"] == 50.0
    assert len(payload["by_ecosystem"]) == 2
    print("PASS")