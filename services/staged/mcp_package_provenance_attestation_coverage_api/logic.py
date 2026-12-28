"""logic.py -- the service's data/computation layer (one concern, one file).

Imports the real application data layer and computes MCP package attestation
coverage without performing writes or using an alternate data store.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from statistics import median
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance


def _timestamp_to_datetime(value: Any) -> Optional[datetime]:
    """Convert an ORM datetime or ISO timestamp into an aware datetime."""
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, datetime.min.time())
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _coverage_pct(attested: int, total: int) -> float:
    if total == 0:
        return 0.0
    return round(100.0 * attested / total, 2)


def compute_attestation_coverage(db: Session) -> Dict[str, Any]:
    """Compute overall and per-ecosystem attestation coverage."""
    generated_at = datetime.now(timezone.utc)
    rows = db.execute(
        select(
            McpPackageProvenance.server_id,
            McpPackageProvenance.ecosystem,
            McpPackageProvenance.package,
            McpPackageProvenance.attestation,
            McpPackageProvenance.checked_at,
        )
    ).all()

    groups: Dict[str, Dict[str, Any]] = {}
    total_rows = 0
    total_attested = 0
    all_servers = set()

    for server_id, ecosystem, package, attestation, checked_at in rows:
        total_rows += 1
        if server_id is not None:
            all_servers.add(server_id)

        is_attested = attestation is not None and attestation != ""
        if is_attested:
            total_attested += 1

        ecosystem_name = "unknown" if ecosystem is None else str(ecosystem)
        group = groups.setdefault(
            ecosystem_name,
            {
                "total_rows": 0,
                "attested_rows": 0,
                "servers": set(),
                "packages": set(),
                "days_since_checked": [],
            },
        )
        group["total_rows"] += 1
        if is_attested:
            group["attested_rows"] += 1
        if server_id is not None:
            group["servers"].add(server_id)
        if package is not None:
            group["packages"].add(package)

        checked_datetime = _timestamp_to_datetime(checked_at)
        if checked_datetime is not None:
            group["days_since_checked"].append(
                (generated_at - checked_datetime).total_seconds() / 86400.0
            )

    by_ecosystem: List[Dict[str, Any]] = []
    for ecosystem_name in sorted(groups):
        group = groups[ecosystem_name]
        days = group["days_since_checked"]
        by_ecosystem.append(
            {
                "ecosystem": ecosystem_name,
                "total_rows": int(group["total_rows"]),
                "attested_rows": int(group["attested_rows"]),
                "coverage_pct": _coverage_pct(
                    int(group["attested_rows"]), int(group["total_rows"])
                ),
                "distinct_servers": len(group["servers"]),
                "distinct_packages": len(group["packages"]),
                "median_days_since_checked": float(median(days)) if days else 0.0,
            }
        )

    return {
        "generated_at": generated_at.isoformat(),
        "summary": {
            "total_rows": int(total_rows),
            "attested_rows": int(total_attested),
            "coverage_pct": _coverage_pct(total_attested, total_rows),
            "distinct_servers": len(all_servers),
        },
        "by_ecosystem": by_ecosystem,
    }


def get_attestation_coverage(db: Session) -> Dict[str, Any]:
    """Compatibility name for the service's primary computation."""
    return compute_attestation_coverage(db)


def _self_test() -> None:
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpServerRegistry

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpPackageProvenance.__table__.create(engine, checkfirst=True)
    McpServerRegistry.__table__.create(engine, checkfirst=True)
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()

    now = datetime.now(timezone.utc)
    db.add_all(
        [
            McpServerRegistry(server_id="npm-server", name="npm server"),
            McpServerRegistry(server_id="pypi-server", name="pypi server"),
            McpPackageProvenance(
                server_id="npm-server",
                ecosystem="npm",
                package="left-pad",
                package_version="1.0.0",
                attestation="sigstore",
                trail="registry",
                checked_at=now,
            ),
            McpPackageProvenance(
                server_id="npm-server",
                ecosystem="npm",
                package="right-pad",
                package_version="2.0.0",
                attestation="",
                trail="registry",
                checked_at=now,
            ),
            McpPackageProvenance(
                server_id="pypi-server",
                ecosystem="pypi",
                package="requests",
                package_version="2.31.0",
                attestation="sigstore",
                trail="registry",
                checked_at=now,
            ),
        ]
    )
    db.commit()

    app = FastAPI()

    def override_session():
        yield db

    app.dependency_overrides[get_session] = override_session

    @app.get("/api/provenance/attestation-coverage")
    def attestation_coverage(session: Session = Depends(get_session)):
        return compute_attestation_coverage(session)

    with TestClient(app) as client:
        response = client.get("/api/provenance/attestation-coverage")
        assert response.status_code == 200
        body = response.json()
        assert body["summary"]["total_rows"] == 3
        npm = next(
            item for item in body["by_ecosystem"] if item["ecosystem"] == "npm"
        )
        assert npm["coverage_pct"] == 50.0
        assert len(body["by_ecosystem"]) == 2

    db.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()