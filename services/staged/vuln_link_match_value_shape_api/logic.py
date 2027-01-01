from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink


def profile_match_values(rows: list[dict]) -> dict:
    """Profile match-value shapes grouped by match basis."""
    grouped: Dict[str, List[str]] = {}

    for row in rows:
        basis = str(row.get("match_basis") or "unknown")
        value = row.get("match_value")
        value = "" if value is None else str(value)
        grouped.setdefault(basis, []).append(value)

    bases = []
    all_values: set[str] = set()

    for match_basis in sorted(grouped):
        values = grouped[match_basis]
        lengths = [len(value) for value in values]
        distinct_values = set(values)
        all_values.update(distinct_values)

        bases.append(
            {
                "match_basis": match_basis,
                "links": len(values),
                "distinct_values": len(distinct_values),
                "min_len": min(lengths),
                "max_len": max(lengths),
                "mean_len": sum(lengths) / len(lengths),
                "with_operator": sum(
                    any(operator in value for operator in (">=", "<=", "==", "<", ">"))
                    for value in values
                ),
                "with_wildcard": sum(
                    any(wildcard in value for wildcard in ("*", "?"))
                    for value in values
                ),
            }
        )

    return {
        "bases": bases,
        "totals": {
            "links": sum(len(values) for values in grouped.values()),
            "distinct_values": len(all_values),
        },
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def load_match_value_rows(db: Session = Depends(get_session)) -> list[dict]:
    """Load the real vuln-link fields used by the profile."""
    result = db.execute(
        select(
            VulnLink.id,
            VulnLink.advisory_id,
            VulnLink.server_id,
            VulnLink.match_basis,
            VulnLink.match_value,
            VulnLink.match_confidence,
            VulnLink.linked_at,
        )
    ).mappings()
    return [dict(row) for row in result.all()]


def build_match_value_profile(db: Session = Depends(get_session)) -> dict:
    """Load real vuln links and compute their match-value shape."""
    return profile_match_values(load_match_value_rows(db))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnLink.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as db:
        db.add_all(
            [
                VulnLink(
                    id=1,
                    advisory_id="ADV-001",
                    server_id="server-001",
                    match_basis="version",
                    match_value=">=1.2.3",
                    match_confidence=1.0,
                ),
                VulnLink(
                    id=2,
                    advisory_id="ADV-002",
                    server_id="server-002",
                    match_basis="version",
                    match_value="1.2.4",
                    match_confidence=1.0,
                ),
                VulnLink(
                    id=3,
                    advisory_id="ADV-003",
                    server_id="server-003",
                    match_basis="package",
                    match_value="2.*",
                    match_confidence=1.0,
                ),
            ]
        )
        db.commit()

        local_app = FastAPI()
        local_app.dependency_overrides[get_session] = lambda: db

        @local_app.get("/api/vuln-links/match-value-shape")
        def match_value_shape(profile: dict = Depends(build_match_value_profile)):
            return profile

        with TestClient(local_app) as client:
            response = client.get("/api/vuln-links/match-value-shape")
            assert response.status_code == 200
            payload = response.json()
            assert payload["totals"]["links"] == 3
            version = next(
                row for row in payload["bases"] if row["match_basis"] == "version"
            )
            package = next(
                row for row in payload["bases"] if row["match_basis"] == "package"
            )
            assert version["with_operator"] == 1
            assert package["with_wildcard"] == 1

    print("PASS")