"""HTTP surface for vulnerability advisory affected-range expansion."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory

from .logic import get_affected_range_expansion

router = APIRouter(
    prefix="/api/vuln-advisories/affected-range-expansion",
    tags=["vuln-advisories"],
)


class ShapeCount(BaseModel):
    shape: str
    count: int


class EcosystemCount(BaseModel):
    ecosystem: str
    advisories: int


class PackageCount(BaseModel):
    package: str
    count: int


class AffectedRangeExpansionResponse(BaseModel):
    advisories: int
    total_ranges: int
    by_shape: list[ShapeCount]
    by_ecosystem: list[EcosystemCount]
    top_packages: list[PackageCount]


@router.get("", response_model=AffectedRangeExpansionResponse)
def get_affected_range_expansion_route(
    db: Session = Depends(get_session),
) -> AffectedRangeExpansionResponse:
    result = get_affected_range_expansion(db)
    return AffectedRangeExpansionResponse.model_validate(result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return self

        def all(self):
            return self._rows

        def mappings(self):
            return self

    class _Store:
        def __init__(self, rows):
            self._rows = rows

        def execute(self, statement):
            return _Result(self._rows)

        def scalars(self, statement):
            return _Result(self._rows)

        def query(self, model):
            return self._rows

    rows = [
        VulnAdvisory(
            id=9001,
            feed="contract",
            summary="exact",
            severity="medium",
            ecosystem="npm",
            package="contract-exact",
            affected_ranges=["1.2.3"],
            source_url="https://example.invalid/exact",
        ),
        VulnAdvisory(
            id=9002,
            feed="contract",
            summary="range",
            severity="medium",
            ecosystem="npm",
            package="contract-range",
            affected_ranges=[{"version": ">=1.0.0,<2.0.0"}],
            source_url="https://example.invalid/range",
        ),
        VulnAdvisory(
            id=9003,
            feed="contract",
            summary="ecosystem pair",
            severity="medium",
            ecosystem="npm",
            package="contract-ecosystem",
            affected_ranges=[{"npm": "<2.0.0"}],
            source_url="https://example.invalid/ecosystem",
        ),
        VulnAdvisory(
            id=9004,
            feed="contract",
            summary="malformed",
            severity="medium",
            ecosystem="npm",
            package="contract-malformed",
            affected_ranges=["malformed-range"],
            source_url="https://example.invalid/malformed",
        ),
    ]

    that_app = FastAPI()
    that_app.include_router(router)
    store = _Store(rows)
    that_app.dependency_overrides[get_session] = lambda: store

    response = TestClient(that_app).get(
        "/api/vuln-advisories/affected-range-expansion"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["advisories"] == 4
    assert payload["total_ranges"] == 4
    assert {item["shape"]: item["count"] for item in payload["by_shape"]} == {
        "exact": 1,
        "range": 1,
        "ecosystem_pair": 1,
        "unknown": 1,
    }
    assert any(item["ecosystem"] == "npm" for item in payload["by_ecosystem"])
    print("PASS")