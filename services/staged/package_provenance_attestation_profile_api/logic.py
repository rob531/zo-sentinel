"""Data and computation layer for package provenance attestation profiles."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import case, create_engine, distinct, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpPackageProvenance


class EcosystemAttestationProfile(BaseModel):
    ecosystem: str
    total: int
    distinct_packages: int
    attested: int
    repo_linked: int
    attested_pct: float
    recent_servers: List[str]


class AttestationProfileTotals(BaseModel):
    rows: int
    attested: int
    packages: int


class AttestationProfileResponse(BaseModel):
    ecosystems: List[EcosystemAttestationProfile]
    totals: AttestationProfileTotals


router = APIRouter()


def get_attestation_profile(db: Session = Depends(get_session)) -> AttestationProfileResponse:
    """Build package supply-chain attestation coverage by ecosystem."""
    attested_condition = (
        McpPackageProvenance.attestation.is_not(None)
        & (McpPackageProvenance.attestation != "")
    )
    repo_linked_condition = (
        McpPackageProvenance.repo_url.is_not(None)
        & (McpPackageProvenance.repo_url != "")
    )

    aggregate_rows = db.execute(
        select(
            McpPackageProvenance.ecosystem,
            func.count().label("total"),
            func.count(distinct(McpPackageProvenance.package)).label(
                "distinct_packages"
            ),
            func.sum(case((attested_condition, 1), else_=0)).label("attested"),
            func.sum(case((repo_linked_condition, 1), else_=0)).label("repo_linked"),
        )
        .group_by(McpPackageProvenance.ecosystem)
        .order_by(McpPackageProvenance.ecosystem)
    ).all()

    ecosystems: list[EcosystemAttestationProfile] = []
    total_rows = 0
    total_attested = 0
    total_packages = 0

    for ecosystem, total, distinct_packages, attested, repo_linked in aggregate_rows:
        total = int(total or 0)
        distinct_packages = int(distinct_packages or 0)
        attested = int(attested or 0)
        repo_linked = int(repo_linked or 0)

        recent_rows = db.execute(
            select(McpPackageProvenance.server_id)
            .where(McpPackageProvenance.ecosystem == ecosystem)
            .order_by(
                McpPackageProvenance.checked_at.desc(),
                McpPackageProvenance.id.desc(),
            )
            .limit(10)
        ).all()

        ecosystems.append(
            EcosystemAttestationProfile(
                ecosystem=str(ecosystem),
                total=total,
                distinct_packages=distinct_packages,
                attested=attested,
                repo_linked=repo_linked,
                attested_pct=(attested / total * 100.0) if total else 0.0,
                recent_servers=[str(row[0]) for row in recent_rows],
            )
        )
        total_rows += total
        total_attested += attested
        total_packages += distinct_packages

    totals = AttestationProfileTotals(
        rows=total_rows,
        attested=total_attested,
        packages=total_packages,
    )
    return AttestationProfileResponse(ecosystems=ecosystems, totals=totals)


@router.get(
    "/provenance/attestation-profile",
    response_model=AttestationProfileResponse,
)
def attestation_profile(
    profile: AttestationProfileResponse = Depends(get_attestation_profile),
) -> AttestationProfileResponse:
    return profile


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpPackageProvenance.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app = FastAPI()
    that_app.include_router(router, prefix="/api")
    that_app.dependency_overrides[get_session] = override_get_session

    now = datetime.now(timezone.utc)
    with session_factory() as session:
        session.add_all(
            [
                McpPackageProvenance(
                    server_id="server-alpha",
                    ecosystem="npm",
                    package="alpha",
                    package_version="1.0.0",
                    listing_url="https://example.test/alpha",
                    repo_url="https://github.com/example/alpha",
                    attestation="sigstore",
                    trail="seed",
                    source="test",
                    checked_at=now,
                ),
                McpPackageProvenance(
                    server_id="server-beta",
                    ecosystem="npm",
                    package="beta",
                    package_version="2.0.0",
                    listing_url="https://example.test/beta",
                    repo_url=None,
                    attestation=None,
                    trail="seed",
                    source="test",
                    checked_at=now,
                ),
                McpPackageProvenance(
                    server_id="server-gamma",
                    ecosystem="pypi",
                    package="gamma",
                    package_version="3.0.0",
                    listing_url="https://example.test/gamma",
                    repo_url=None,
                    attestation=None,
                    trail="seed",
                    source="test",
                    checked_at=now,
                ),
            ]
        )
        session.commit()

    response = TestClient(that_app).get("/api/provenance/attestation-profile")
    assert response.status_code == 200
    body = response.json()
    assert len(body["ecosystems"]) == 2
    npm = next(item for item in body["ecosystems"] if item["ecosystem"] == "npm")
    assert npm["attested"] == 1
    assert body["totals"]["rows"] == 3
    print("PASS")


if __name__ == "__main__":
    _self_test()