"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink

from .logic import profile_match_values

router = APIRouter(prefix="/api/vuln-links", tags=["vuln-links"])


class MatchValueShape(BaseModel):
    match_basis: str
    links: int
    distinct_values: int
    min_len: int
    max_len: int
    mean_len: float
    with_operator: int
    with_wildcard: int


class MatchValueShapeTotals(BaseModel):
    links: int
    distinct_values: int


class MatchValueShapeResponse(BaseModel):
    bases: list[MatchValueShape]
    totals: MatchValueShapeTotals
    generated_at: str


@router.get("/match-value-shape", response_model=MatchValueShapeResponse)
def get_match_value_shape(
    db: Session = Depends(get_session),
) -> MatchValueShapeResponse:
    links = db.scalars(select(VulnLink)).all()
    rows = [
        {
            "id": link.id,
            "advisory_id": link.advisory_id,
            "server_id": link.server_id,
            "match_basis": link.match_basis,
            "match_value": link.match_value,
            "match_confidence": link.match_confidence,
            "linked_at": link.linked_at,
        }
        for link in links
    ]
    result = profile_match_values(rows)
    result.setdefault(
        "generated_at",
        datetime.now(timezone.utc).isoformat(),
    )
    return MatchValueShapeResponse(**result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine)()

    testing_session.add_all(
        [
            VulnLink(
                advisory_id=1,
                server_id=1,
                match_basis="version",
                match_value=">=1.2.3",
                match_confidence=0.95,
            ),
            VulnLink(
                advisory_id=1,
                server_id=2,
                match_basis="version",
                match_value="1.2.3",
                match_confidence=0.90,
            ),
            VulnLink(
                advisory_id=2,
                server_id=1,
                match_basis="package",
                match_value="2.*",
                match_confidence=0.85,
            ),
        ]
    )
    testing_session.commit()

    local_app = FastAPI()
    local_app.include_router(router)
    local_app.dependency_overrides[get_session] = lambda: testing_session

    response = TestClient(local_app).get("/api/vuln-links/match-value-shape")
    assert response.status_code == 200
    payload = response.json()
    assert payload["totals"]["links"] == 3
    version_row = next(
        row for row in payload["bases"] if row["match_basis"] == "version"
    )
    package_row = next(
        row for row in payload["bases"] if row["match_basis"] == "package"
    )
    assert version_row["with_operator"] == 1
    assert package_row["with_wildcard"] == 1
    print("PASS")