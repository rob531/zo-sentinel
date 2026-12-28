"""Data and computation layer for package provenance trail-depth reporting."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Iterable

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance


def _row_value(row: Any, name: str) -> Any:
    if isinstance(row, dict):
        return row.get(name)
    return getattr(row, name, None)


def _trail_depth(trail: Any) -> int:
    if trail is None:
        return 0
    if isinstance(trail, str):
        try:
            trail = json.loads(trail)
        except (TypeError, ValueError, json.JSONDecodeError):
            return 0
    if isinstance(trail, dict):
        return len(trail)
    if isinstance(trail, (list, tuple)):
        return len(trail)
    return 0


def compute_trail_depth_profile(rows: Iterable[Any]) -> dict[str, Any]:
    """Compute attestation, trail-depth, and ecosystem statistics for provenance rows."""
    total_packages = 0
    with_attestation = 0
    band_counts = {"0-1": 0, "2-3": 0, "4+": 0}
    ecosystem_counts: dict[str, int] = {}

    for row in rows:
        total_packages += 1

        attestation = _row_value(row, "attestation")
        if attestation is not None and attestation != "":
            with_attestation += 1

        depth = _trail_depth(_row_value(row, "trail"))
        if depth <= 1:
            band_counts["0-1"] += 1
        elif depth <= 3:
            band_counts["2-3"] += 1
        else:
            band_counts["4+"] += 1

        ecosystem = _row_value(row, "ecosystem") or "unknown"
        ecosystem_counts[str(ecosystem)] = ecosystem_counts.get(str(ecosystem), 0) + 1

    return {
        "total_packages": total_packages,
        "with_attestation": with_attestation,
        "attestation_pct": (
            round((with_attestation / total_packages) * 100, 2)
            if total_packages
            else 0.0
        ),
        "trail_depth_bands": [
            {"band": band, "count": band_counts[band]}
            for band in ("0-1", "2-3", "4+")
        ],
        "ecosystems": [
            {"ecosystem": ecosystem, "count": count}
            for ecosystem, count in sorted(ecosystem_counts.items())
        ],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def load_provenance_rows(db: Session) -> list[McpPackageProvenance]:
    """Read package provenance rows from the authoritative application database."""
    return list(
        db.execute(select(McpPackageProvenance)).scalars().all()
    )


def _main() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpPackageProvenance.__table__.create(engine)

    from sqlalchemy.orm import sessionmaker

    TestingSession = sessionmaker(bind=engine)
    session = TestingSession()
    session.add_all(
        [
            McpPackageProvenance(
                server_id="server-with-attestation",
                ecosystem="npm",
                package="attested-package",
                package_version="1.0.0",
                attestation="present",
                trail={"source": "registry", "build": "ci", "signer": "key", "artifact": "tarball"},
            ),
            McpPackageProvenance(
                server_id="server-without-attestation",
                ecosystem="pypi",
                package="unattested-package",
                package_version="2.0.0",
                attestation=None,
                trail={"source": "registry"},
            ),
            McpPackageProvenance(
                server_id="server-empty-trail",
                ecosystem="npm",
                package="empty-trail-package",
                package_version="3.0.0",
                attestation=None,
                trail={},
            ),
        ]
    )
    session.commit()

    def override_get_session():
        yield session

    that_app = FastAPI()

    @that_app.get("/api/provenance/trail-depth")
    def provenance_trail_depth(db: Session = Depends(get_session)):
        return compute_trail_depth_profile(load_provenance_rows(db))

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/provenance/trail-depth")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_packages"] == 3
    assert payload["with_attestation"] == 1
    assert sum(band["count"] for band in payload["trail_depth_bands"]) == 3
    print("PASS")


if __name__ == "__main__":
    _main()