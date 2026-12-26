from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpPackageProvenance

from .logic import compute_ecosystem_coverage

router = APIRouter(prefix="/api/provenance", tags=["provenance"])


class EcosystemCoverage(BaseModel):
    ecosystem: str
    rows: int
    servers: int
    with_attestation: int
    with_repo_url: int
    latest_checked: str | None


class EcosystemCoverageResponse(BaseModel):
    total: int
    ecosystems: list[EcosystemCoverage]


@router.get("/ecosystem-coverage", response_model=EcosystemCoverageResponse)
def get_ecosystem_coverage(
    db: Session = Depends(get_session),
) -> EcosystemCoverageResponse:
    return EcosystemCoverageResponse(**compute_ecosystem_coverage(db))


if __name__ == "__main__":
    from datetime import datetime, timezone

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpPackageProvenance.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)()

    checked_at = datetime.now(timezone.utc)
    testing_session.add_all(
        [
            McpPackageProvenance(
                server_id="server-npm-1",
                ecosystem="npm",
                package="package-one",
                package_version="1.0.0",
                attestation="eyJhbGciOiJFUzI1NiJ9.e30.signature",
                checked_at=checked_at,
            ),
            McpPackageProvenance(
                server_id="server-npm-2",
                ecosystem="npm",
                package="package-two",
                package_version="2.0.0",
                repo_url="https://github.com/example/package-two",
                checked_at=checked_at,
            ),
            McpPackageProvenance(
                server_id="server-pypi-1",
                ecosystem="pypi",
                package="package-three",
                package_version="3.0.0",
                checked_at=checked_at,
            ),
        ]
    )
    testing_session.commit()

    def override_get_session():
        with testing_session:
            yield testing_session

    test_app = TestClient  # Keep FastAPI's TestClient import local to the self-test.
    from fastapi import FastAPI

    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_session] = override_get_session

    with test_app(application) as client:
        response = client.get("/api/provenance/ecosystem-coverage")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert len(payload["ecosystems"]) == 2

    npm = next(item for item in payload["ecosystems"] if item["ecosystem"] == "npm")
    assert npm["with_attestation"] == 1
    assert npm["latest_checked"] is not None
    datetime.fromisoformat(npm["latest_checked"].replace("Z", "+00:00"))

    print("PASS")