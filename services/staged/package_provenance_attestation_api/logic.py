"""Data and computation layer for the package provenance attestation API."""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance


def _has_value(value: Optional[str]) -> bool:
    return value is not None and value != ""


def _age_days(value: datetime, now: datetime) -> float:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return (now - value).total_seconds() / 86400.0


def compute_attestation_mix(
    db: Session, ecosystem: Optional[str] = None
) -> Dict[str, Any]:
    """Compute provenance attestation statistics for the selected ecosystems."""
    statement = select(
        McpPackageProvenance.ecosystem,
        McpPackageProvenance.package,
        McpPackageProvenance.server_id,
        McpPackageProvenance.attestation,
        McpPackageProvenance.repo_url,
        McpPackageProvenance.trail,
        McpPackageProvenance.checked_at,
    )
    if ecosystem is not None:
        statement = statement.where(McpPackageProvenance.ecosystem == ecosystem)

    rows = db.execute(statement).all()
    now = datetime.now(timezone.utc)
    grouped: Dict[str, List[Any]] = {}
    server_packages: Dict[str, set[str]] = {}

    for row in rows:
        ecosystem_name = row.ecosystem or "unknown"
        grouped.setdefault(ecosystem_name, []).append(row)
        server_packages.setdefault(row.server_id, set()).add(row.package)

    ecosystem_rows: List[Dict[str, Any]] = []
    for ecosystem_name in sorted(grouped):
        ecosystem_data = grouped[ecosystem_name]
        packages = {row.package for row in ecosystem_data}
        servers = {row.server_id for row in ecosystem_data}
        with_attestation = sum(
            1 for row in ecosystem_data if _has_value(row.attestation)
        )
        with_repo_url = sum(1 for row in ecosystem_data if _has_value(row.repo_url))
        with_trail = sum(1 for row in ecosystem_data if _has_value(row.trail))
        ages = [_age_days(row.checked_at, now) for row in ecosystem_data]
        ecosystem_rows.append(
            {
                "ecosystem": ecosystem_name,
                "packages": len(packages),
                "servers": len(servers),
                "with_attestation": with_attestation,
                "with_repo_url": with_repo_url,
                "with_trail": with_trail,
                "attestation_rate": (
                    with_attestation / len(ecosystem_data) if ecosystem_data else 0.0
                ),
                "median_age_days": float(median(ages)) if ages else 0.0,
            }
        )

    top_servers = sorted(
        (
            {
                "server_id": server_id,
                "packages": len(packages),
            }
            for server_id, packages in server_packages.items()
        ),
        key=lambda item: (-item["packages"], item["server_id"]),
    )[:10]

    return {
        "generated_at": now,
        "ecosystems": ecosystem_rows,
        "top_servers": top_servers,
        "total_rows": len(rows),
    }


def get_attestation_mix(
    db: Session, ecosystem: Optional[str] = None
) -> Dict[str, Any]:
    """Compatibility entry point for callers using the service's query name."""
    return compute_attestation_mix(db, ecosystem=ecosystem)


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
    McpPackageProvenance.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as db:
        db.add_all(
            [
                McpPackageProvenance(
                    ecosystem="npm",
                    package="alpha",
                    server_id="server-a",
                    attestation="sig",
                    repo_url="https://example.test/alpha",
                    trail="registry",
                    checked_at=datetime.now(timezone.utc),
                ),
                McpPackageProvenance(
                    ecosystem="npm",
                    package="beta",
                    server_id="server-a",
                    attestation="",
                    repo_url="https://example.test/beta",
                    trail="registry",
                    checked_at=datetime.now(timezone.utc),
                ),
                McpPackageProvenance(
                    ecosystem="npm",
                    package="gamma",
                    server_id="server-b",
                    attestation="sig",
                    repo_url="",
                    trail="registry",
                    checked_at=datetime.now(timezone.utc),
                ),
                McpPackageProvenance(
                    ecosystem="pypi",
                    package="delta",
                    server_id="server-c",
                    attestation="sig",
                    repo_url="https://example.test/delta",
                    trail="registry",
                    checked_at=datetime.now(timezone.utc),
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with SessionLocal() as db:
            yield db

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/provenance/attestation-mix")
    def attestation_mix(ecosystem: Optional[str] = None, db=Depends(get_session)):
        return compute_attestation_mix(db, ecosystem=ecosystem)

    response = TestClient(test_app).get(
        "/api/provenance/attestation-mix", params={"ecosystem": "npm"}
    )
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["ecosystems"]) == 1
    npm = payload["ecosystems"][0]
    assert npm["packages"] == 3
    assert npm["with_attestation"] == 2
    assert npm["with_repo_url"] == 2
    assert 0 <= npm["attestation_rate"] <= 1
    print("PASS")


if __name__ == "__main__":
    _self_test()