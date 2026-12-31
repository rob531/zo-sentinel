"""logic.py -- the service's data/computation layer (one concern, one file)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from statistics import median
from typing import Any, Dict, Iterable, List, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpPackageProvenance


def _age_days(checked_at: Any) -> float:
    if checked_at is None:
        return 0.0

    if isinstance(checked_at, datetime):
        value = checked_at
    elif isinstance(checked_at, date):
        value = datetime.combine(checked_at, datetime.min.time())
    else:
        try:
            value = datetime.fromisoformat(str(checked_at).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return 0.0

    now = datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)

    return max(0.0, (now - value).total_seconds() / 86400.0)


def _has_attestation(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def get_attestation_state(db: Session) -> Dict[str, Any]:
    """Return provenance attestation counts by state and ecosystem."""
    rows = db.execute(
        select(
            McpPackageProvenance.attestation,
            McpPackageProvenance.ecosystem,
            McpPackageProvenance.checked_at,
        )
    ).all()

    present = 0
    absent = 0
    ecosystem_counts: Dict[str, Dict[str, int]] = {}
    ages: List[float] = []

    for attestation, ecosystem, checked_at in rows:
        has_attestation = _has_attestation(attestation)
        if has_attestation:
            present += 1
        else:
            absent += 1

        ecosystem_name = str(ecosystem) if ecosystem not in (None, "") else "unknown"
        counts = ecosystem_counts.setdefault(
            ecosystem_name, {"present": 0, "absent": 0}
        )
        counts["present" if has_attestation else "absent"] += 1
        ages.append(_age_days(checked_at))

    median_age = float(median(ages)) if ages else 0.0

    return {
        "total_rows": len(rows),
        "by_attestation": [
            {"attestation_state": "present", "count": present},
            {"attestation_state": "absent", "count": absent},
        ],
        "by_ecosystem": [
            {
                "ecosystem": ecosystem,
                "present": counts["present"],
                "absent": counts["absent"],
            }
            for ecosystem, counts in sorted(ecosystem_counts.items())
        ],
        "median_check_age_days": median_age,
    }


compute_attestation_state = get_attestation_state


def _self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpPackageProvenance.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    with session_factory() as session:
        session.add_all(
            [
                McpPackageProvenance(
                    server_id="server-1",
                    ecosystem="npm",
                    package="alpha",
                    package_version="1.0.0",
                    attestation="sig:alpha",
                    checked_at=now,
                ),
                McpPackageProvenance(
                    server_id="server-2",
                    ecosystem="npm",
                    package="beta",
                    package_version="1.0.0",
                    attestation=None,
                    checked_at=now,
                ),
                McpPackageProvenance(
                    server_id="server-3",
                    ecosystem="pypi",
                    package="gamma",
                    package_version="2.0.0",
                    attestation="sig:gamma",
                    checked_at=now,
                ),
                McpPackageProvenance(
                    server_id="server-4",
                    ecosystem="pypi",
                    package="delta",
                    package_version="2.0.0",
                    attestation="",
                    checked_at=now,
                ),
            ]
        )
        session.commit()

    local_app = FastAPI()

    def override_session() -> Iterable[Session]:
        with session_factory() as session:
            yield session

    local_app.dependency_overrides[get_session] = override_session

    @local_app.get("/api/provenance/attestation-state")
    def attestation_state_endpoint(db: Session = Depends(get_session)) -> Dict[str, Any]:
        return get_attestation_state(db)

    try:
        with TestClient(local_app) as client:
            response = client.get("/api/provenance/attestation-state")
            assert response.status_code == 200
            payload = response.json()
            assert payload["total_rows"] == 4
            assert sum(item["count"] for item in payload["by_attestation"]) == 4
            assert sum(
                item["present"] + item["absent"] for item in payload["by_ecosystem"]
            ) == 4
            assert isinstance(payload["median_check_age_days"], float)
            assert payload["median_check_age_days"] >= 0
    finally:
        engine.dispose()

    print("PASS")


if __name__ == "__main__":
    _self_test()