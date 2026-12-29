"""HTTP surface for package provenance ecosystem mix endpoints."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance

from .logic import provenance_ecosystem_mix

router = APIRouter(
    prefix="/api",
    tags=["package-provenance"],
)


class EcosystemProvenanceMix(BaseModel):
    ecosystem: str
    servers: int
    attestation_ratio: float
    latest_checked_at: Optional[datetime]


class ProvenanceEcosystemMixResponse(BaseModel):
    total_servers: int
    ecosystems: list[EcosystemProvenanceMix]


@router.get(
    "/supply-chain/provenance-ecosystem-mix",
    response_model=ProvenanceEcosystemMixResponse,
)
def get_provenance_ecosystem_mix(
    db: Session = Depends(get_session),
) -> ProvenanceEcosystemMixResponse:
    return ProvenanceEcosystemMixResponse(**provenance_ecosystem_mix(db))


def _self_test() -> None:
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
    McpPackageProvenance.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as session:
        session.add_all(
            [
                McpPackageProvenance(
                    server_id="npm-server-1",
                    ecosystem="npm",
                    package="package-one",
                    package_version="1.0.0",
                    listing_url="https://registry.npmjs.org/package-one",
                    repo_url="https://github.com/example/package-one",
                    attestation="verified",
                    trail="registry",
                    source="npm",
                    checked_at=datetime(2026, 1, 3, 12, 0, 0),
                ),
                McpPackageProvenance(
                    server_id="npm-server-2",
                    ecosystem="npm",
                    package="package-two",
                    package_version="2.0.0",
                    listing_url="https://registry.npmjs.org/package-two",
                    repo_url="https://github.com/example/package-two",
                    attestation="verified",
                    trail="registry",
                    source="npm",
                    checked_at=datetime(2026, 1, 2, 12, 0, 0),
                ),
                McpPackageProvenance(
                    server_id="npm-server-3",
                    ecosystem="npm",
                    package="package-three",
                    package_version="3.0.0",
                    listing_url="https://registry.npmjs.org/package-three",
                    repo_url="https://github.com/example/package-three",
                    attestation="verified",
                    trail="registry",
                    source="npm",
                    checked_at=datetime(2026, 1, 1, 12, 0, 0),
                ),
                McpPackageProvenance(
                    server_id="pypi-server-1",
                    ecosystem="pypi",
                    package="package-four",
                    package_version="4.0.0",
                    listing_url="https://pypi.org/project/package-four",
                    repo_url="https://github.com/example/package-four",
                    attestation=None,
                    trail="registry",
                    source="pypi",
                    checked_at=datetime(2026, 1, 4, 12, 0, 0),
                ),
                McpPackageProvenance(
                    server_id="pypi-server-2",
                    ecosystem="pypi",
                    package="package-five",
                    package_version="5.0.0",
                    listing_url="https://pypi.org/project/package-five",
                    repo_url="https://github.com/example/package-five",
                    attestation=None,
                    trail="registry",
                    source="pypi",
                    checked_at=datetime(2026, 1, 5, 12, 0, 0),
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
        response = client.get("/api/supply-chain/provenance-ecosystem-mix")
        response.raise_for_status()
        payload = response.json()

    assert payload["total_servers"] == 5
    npm = next(item for item in payload["ecosystems"] if item["ecosystem"] == "npm")
    pypi = next(item for item in payload["ecosystems"] if item["ecosystem"] == "pypi")
    assert npm["servers"] == 3
    assert npm["attestation_ratio"] == 1.0
    assert pypi["servers"] == 2
    assert pypi["attestation_ratio"] == 0.0
    print("PASS")


if __name__ == "__main__":
    _self_test()