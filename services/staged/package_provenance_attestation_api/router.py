"""HTTP surface for package provenance attestation reporting."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance

try:
    from .logic import get_attestation_mix as _attestation_mix
except ImportError:
    try:
        from .logic import attestation_mix as _attestation_mix
    except ImportError:
        from .logic import provenance_attestation_mix as _attestation_mix

router = APIRouter(prefix="/api/provenance", tags=["provenance"])


class ProvenanceEcosystemRow(BaseModel):
    ecosystem: str
    packages: int
    servers: int
    with_attestation: int
    with_repo_url: int
    with_trail: int
    attestation_rate: float
    median_age_days: float | None


class ProvenanceServerRef(BaseModel):
    server_id: str
    packages: int


class ProvenanceAttestationResponse(BaseModel):
    generated_at: datetime
    ecosystems: list[ProvenanceEcosystemRow]
    top_servers: list[ProvenanceServerRef]
    total_rows: int


@router.get(
    "/attestation-mix",
    response_model=ProvenanceAttestationResponse,
)
def get_attestation_mix(
    ecosystem: str | None = None,
    db: Session = Depends(get_session),
) -> ProvenanceAttestationResponse:
    result = _attestation_mix(db, ecosystem=ecosystem or None)
    if isinstance(result, dict):
        payload: dict[str, Any] = result
    elif hasattr(result, "model_dump"):
        payload = result.model_dump()
    else:
        payload = vars(result)
    return ProvenanceAttestationResponse(**payload)


if __name__ == "__main__":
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
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with TestSession() as db:
        db.add_all(
            [
                McpPackageProvenance(
                    server_id="server-alpha",
                    ecosystem="alpha",
                    package="alpha-one",
                    package_version="1.0.0",
                    listing_url="https://example.test/alpha-one",
                    repo_url="https://example.test/alpha-one",
                    attestation="sig:alpha-one",
                    trail="registry,github",
                    source="contract",
                    checked_at=now - timedelta(days=1),
                ),
                McpPackageProvenance(
                    server_id="server-alpha",
                    ecosystem="alpha",
                    package="alpha-two",
                    package_version="2.0.0",
                    listing_url="https://example.test/alpha-two",
                    repo_url="https://example.test/alpha-two",
                    attestation="",
                    trail="registry",
                    source="contract",
                    checked_at=now - timedelta(days=2),
                ),
                McpPackageProvenance(
                    server_id="server-alpha",
                    ecosystem="alpha",
                    package="alpha-three",
                    package_version="3.0.0",
                    listing_url="https://example.test/alpha-three",
                    repo_url="",
                    attestation="sig:alpha-three",
                    trail="github",
                    source="contract",
                    checked_at=now - timedelta(days=4),
                ),
                McpPackageProvenance(
                    server_id="server-beta",
                    ecosystem="beta",
                    package="beta-one",
                    package_version="1.0.0",
                    listing_url="https://example.test/beta-one",
                    repo_url="https://example.test/beta-one",
                    attestation=None,
                    trail="registry",
                    source="contract",
                    checked_at=now - timedelta(days=5),
                ),
            ]
        )
        db.commit()

        test_app = FastAPI()
        test_app.include_router(router)

        def override_get_session():
            with TestSession() as session:
                yield session

        test_app.dependency_overrides[get_session] = override_get_session

        with TestClient(test_app) as client:
            response = client.get("/api/provenance/attestation-mix")
            assert response.status_code == 200
            body = response.json()
            assert len(body["ecosystems"]) == 2
            ecosystems = {row["ecosystem"]: row for row in body["ecosystems"]}
            assert ecosystems["alpha"]["with_attestation"] == 2
            assert ecosystems["beta"]["with_attestation"] == 0
            assert 0 <= ecosystems["alpha"]["attestation_rate"] <= 1
            assert 0 <= ecosystems["beta"]["attestation_rate"] <= 1
            assert body["total_rows"] == 4

    print("PASS")