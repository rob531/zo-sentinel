"""Attestation coverage computation and endpoint for package provenance data."""

from __future__ import annotations

from typing import Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance


router = APIRouter()


class EcosystemAttestationMix(BaseModel):
    ecosystem: str
    total: int
    attested: int
    unattested: int
    attested_pct: float


class AttestationMixResponse(BaseModel):
    total: int
    ecosystems: List[EcosystemAttestationMix]


def attestation_mix(
    db: Session, ecosystem: Optional[str] = None
) -> AttestationMixResponse:
    """Compute attestation coverage by ecosystem using one grouped ORM query."""
    normalized_attestation = func.lower(
        func.trim(McpPackageProvenance.attestation)
    )
    is_attested = and_(
        McpPackageProvenance.attestation.is_not(None),
        func.trim(McpPackageProvenance.attestation) != "",
        normalized_attestation.notin_(("none", "unknown", "null")),
    )

    statement = select(
        McpPackageProvenance.ecosystem,
        func.count().label("total"),
        func.sum(case((is_attested, 1), else_=0)).label("attested"),
    ).group_by(McpPackageProvenance.ecosystem)

    if ecosystem is not None:
        statement = statement.where(McpPackageProvenance.ecosystem == ecosystem)

    rows = db.execute(statement).all()
    ecosystems: List[EcosystemAttestationMix] = []
    total = 0

    for ecosystem_name, ecosystem_total, attested_total in rows:
        ecosystem_total = int(ecosystem_total or 0)
        attested_total = int(attested_total or 0)
        total += ecosystem_total
        ecosystems.append(
            EcosystemAttestationMix(
                ecosystem=ecosystem_name or "",
                total=ecosystem_total,
                attested=attested_total,
                unattested=ecosystem_total - attested_total,
                attested_pct=round(
                    attested_total * 100.0 / ecosystem_total, 2
                )
                if ecosystem_total
                else 0.0,
            )
        )

    ecosystems.sort(key=lambda item: (-item.total, item.ecosystem))
    return AttestationMixResponse(total=total, ecosystems=ecosystems)


@router.get(
    "/provenance/attestation-mix",
    response_model=AttestationMixResponse,
)
def get_attestation_mix(
    ecosystem: Optional[str] = None,
    db: Session = Depends(get_session),
) -> AttestationMixResponse:
    return attestation_mix(db, ecosystem)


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
    McpPackageProvenance.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)
    test_db = TestSession()

    test_db.add_all(
        [
            McpPackageProvenance(
                server_id="server-1",
                ecosystem="npm",
                package="attested-package",
                attestation="sigstore",
            ),
            McpPackageProvenance(
                server_id="server-1",
                ecosystem="npm",
                package="unattested-package",
                attestation="none",
            ),
            McpPackageProvenance(
                server_id="server-2",
                ecosystem="pypi",
                package="attested-python-package",
                attestation="sigstore",
            ),
        ]
    )
    test_db.commit()

    test_app = FastAPI()
    test_app.include_router(router, prefix="/api")
    test_app.dependency_overrides[get_session] = lambda: test_db

    with TestClient(test_app) as client:
        response = client.get("/api/provenance/attestation-mix")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert body["ecosystems"][0]["ecosystem"] == "npm"
    assert body["ecosystems"][0]["total"] == 2
    assert body["ecosystems"][0]["attested"] == 1
    assert body["ecosystems"][0]["unattested"] == 1
    assert body["ecosystems"][0]["attested_pct"] == 50.0
    assert body["ecosystems"][1]["ecosystem"] == "pypi"
    assert body["ecosystems"][1]["attested"] == 1
    assert body["ecosystems"][1]["unattested"] == 0

    test_db.close()
    test_engine.dispose()
    print("PASS")