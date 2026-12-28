"""Logic for vulnerability-link match-confidence summaries."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, VulnLink


def get_match_confidence(
    db: Session,
    basis: Optional[str] = None,
    min_confidence: Optional[float] = None,
) -> Dict[str, object]:
    """Return confidence bands, basis summaries, and linked-server counts."""
    statement = (
        select(
            VulnLink.match_basis,
            VulnLink.match_confidence,
            McpServerRegistry.server_id,
        )
        .join(
            McpServerRegistry,
            VulnLink.server_id == McpServerRegistry.server_id,
        )
    )
    rows = db.execute(statement).all()

    scoped_rows = [
        row
        for row in rows
        if basis is None or row.match_basis == basis
    ]

    null_count = sum(
        1 for row in scoped_rows if row.match_confidence is None
    )

    confidence_rows = [
        row
        for row in scoped_rows
        if row.match_confidence is not None
        and (
            min_confidence is None
            or float(row.match_confidence) >= min_confidence
        )
    ]

    bands = {"high": 0, "medium": 0, "low": 0}
    basis_counts: Dict[str, int] = {}
    basis_totals: Dict[str, float] = {}
    servers = set()

    for row in confidence_rows:
        confidence = float(row.match_confidence)
        if confidence >= 0.8:
            bands["high"] += 1
        elif confidence >= 0.4:
            bands["medium"] += 1
        else:
            bands["low"] += 1

        match_basis = row.match_basis or "unknown"
        basis_counts[match_basis] = basis_counts.get(match_basis, 0) + 1
        basis_totals[match_basis] = basis_totals.get(match_basis, 0.0) + confidence
        servers.add(row.server_id)

    by_basis: List[Dict[str, object]] = [
        {
            "match_basis": match_basis,
            "count": count,
            "avg_confidence": basis_totals[match_basis] / count,
        }
        for match_basis, count in sorted(basis_counts.items())
    ]

    return {
        "total": len(confidence_rows),
        "bands": bands,
        "by_basis": by_basis,
        "servers_with_links": len(servers),
        "null_count": null_count,
    }


get_match_confidence_summary = get_match_confidence
get_match_confidence_data = get_match_confidence


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnLink.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    self_test_app = FastAPI()
    self_test_app.dependency_overrides[get_session] = override_get_session

    @self_test_app.get("/api/vuln/links/match-confidence")
    def match_confidence_route(db: Session = Depends(get_session)):
        return get_match_confidence(db)

    with SessionLocal() as db:
        db.add_all(
            [
                McpServerRegistry(server_id="server-1", name="Server One"),
                McpServerRegistry(server_id="server-2", name="Server Two"),
            ]
        )
        linked_at = datetime.now(timezone.utc)
        db.add_all(
            [
                VulnLink(
                    id=1,
                    advisory_id="advisory-1",
                    server_id="server-1",
                    match_basis="cve",
                    match_value="CVE-2024-0001",
                    match_confidence=0.95,
                    linked_at=linked_at,
                ),
                VulnLink(
                    id=2,
                    advisory_id="advisory-2",
                    server_id="server-1",
                    match_basis="cve",
                    match_value="CVE-2024-0002",
                    match_confidence=0.85,
                    linked_at=linked_at,
                ),
                VulnLink(
                    id=3,
                    advisory_id="advisory-3",
                    server_id="server-2",
                    match_basis="package",
                    match_value="package-1",
                    match_confidence=0.7,
                    linked_at=linked_at,
                ),
                VulnLink(
                    id=4,
                    advisory_id="advisory-4",
                    server_id="server-2",
                    match_basis="package",
                    match_value="package-2",
                    match_confidence=0.4,
                    linked_at=linked_at,
                ),
                VulnLink(
                    id=5,
                    advisory_id="advisory-5",
                    server_id="server-1",
                    match_basis="cve",
                    match_value="CVE-2024-0003",
                    match_confidence=0.2,
                    linked_at=linked_at,
                ),
                VulnLink(
                    id=6,
                    advisory_id="advisory-6",
                    server_id="server-2",
                    match_basis="package",
                    match_value="package-3",
                    match_confidence=0.1,
                    linked_at=linked_at,
                ),
            ]
        )
        db.commit()

    response = TestClient(self_test_app).get(
        "/api/vuln/links/match-confidence"
    )
    payload = response.json()
    assert response.status_code == 200
    assert payload["total"] == 6
    assert payload["bands"] == {"high": 2, "medium": 2, "low": 2}
    assert payload["servers_with_links"] == 2
    assert len(payload["by_basis"]) == 2
    print("PASS")