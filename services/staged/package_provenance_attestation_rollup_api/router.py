"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:  # canonical implementation lives in logic.py
    from .logic import coverage_rollup
except ImportError:  # pragma: no cover - standalone execution without logic.py
    coverage_rollup = None  # type: ignore[assignment]

router = APIRouter(prefix="/api/provenance", tags=["provenance"])


class EcosystemCoverage(BaseModel):
    ecosystem: str
    total: int
    with_attestation: int
    with_repo_url: int
    with_trail: int
    coverage_pct: float


class CoverageResponse(BaseModel):
    total: int
    by_ecosystem: list[EcosystemCoverage]
    distinct_servers: int


@router.get("/coverage", response_model=CoverageResponse)
def get_provenance_coverage(db: Session = Depends(get_session)) -> CoverageResponse:
    payload = _coverage(db)
    return CoverageResponse(**payload)


def _coverage(db: Session) -> dict:
    if coverage_rollup is not None:
        return coverage_rollup(db)
    return _inline_coverage(db)


def _trail_has_content(value) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return value.strip() not in ("", "{}", "[]", "null")
    if isinstance(value, (dict, list, tuple, set)):
        return len(value) > 0
    return True


def _inline_coverage(db: Session) -> dict:
    from sqlalchemy import select

    from app.models import McpPackageProvenance

    rows = db.execute(select(McpPackageProvenance)).scalars().all()
    buckets: dict[str, dict] = {}
    servers: set = set()
    total = 0
    for row in rows:
        total += 1
        servers.add(row.server_id)
        ecosystem = row.ecosystem or ""
        bucket = buckets.setdefault(
            ecosystem,
            {
                "ecosystem": ecosystem,
                "total": 0,
                "with_attestation": 0,
                "with_repo_url": 0,
                "with_trail": 0,
            },
        )
        bucket["total"] += 1
        if row.attestation is not None and row.attestation.strip() != "":
            bucket["with_attestation"] += 1
        if row.repo_url is not None and row.repo_url.strip() != "":
            bucket["with_repo_url"] += 1
        if _trail_has_content(row.trail):
            bucket["with_trail"] += 1
    by_ecosystem = []
    for bucket in buckets.values():
        bucket["coverage_pct"] = (
            round(100.0 * bucket["with_attestation"] / bucket["total"], 2)
            if bucket["total"]
            else 0.0
        )
        by_ecosystem.append(bucket)
    by_ecosystem.sort(key=lambda b: (-b["total"], b["ecosystem"]))
    return {
        "total": total,
        "by_ecosystem": by_ecosystem,
        "distinct_servers": len(servers),
    }


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpPackageProvenance

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    McpPackageProvenance.__table__.create(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_factory() as session:
        session.add(
            McpPackageProvenance(
                server_id="srv-1",
                ecosystem="npm",
                package="alpha",
                package_version="1.0.0",
                listing_url="https://registry.npmjs.org/alpha",
                repo_url="https://github.com/example/alpha",
                attestation="sigstore:abc123",
                trail={"issuer": "sigstore", "subject": "alpha"},
                source="scan",
            )
        )
        session.add(
            McpPackageProvenance(
                server_id="srv-2",
                ecosystem="npm",
                package="beta",
                package_version="2.0.0",
                listing_url="https://registry.npmjs.org/beta",
                repo_url=None,
                attestation=None,
                trail=None,
                source="scan",
            )
        )
        session.add(
            McpPackageProvenance(
                server_id="srv-3",
                ecosystem="npm",
                package="gamma",
                package_version="3.0.0",
                listing_url="https://registry.npmjs.org/gamma",
                repo_url="",
                attestation="",
                trail={},
                source="scan",
            )
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: session_factory()

    client = TestClient(test_app)
    response = client.get("/api/provenance/coverage")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 3, body
    buckets = {b["ecosystem"]: b for b in body["by_ecosystem"]}
    npm = buckets["npm"]
    assert npm["total"] == 3, npm
    assert npm["with_attestation"] == 1, npm
    assert npm["with_repo_url"] == 1, npm
    assert npm["with_trail"] == 1, npm
    assert npm["coverage_pct"] == round(100.0 * 1 / 3, 2), npm
    assert body["distinct_servers"] == 3, body


if __name__ == "__main__":
    _self_test()
    print("PASS")