"""Logic for provenance coverage by package ecosystem."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance


def _has_content(value: Any) -> bool:
    """Return whether a provenance field contains meaningful evidence."""
    if value is None:
        return False

    if isinstance(value, (str, bytes)):
        text = value.decode() if isinstance(value, bytes) else value
        text = text.strip()
        if not text:
            return False
        if text.startswith(("{", "[")):
            try:
                decoded = json.loads(text)
            except (TypeError, ValueError):
                return True
            if isinstance(decoded, (dict, list)):
                return bool(decoded)
        return True

    if isinstance(value, (dict, list, tuple, set)):
        return bool(value)

    return True


def _repo_url_present(value: Any) -> bool:
    return value is not None and str(value).strip() != ""


def _is_stale(value: Any, cutoff: datetime) -> bool:
    if value is None:
        return False

    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return False

    if not isinstance(value, datetime):
        return False

    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)

    return value < cutoff


def provenance_coverage_by_ecosystem(db: Session) -> Dict[str, Any]:
    """Calculate provenance evidence coverage for each package ecosystem."""
    rows = db.execute(
        select(
            McpPackageProvenance.server_id,
            McpPackageProvenance.ecosystem,
            McpPackageProvenance.package,
            McpPackageProvenance.package_version,
            McpPackageProvenance.repo_url,
            McpPackageProvenance.attestation,
            McpPackageProvenance.trail,
            McpPackageProvenance.checked_at,
        )
    ).all()

    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    grouped: Dict[str, Dict[str, Any]] = {}
    all_servers = set()
    stale_rows = 0

    for row in rows:
        server_id = row.server_id
        ecosystem = row.ecosystem or "unknown"
        all_servers.add(server_id)

        if _is_stale(row.checked_at, cutoff):
            stale_rows += 1

        entry = grouped.setdefault(
            ecosystem,
            {
                "rows": 0,
                "servers": set(),
                "with_repo_url": 0,
                "with_attestation": 0,
                "with_trail": 0,
            },
        )
        entry["rows"] += 1
        entry["servers"].add(server_id)

        if _repo_url_present(row.repo_url):
            entry["with_repo_url"] += 1
        if _has_content(row.attestation):
            entry["with_attestation"] += 1
        if _has_content(row.trail):
            entry["with_trail"] += 1

    ecosystems: List[Dict[str, Any]] = []
    for ecosystem in sorted(grouped):
        entry = grouped[ecosystem]
        row_count = entry["rows"]
        ecosystems.append(
            {
                "ecosystem": ecosystem,
                "rows": row_count,
                "distinct_servers": len(entry["servers"]),
                "with_repo_url": entry["with_repo_url"],
                "repo_url_coverage": entry["with_repo_url"] / row_count,
                "with_attestation": entry["with_attestation"],
                "attestation_coverage": entry["with_attestation"] / row_count,
                "with_trail": entry["with_trail"],
            }
        )

    return {
        "total_rows": len(rows),
        "distinct_servers": len(all_servers),
        "ecosystems": ecosystems,
        "stale_rows_over_30d": stale_rows,
    }


get_provenance_coverage_by_ecosystem = provenance_coverage_by_ecosystem
coverage_by_ecosystem = provenance_coverage_by_ecosystem


def _self_test() -> None:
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
    session_factory = sessionmaker(bind=engine)

    def override_session():
        with session_factory() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_session

    @test_app.get("/api/provenance/coverage-by-ecosystem")
    def endpoint(db: Session = Depends(get_session)):
        return provenance_coverage_by_ecosystem(db)

    with session_factory() as session:
        session.add_all(
            [
                McpPackageProvenance(
                    server_id="npm-server",
                    ecosystem="npm",
                    package="example-npm",
                    package_version="1.0.0",
                    repo_url="https://example.test/npm",
                    attestation="verified",
                    trail="populated",
                ),
                McpPackageProvenance(
                    server_id="npm-server",
                    ecosystem="npm",
                    package="example-npm-missing",
                    package_version="1.0.1",
                    repo_url=None,
                    attestation=None,
                    trail=None,
                ),
                McpPackageProvenance(
                    server_id="pypi-server",
                    ecosystem="pypi",
                    package="example-pypi",
                    package_version="2.0.0",
                    repo_url="https://example.test/pypi",
                    attestation=None,
                    trail=None,
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get("/api/provenance/coverage-by-ecosystem")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 3

    npm = next(item for item in payload["ecosystems"] if item["ecosystem"] == "npm")
    pypi = next(item for item in payload["ecosystems"] if item["ecosystem"] == "pypi")
    assert npm["rows"] == 2
    assert npm["repo_url_coverage"] == 0.5
    assert pypi["attestation_coverage"] == 0.0
    print("PASS")


if __name__ == "__main__":
    _self_test()