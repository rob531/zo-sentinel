"""HTTP surface for the package provenance attestation profile service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import attestation_profile
except ImportError:
    from .logic import get_attestation_profile as attestation_profile

router = APIRouter(
    prefix="/api/provenance",
    tags=["package-provenance-attestation-profile"],
)


class AttestationProfileEntry(BaseModel):
    ecosystem: str
    package: str
    total_rows: int
    attested_rows: int
    attested_pct: float
    distinct_repo_urls: int
    distinct_trail_key_counts: int


class AttestationProfileResponse(BaseModel):
    ecosystems: list[AttestationProfileEntry]


@router.get(
    "/attestation-profile",
    response_model=AttestationProfileResponse,
)
def get_attestation_profile(
    db: Session = Depends(get_session),
) -> AttestationProfileResponse:
    result = attestation_profile(db)
    ecosystems = result.get("ecosystems", []) if isinstance(result, dict) else result
    return AttestationProfileResponse(
        ecosystems=[AttestationProfileEntry.model_validate(row) for row in ecosystems]
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        yield object()

    test_app.dependency_overrides[get_session] = override_get_session

    original_attestation_profile = attestation_profile

    def fixture_attestation_profile(db):
        return {
            "ecosystems": [
                {
                    "ecosystem": "npm",
                    "package": "example-package",
                    "total_rows": 4,
                    "attested_rows": 2,
                    "attested_pct": 50.0,
                    "distinct_repo_urls": 2,
                    "distinct_trail_key_counts": 3,
                }
            ]
        }

    try:
        globals()["attestation_profile"] = fixture_attestation_profile
        response = TestClient(test_app).get("/api/provenance/attestation-profile")
        assert response.status_code == 200
        payload = response.json()
        assert payload["ecosystems"][0]["attested_pct"] == 50
        assert payload["ecosystems"][0]["distinct_repo_urls"] == 2
    finally:
        globals()["attestation_profile"] = original_attestation_profile

    print("PASS")