"""Logic for MCP package provenance trail summaries.

All production reads use the real application SQLAlchemy session and ORM models.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance


def _trail_preview(trail: Any) -> str:
    """Return a deterministic, truncated representation of a JSON trail."""
    if trail is None:
        return ""
    if isinstance(trail, str):
        preview = trail
    else:
        preview = json.dumps(trail, default=str, ensure_ascii=False, separators=(",", ":"))
    return preview[:200]


def _has_attestation(value: Any) -> bool:
    return value is not None and bool(str(value).strip())


def get_provenance_trails(
    db: Session, ecosystem: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Summarize package provenance records by server."""
    statement = select(McpPackageProvenance)
    if ecosystem is not None:
        statement = statement.where(McpPackageProvenance.ecosystem == ecosystem)

    rows = list(db.execute(statement).scalars().all())
    grouped: Dict[str, List[McpPackageProvenance]] = {}
    for row in rows:
        grouped.setdefault(str(row.server_id), []).append(row)

    summaries: List[Dict[str, Any]] = []
    for server_id, records in sorted(grouped.items()):
        checked_times = [record.checked_at for record in records if record.checked_at is not None]
        last_checked: Optional[datetime] = max(checked_times) if checked_times else None

        latest = max(
            records,
            key=lambda record: (
                record.checked_at is not None,
                record.checked_at,
            ),
        )

        summaries.append(
            {
                "server_id": server_id,
                "packages": len(records),
                "ecosystems": sorted(
                    {str(record.ecosystem) for record in records if record.ecosystem is not None}
                ),
                "has_attestation": any(
                    _has_attestation(record.attestation) for record in records
                ),
                "trail_preview": _trail_preview(latest.trail),
                "last_checked": last_checked,
            }
        )

    return summaries


def summarize_provenance_trails(
    db: Session, ecosystem: Optional[str] = None
) -> Dict[str, Any]:
    """Return the response envelope used by the API router."""
    servers = get_provenance_trails(db, ecosystem=ecosystem)
    return {"servers": servers, "total": len(servers)}


def __main__() -> None:
    from datetime import datetime, timezone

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
    McpPackageProvenance.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with testing_session() as db:
        db.add_all(
            [
                McpPackageProvenance(
                    id=1,
                    server_id="server-a",
                    ecosystem="pypi",
                    package="alpha-package",
                    package_version="1.0.0",
                    listing_url="https://pypi.example/alpha-package",
                    repo_url="https://github.example/alpha-package",
                    attestation="sha256:abc123",
                    trail={"events": ["published", "verified"]},
                    source="registry",
                    checked_at=now,
                ),
                McpPackageProvenance(
                    id=2,
                    server_id="server-a",
                    ecosystem="npm",
                    package="alpha-tools",
                    package_version="2.1.0",
                    listing_url="https://npm.example/alpha-tools",
                    repo_url="https://github.example/alpha-tools",
                    attestation=None,
                    trail={"events": ["published"]},
                    source="registry",
                    checked_at=now,
                ),
                McpPackageProvenance(
                    id=3,
                    server_id="server-b",
                    ecosystem="pypi",
                    package="beta-package",
                    package_version="3.0.0",
                    listing_url="https://pypi.example/beta-package",
                    repo_url="https://github.example/beta-package",
                    attestation=None,
                    trail='{"events": ["published"]}',
                    source="registry",
                    checked_at=now,
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with testing_session() as db:
            yield db

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/mcp/provenance/trails")
    def provenance_trails(
        ecosystem: Optional[str] = None,
        db: Session = Depends(get_session),
    ):
        servers = get_provenance_trails(db, ecosystem=ecosystem)
        return {"servers": servers, "total": len(servers)}

    response = TestClient(test_app).get("/api/mcp/provenance/trails")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 2
    server_a = next(server for server in payload["servers"] if server["server_id"] == "server-a")
    assert server_a["packages"] == 2
    assert server_a["has_attestation"] is True
    print("PASS")


if __name__ == "__main__":
    __main__()