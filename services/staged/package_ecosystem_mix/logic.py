"""Logic and FastAPI surface for package ecosystem mix reporting."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance, McpServerRegistry


class EcosystemMixItem(BaseModel):
    ecosystem: str
    server_count: int
    package_count: int
    attested_count: int
    unverified_count: int
    attestation_coverage_pct: float


class RiskTierMixItem(BaseModel):
    risk_tier: str
    count: int


class EcosystemMixResponse(BaseModel):
    days: int
    ecosystem_mix: List[EcosystemMixItem]
    risk_tier_mix: List[RiskTierMixItem]
    total_servers: int
    total_packages: int


def build_ecosystem_mix(
    db: Session,
    days: int = 90,
    ecosystem: Optional[str] = None,
) -> Dict:
    """Aggregate provenance and distinct assessed servers by ecosystem."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    statement = (
        select(McpPackageProvenance, McpServerRegistry)
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == McpPackageProvenance.server_id,
        )
        .where(McpPackageProvenance.checked_at >= cutoff)
    )
    if ecosystem is not None:
        statement = statement.where(McpPackageProvenance.ecosystem == ecosystem)

    rows = db.execute(statement).all()

    ecosystems: Dict[str, Dict] = {}
    risk_servers: Dict[str, set] = {}
    total_server_ids: set = set()

    for provenance, registry in rows:
        ecosystem_name = provenance.ecosystem or "unknown"
        aggregate = ecosystems.setdefault(
            ecosystem_name,
            {
                "server_ids": set(),
                "package_count": 0,
                "attested_count": 0,
                "unverified_count": 0,
            },
        )
        aggregate["server_ids"].add(registry.server_id)
        aggregate["package_count"] += 1
        if bool(provenance.attestation):
            aggregate["attested_count"] += 1
        else:
            aggregate["unverified_count"] += 1

        tier = registry.risk_tier or "unknown"
        risk_servers.setdefault(tier, set()).add(registry.server_id)
        total_server_ids.add(registry.server_id)

    ecosystem_mix = []
    for ecosystem_name in sorted(ecosystems):
        aggregate = ecosystems[ecosystem_name]
        package_count = aggregate["package_count"]
        coverage = (
            round(aggregate["attested_count"] * 100.0 / package_count, 2)
            if package_count
            else 0.0
        )
        ecosystem_mix.append(
            {
                "ecosystem": ecosystem_name,
                "server_count": len(aggregate["server_ids"]),
                "package_count": package_count,
                "attested_count": aggregate["attested_count"],
                "unverified_count": aggregate["unverified_count"],
                "attestation_coverage_pct": coverage,
            }
        )

    risk_tier_mix = [
        {"risk_tier": tier, "count": len(risk_servers[tier])}
        for tier in sorted(risk_servers)
    ]

    return {
        "days": days,
        "ecosystem_mix": ecosystem_mix,
        "risk_tier_mix": risk_tier_mix,
        "total_servers": len(total_server_ids),
        "total_packages": len(rows),
    }


router = APIRouter(prefix="/api")


@router.get("/supply-chain/ecosystem-mix", response_model=EcosystemMixResponse)
def ecosystem_mix(
    days: int = Query(90, ge=0),
    ecosystem: Optional[str] = Query(None),
    db: Session = Depends(get_session),
) -> Dict:
    return build_ecosystem_mix(db, days=days, ecosystem=ecosystem)


app = FastAPI()
app.include_router(router)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    McpPackageProvenance.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = session_factory()

    now = datetime.now(timezone.utc)
    session.add_all(
        [
            McpServerRegistry(server_id="srv-1", name="One", risk_tier="low"),
            McpServerRegistry(server_id="srv-2", name="Two", risk_tier="medium"),
            McpServerRegistry(server_id="srv-3", name="Three", risk_tier="high"),
        ]
    )
    session.add_all(
        [
            McpPackageProvenance(
                server_id="srv-1",
                ecosystem="npm",
                package="alpha",
                package_version="1.0.0",
                attestation=True,
                trail="signed",
                source="registry",
                checked_at=now,
            ),
            McpPackageProvenance(
                server_id="srv-1",
                ecosystem="npm",
                package="beta",
                package_version="2.0.0",
                attestation=False,
                trail=None,
                source="registry",
                checked_at=now,
            ),
            McpPackageProvenance(
                server_id="srv-2",
                ecosystem="npm",
                package="gamma",
                package_version="3.0.0",
                attestation=True,
                trail="signed",
                source="registry",
                checked_at=now,
            ),
            McpPackageProvenance(
                server_id="srv-3",
                ecosystem="pypi",
                package="delta",
                package_version="4.0.0",
                attestation=False,
                trail=None,
                source="registry",
                checked_at=now,
            ),
        ]
    )
    session.commit()

    def override_get_session():
        yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/supply-chain/ecosystem-mix")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["ecosystem_mix"]) == 2
        npm = next(item for item in payload["ecosystem_mix"] if item["ecosystem"] == "npm")
        assert npm["attestation_coverage_pct"] > 0
        assert payload["total_packages"] == 4

    print("PASS")