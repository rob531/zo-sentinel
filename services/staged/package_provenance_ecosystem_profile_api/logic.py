"""logic.py -- the service's data/computation layer (one concern, one file).

Aggregates package provenance records by ecosystem using the real app data
layer. The router remains responsible for the HTTP response contract.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance


def _trail_length(trail: Any) -> Optional[int]:
    """Return the character length of a trail value when it is present."""
    if trail is None:
        return None
    if isinstance(trail, str):
        return len(trail)
    return len(json.dumps(trail, ensure_ascii=False, separators=(",", ":")))


def ecosystem_profile(db: Session) -> Dict[str, Any]:
    """Build the ecosystem provenance profile from real provenance rows."""
    records = db.execute(
        select(
            McpPackageProvenance.ecosystem,
            McpPackageProvenance.package,
            McpPackageProvenance.attestation,
            McpPackageProvenance.repo_url,
            McpPackageProvenance.trail,
        )
    ).all()

    grouped: Dict[str, Dict[str, Any]] = {}

    for ecosystem, package, attestation, repo_url, trail in records:
        key = ecosystem or "unknown"
        bucket = grouped.setdefault(
            key,
            {
                "ecosystem": key,
                "rows": 0,
                "packages": set(),
                "attested": 0,
                "with_repo_url": 0,
                "trail_lengths": [],
            },
        )

        bucket["rows"] += 1
        if package is not None:
            bucket["packages"].add(package)
        if attestation is not None:
            bucket["attested"] += 1
        if repo_url is not None:
            bucket["with_repo_url"] += 1

        length = _trail_length(trail)
        if length is not None:
            bucket["trail_lengths"].append(length)

    ecosystems: List[Dict[str, Any]] = []
    for bucket in grouped.values():
        trail_lengths = bucket["trail_lengths"]
        mean_trail_len = (
            sum(trail_lengths) / len(trail_lengths) if trail_lengths else 0.0
        )
        ecosystems.append(
            {
                "ecosystem": bucket["ecosystem"],
                "rows": int(bucket["rows"]),
                "distinct_packages": len(bucket["packages"]),
                "attested": int(bucket["attested"]),
                "with_repo_url": int(bucket["with_repo_url"]),
                "mean_trail_len": mean_trail_len,
            }
        )

    ecosystems.sort(key=lambda item: item["ecosystem"])
    return {
        "ecosystems": ecosystems,
        "totals": {
            "rows": sum(item["rows"] for item in ecosystems),
            "ecosystems": len(ecosystems),
        },
    }


# A descriptive alias for callers that prefer a getter-style name.
get_ecosystem_profile = ecosystem_profile


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session as OrmSession
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpPackageProvenance.__table__.create(engine)

    with OrmSession(engine) as session:
        session.add_all(
            [
                McpPackageProvenance(
                    id=1,
                    server_id=1,
                    ecosystem="npm",
                    package="alpha",
                    package_version="1.0.0",
                    listing_url="https://example.test/alpha",
                    repo_url="https://example.test/alpha-repo",
                    attestation="sig:one",
                    trail='{"event":"published"}',
                    source="registry",
                ),
                McpPackageProvenance(
                    id=2,
                    server_id=1,
                    ecosystem="npm",
                    package="beta",
                    package_version="2.0.0",
                    listing_url="https://example.test/beta",
                    repo_url=None,
                    attestation=None,
                    trail='{"event":"listed"}',
                    source="registry",
                ),
                McpPackageProvenance(
                    id=3,
                    server_id=2,
                    ecosystem="pypi",
                    package="gamma",
                    package_version="3.0.0",
                    listing_url="https://example.test/gamma",
                    repo_url="https://example.test/gamma-repo",
                    attestation=None,
                    trail=None,
                    source="registry",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with OrmSession(engine) as session:
            yield session

    that_app = FastAPI()

    @that_app.get("/api/provenance/ecosystem-profile")
    def profile_endpoint(db: Session = Depends(get_session)):
        return ecosystem_profile(db)

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/provenance/ecosystem-profile")
        assert response.status_code == 200
        payload = response.json()
        assert payload["totals"]["rows"] == 3
        assert payload["totals"]["ecosystems"] == 2
        assert sum(item["rows"] for item in payload["ecosystems"]) == 3
        assert sum(item["attested"] for item in payload["ecosystems"]) == 1

    print("PASS")