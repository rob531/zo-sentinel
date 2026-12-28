"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the authoritative registry, advisory, and link tables through the app's
SQLAlchemy session. The registry contains the set of servers to report;
advisories and links are used to determine link coverage and recent exposure.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, VulnAdvisory, VulnLink


_UNLINKED_SAMPLE_LIMIT = 10


def get_unlinked_servers_summary(db: Session) -> Dict[str, object]:
    """Return unlinked registry servers and related advisory statistics."""
    linked_server = select(VulnLink.id).where(
        VulnLink.server_id == McpServerRegistry.server_id
    )
    unlinked = (
        db.execute(
            select(McpServerRegistry)
            .where(~linked_server.exists())
            .order_by(McpServerRegistry.server_id)
        )
        .scalars()
        .all()
    )

    by_risk_tier: Dict[str, int] = {}
    ecosystems = set()
    for server in unlinked:
        tier = server.risk_tier or "unknown"
        by_risk_tier[tier] = by_risk_tier.get(tier, 0) + 1
        if server.name:
            # The registry has no ecosystem column. The ecosystem is obtained
            # from advisories that could apply to this server by package/name
            # only when explicitly present; no unlisted registry columns are
            # consulted.
            pass

    # The registry schema has no ecosystem column. Therefore the ecosystem
    # scope for the recent-advisory calculation is the set of ecosystems
    # represented by advisories whose package matches an unlinked server's
    # name or server id. This uses only documented advisory columns.
    unlinked_values = {server.name for server in unlinked if server.name}
    unlinked_values.update(server.server_id for server in unlinked)

    advisory_filter = []
    if unlinked_values:
        advisory_filter.append(
            (VulnAdvisory.package.in_(unlinked_values))
            | (VulnAdvisory.ecosystem.in_(unlinked_values))
        )

    cutoff = datetime.utcnow() - timedelta(days=30)
    if advisory_filter:
        recent_advisory_count = int(
            db.execute(
                select(func.count())
                .select_from(VulnAdvisory)
                .where(*advisory_filter, VulnAdvisory.published_at >= cutoff)
            ).scalar_one()
        )
    else:
        recent_advisory_count = 0

    sample = [
        {
            "server_id": server.server_id,
            "name": server.name,
            "risk_tier": server.risk_tier,
        }
        for server in unlinked[:_UNLINKED_SAMPLE_LIMIT]
    ]

    return {
        "unlinked_servers": len(unlinked),
        "by_risk_tier": by_risk_tier,
        "recent_advisory_count": recent_advisory_count,
        "sample": sample,
    }


# Keep the public computation name stable for routers and contract callers.
compute_unlinked_servers = get_unlinked_servers_summary
get_unlinked_server_summary = get_unlinked_servers_summary
get_unlinked_server_report = get_unlinked_servers_summary
get_unlinked_servers_data = get_unlinked_servers_summary
build_unlinked_server_summary = get_unlinked_servers_summary
unlinked_server_report = get_unlinked_servers_summary


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as db:
        advisory = VulnAdvisory(
            id=1,
            ecosystem="npm",
            package="example-package",
            published_at=datetime.utcnow(),
            severity="HIGH",
            feed="test-feed",
            source_url="https://example.invalid/advisory/1",
        )
        db.add(advisory)
        db.add_all(
            [
                McpServerRegistry(
                    server_id="server-linked-1",
                    name="linked-server-1",
                    risk_tier="HIGH",
                ),
                McpServerRegistry(
                    server_id="server-linked-2",
                    name="linked-server-2",
                    risk_tier="CAUTION_LIMITED",
                ),
                McpServerRegistry(
                    server_id="server-unlinked",
                    name="unlinked-server",
                    risk_tier="CAUTION_LIMITED",
                ),
                VulnLink(
                    id=1,
                    advisory_id=1,
                    server_id="server-linked-1",
                    match_basis="package",
                    match_confidence=0.95,
                    match_value="example-package",
                ),
                VulnLink(
                    id=2,
                    advisory_id=1,
                    server_id="server-linked-2",
                    match_basis="package",
                    match_confidence=0.90,
                    match_value="example-package",
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    @test_app.get("/api/vuln/links/unlinked-servers")
    def unlinked_servers_endpoint(db: Session = Depends(get_session)):
        return get_unlinked_servers_summary(db)

    def override_get_session():
        with TestSession() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get(
        "/api/vuln/links/unlinked-servers"
    )
    payload = response.json()
    assert response.status_code == 200
    assert payload["unlinked_servers"] == 1
    assert payload["by_risk_tier"].get("CAUTION_LIMITED") == 1
    print("PASS")