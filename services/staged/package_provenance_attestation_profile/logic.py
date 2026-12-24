"""Data and computation layer for package provenance attestation profiles."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any, Mapping

from sqlalchemy import Table, inspect, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_PROVENANCE_TABLE = "mcp_package_provenance"
_PROVENANCE_COLUMNS = (
    "server_id",
    "ecosystem",
    "package",
    "package_version",
    "attestation",
    "repo_url",
    "trail",
    "checked_at",
)


def _provenance_table(db: Session) -> Table:
    bind = db.get_bind()
    inspector = inspect(bind)
    if not inspector.has_table(_PROVENANCE_TABLE):
        raise RuntimeError(f"Required table {_PROVENANCE_TABLE!r} is not available")

    return Table(
        _PROVENANCE_TABLE,
        McpServerRegistry.metadata,
        autoload_with=bind,
        extend_existing=True,
    )


def _trail_key_count(trail: Any) -> int:
    if isinstance(trail, str):
        try:
            trail = json.loads(trail)
        except (TypeError, ValueError):
            return 0
    if isinstance(trail, Mapping):
        return len(trail)
    return 0


def attestation_profiles(db: Session) -> list[dict[str, Any]]:
    """Profile provenance attestation coverage by ecosystem and package."""
    table = _provenance_table(db)
    statement = select(*(table.c[column] for column in _PROVENANCE_COLUMNS))
    rows = db.execute(statement).mappings().all()

    groups: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        ecosystem = str(row["ecosystem"] or "unknown")
        package = str(row["package"] or "unknown")
        groups[(ecosystem, package)].append(row)

    profiles: list[dict[str, Any]] = []
    for (ecosystem, package), group in sorted(groups.items()):
        total_rows = len(group)
        attested_rows = sum(
            1
            for row in group
            if row["attestation"] is not None and row["attestation"] != ""
        )
        repo_urls = {
            row["repo_url"]
            for row in group
            if row["repo_url"] is not None and row["repo_url"] != ""
        }
        trail_key_counts = {
            _trail_key_count(row["trail"])
            for row in group
            if row["trail"] is not None
        }

        profiles.append(
            {
                "ecosystem": ecosystem,
                "package": package,
                "total_rows": total_rows,
                "attested_rows": attested_rows,
                "attested_pct": round((attested_rows / total_rows) * 100, 2),
                "distinct_repo_urls": len(repo_urls),
                "distinct_trail_key_counts": len(trail_key_counts),
            }
        )

    return profiles


get_attestation_profiles = attestation_profiles
get_attestation_profile = attestation_profiles


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, Text, insert
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    test_metadata = MetaData()
    test_provenance = Table(
        "mcp_package_provenance",
        test_metadata,
        Column("server_id", String, primary_key=True),
        Column("ecosystem", String, nullable=False),
        Column("package", String, nullable=False),
        Column("package_version", String),
        Column("attestation", Text),
        Column("repo_url", String),
        Column("trail", Text),
        Column("checked_at", DateTime),
    )
    test_metadata.create_all(test_engine)

    now = datetime.now(timezone.utc)
    with Session(test_engine) as test_session:
        test_session.execute(
            insert(test_provenance),
            [
                {
                    "server_id": "one",
                    "ecosystem": "npm",
                    "package": "example-package",
                    "package_version": "1.0.0",
                    "attestation": "sig:one",
                    "repo_url": "https://example.test/npm/one",
                    "trail": json.dumps({"build": "verified"}),
                    "checked_at": now,
                },
                {
                    "server_id": "two",
                    "ecosystem": "npm",
                    "package": "example-package",
                    "package_version": "1.1.0",
                    "attestation": None,
                    "repo_url": "https://example.test/npm/two",
                    "trail": json.dumps({"build": "verified", "source": "verified"}),
                    "checked_at": now,
                },
                {
                    "server_id": "three",
                    "ecosystem": "pypi",
                    "package": "example-package",
                    "package_version": "2.0.0",
                    "attestation": "sig:three",
                    "repo_url": "https://example.test/pypi/three",
                    "trail": json.dumps({"build": "verified"}),
                    "checked_at": now,
                },
                {
                    "server_id": "four",
                    "ecosystem": "pypi",
                    "package": "example-package",
                    "package_version": "2.1.0",
                    "attestation": "",
                    "repo_url": "https://example.test/pypi/four",
                    "trail": json.dumps({"build": "verified", "source": "verified"}),
                    "checked_at": now,
                },
            ],
        )
        test_session.commit()

        that_app = FastAPI()

        @that_app.get("/api/provenance/attestation-profile")
        def attestation_profile_endpoint(
            db: Session = Depends(get_session),
        ) -> dict[str, Any]:
            return {"ecosystems": attestation_profiles(db)}

        def override_get_session():
            yield test_session

        that_app.dependency_overrides[get_session] = override_get_session
        response = TestClient(that_app).get("/api/provenance/attestation-profile")

        assert response.status_code == 200
        ecosystems = response.json()["ecosystems"]
        assert len(ecosystems) == 2
        for profile in ecosystems:
            assert profile["total_rows"] == 2
            assert profile["attested_rows"] == 1
            assert profile["attested_pct"] == 50
            assert profile["distinct_repo_urls"] == 2

    print("PASS")