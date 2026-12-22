"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for spine mounting. The router injects the real database
session and delegates the confidence-matrix calculation to the service logic.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import VulnAdvisory, VulnLink

from .logic import confidence_matrix

router = APIRouter(prefix="/api/vuln/links", tags=["vuln"])


class ConfidenceMatrixRow(BaseModel):
    match_basis: str
    band: str
    server_count: int
    link_count: int


class ConfidenceMatrixResponse(BaseModel):
    ecosystem: str | None
    severity: str | None
    total_links: int
    basis_counts: dict[str, int]
    confidence_buckets: dict[str, int]
    rows: list[ConfidenceMatrixRow]


@router.get("/confidence-matrix", response_model=ConfidenceMatrixResponse)
def get_confidence_matrix(
    ecosystem: str | None = None,
    severity: str | None = None,
    db: Session = Depends(get_session),
) -> ConfidenceMatrixResponse:
    result: Any = confidence_matrix(db, ecosystem, severity)
    if hasattr(result, "model_dump"):
        result = result.model_dump()
    elif hasattr(result, "dict"):
        result = result.dict()

    payload = dict(result)
    buckets = {"high": 0, "medium": 0, "low": 0}
    buckets.update(payload.get("confidence_buckets") or {})

    rows = []
    for row in payload.get("rows") or []:
        if hasattr(row, "model_dump"):
            row = row.model_dump()
        elif hasattr(row, "dict"):
            row = row.dict()
        rows.append(dict(row))

    return ConfidenceMatrixResponse(
        ecosystem=payload.get("ecosystem", ecosystem),
        severity=payload.get("severity", severity),
        total_links=int(payload.get("total_links", 0)),
        basis_counts={str(k): int(v) for k, v in (payload.get("basis_counts") or {}).items()},
        confidence_buckets={str(k): int(v) for k, v in buckets.items()},
        rows=rows,
    )


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(engine)
    VulnLink.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        session.add(
            VulnAdvisory(
                id=1,
                feed="test-feed",
                source_url="https://example.invalid/advisory/1",
                ecosystem="pypi",
                severity="high",
                package="example-package",
                published_at=now,
            )
        )
        session.add_all(
            [
                VulnLink(
                    id=1,
                    advisory_id=1,
                    server_id=101,
                    match_basis="package",
                    match_value="example-package",
                    match_confidence=0.9,
                    linked_at=now,
                ),
                VulnLink(
                    id=2,
                    advisory_id=1,
                    server_id=102,
                    match_basis="package",
                    match_value="example-package",
                    match_confidence=0.6,
                    linked_at=now,
                ),
                VulnLink(
                    id=3,
                    advisory_id=1,
                    server_id=103,
                    match_basis="host",
                    match_value="host.example",
                    match_confidence=0.2,
                    linked_at=now,
                ),
            ]
        )
        session.commit()

        from fastapi import FastAPI

        local_app = FastAPI()
        local_app.include_router(router)
        local_app.dependency_overrides[get_session] = lambda: session

        with TestClient(local_app) as client:
            response = client.get(
                "/api/vuln/links/confidence-matrix",
                params={"ecosystem": "pypi", "severity": "high"},
            )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total_links"] == 3, body
        assert body["confidence_buckets"]["high"] == 1, body
        assert set(body["confidence_buckets"]) == {"high", "medium", "low"}, body

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()