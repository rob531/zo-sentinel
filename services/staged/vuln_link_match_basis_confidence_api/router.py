"""HTTP surface for vulnerability link match-basis confidence profiles."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink

from .logic import match_basis_profile

router = APIRouter(prefix="/api", tags=["vuln_link_match_basis_confidence_api"])


class MatchBasisProfileEntry(BaseModel):
    match_basis: str
    links: int
    servers: int
    advisories: int
    avg_confidence: float
    min_confidence: float
    max_confidence: float
    low_confidence_share: float


class MatchBasisProfileResponse(BaseModel):
    basis: list[MatchBasisProfileEntry]
    total_links: int
    generated_at: datetime


def _profile_response(result: Any) -> MatchBasisProfileResponse:
    if isinstance(result, dict):
        payload = dict(result)
    else:
        values = tuple(result)
        if len(values) == 3:
            basis, total_links, generated_at = values
        elif len(values) == 2:
            basis, total_links = values
            generated_at = datetime.now(timezone.utc)
        else:
            basis = values[0]
            total_links = sum(int(item["links"]) for item in basis)
            generated_at = datetime.now(timezone.utc)
        payload = {
            "basis": basis,
            "total_links": total_links,
            "generated_at": generated_at,
        }

    payload.setdefault("generated_at", datetime.now(timezone.utc))
    return MatchBasisProfileResponse(**payload)


@router.get(
    "/vuln-links/match-basis-profile",
    response_model=MatchBasisProfileResponse,
)
def get_match_basis_profile(
    db: Session = Depends(get_session),
) -> MatchBasisProfileResponse:
    return _profile_response(match_basis_profile(db))


def _run_self_test() -> None:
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
    VulnLink.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as session:
        session.add_all(
            [
                VulnLink(
                    advisory_id=101,
                    server_id=201,
                    match_basis="cpe",
                    match_value="cpe:/a:example:app:1.0",
                    match_confidence=0.9,
                    linked_at=datetime.now(timezone.utc),
                ),
                VulnLink(
                    advisory_id=101,
                    server_id=202,
                    match_basis="cpe",
                    match_value="cpe:/a:example:app:1.1",
                    match_confidence=0.2,
                    linked_at=datetime.now(timezone.utc),
                ),
                VulnLink(
                    advisory_id=102,
                    server_id=201,
                    match_basis="version",
                    match_value="1.0.0",
                    match_confidence=0.7,
                    linked_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    application = FastAPI()

    def override_get_session():
        with session_factory() as session:
            yield session

    application.dependency_overrides[get_session] = override_get_session
    application.include_router(router)

    with TestClient(application) as client:
        response = client.get("/api/vuln-links/match-basis-profile")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["basis"]) == 2
        assert any(entry["links"] == 2 for entry in payload["basis"])
        assert all(
            0 <= entry["low_confidence_share"] <= 1
            for entry in payload["basis"]
        )

    print("PASS")


if __name__ == "__main__":
    _run_self_test()