"""Data and computation layer for threat-intel indicator attribution."""
from __future__ import annotations

from typing import Dict, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session  # noqa: F401 - router dependency
from app.models import McpServerRegistry, ThreatIntelRef, VulnLink


def _base_query(
    indicator_type: Optional[str] = None,
    server_id: Optional[str] = None,
):
    query = (
        select(ThreatIntelRef, VulnLink, McpServerRegistry)
        .join(
            VulnLink,
            VulnLink.match_value == ThreatIntelRef.indicator_value,
        )
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == VulnLink.server_id,
        )
    )
    if indicator_type:
        query = query.where(ThreatIntelRef.indicator_type == indicator_type)
    if server_id:
        query = query.where(VulnLink.server_id == server_id)
    return query


def list_indicators(
    db: Session,
    indicator_type: Optional[str] = None,
    server_id: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> Dict[str, object]:
    """Return threat indicators attributed to registered MCP servers."""
    limit = max(1, min(int(limit), 200))
    offset = max(0, int(offset))

    total = int(
        db.execute(
            select(func.count())
            .select_from(ThreatIntelRef)
            .join(
                VulnLink,
                VulnLink.match_value == ThreatIntelRef.indicator_value,
            )
            .join(
                McpServerRegistry,
                McpServerRegistry.server_id == VulnLink.server_id,
            )
            .where(
                ThreatIntelRef.indicator_type == indicator_type
                if indicator_type
                else True
            )
            .where(
                VulnLink.server_id == server_id if server_id else True
            )
        ).scalar_one()
    )

    rows = db.execute(
        _base_query(indicator_type, server_id)
        .order_by(
            ThreatIntelRef.pulse_created.desc(),
            ThreatIntelRef.indicator_value.asc(),
            ThreatIntelRef.id.asc(),
        )
        .offset(offset)
        .limit(limit)
    ).all()

    items = []
    for ref, link, registry in rows:
        items.append(
            {
                "indicator_type": ref.indicator_type,
                "indicator_value": ref.indicator_value,
                "pulse_name": ref.pulse_name,
                "pulse_created": ref.pulse_created,
                "source": ref.source,
                "source_url": ref.source_url,
                "is_aggregator": ref.is_aggregator,
                "server_id": registry.server_id,
                "server_name": registry.name,
                "risk_tier": registry.risk_tier,
                "verdict": registry.verdict,
                "match_basis": link.match_basis,
                "match_confidence": link.match_confidence,
                "linked_at": link.linked_at,
            }
        )

    type_counts = db.execute(
        select(ThreatIntelRef.indicator_type, func.count())
        .select_from(ThreatIntelRef)
        .join(
            VulnLink,
            VulnLink.match_value == ThreatIntelRef.indicator_value,
        )
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == VulnLink.server_id,
        )
        .where(
            ThreatIntelRef.indicator_type == indicator_type
            if indicator_type
            else True
        )
        .where(VulnLink.server_id == server_id if server_id else True)
        .group_by(ThreatIntelRef.indicator_type)
    ).all()

    tier_counts = db.execute(
        select(McpServerRegistry.risk_tier, func.count())
        .select_from(ThreatIntelRef)
        .join(
            VulnLink,
            VulnLink.match_value == ThreatIntelRef.indicator_value,
        )
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == VulnLink.server_id,
        )
        .where(
            ThreatIntelRef.indicator_type == indicator_type
            if indicator_type
            else True
        )
        .where(VulnLink.server_id == server_id if server_id else True)
        .group_by(McpServerRegistry.risk_tier)
    ).all()

    by_indicator_type = {
        str(kind): int(count)
        for kind, count in type_counts
        if kind is not None
    }
    by_risk_tier = {
        str(tier): int(count)
        for tier, count in tier_counts
        if tier is not None
    }

    return {
        "total": total,
        "items": items,
        "agg": {
            "by_indicator_type": by_indicator_type,
            "by_risk_tier": by_risk_tier,
        },
    }


def query_indicators(
    db: Session,
    indicator_type: Optional[str] = None,
    server_id: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> Dict[str, object]:
    """Compatibility entry point for the indicator attribution query."""
    return list_indicators(
        db,
        indicator_type=indicator_type,
        server_id=server_id,
        limit=limit,
        offset=offset,
    )


def get_indicators(
    db: Session,
    indicator_type: Optional[str] = None,
    server_id: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> Dict[str, object]:
    """Return the indicator attribution payload."""
    return list_indicators(
        db,
        indicator_type=indicator_type,
        server_id=server_id,
        limit=limit,
        offset=offset,
    )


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
    McpServerRegistry.__table__.create(engine)
    ThreatIntelRef.__table__.create(engine)
    VulnLink.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    with testing_session() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="server-a",
                    name="Server A",
                    risk_tier="high",
                    verdict="review",
                    trust_score=0.7,
                    url="http://server-a",
                ),
                McpServerRegistry(
                    server_id="server-b",
                    name="Server B",
                    risk_tier="low",
                    verdict="approved",
                    trust_score=0.9,
                    url="http://server-b",
                ),
                ThreatIntelRef(
                    id=1,
                    indicator_type="cve",
                    indicator_value="CVE-2025-0001",
                    pulse_id="pulse-1",
                    pulse_name="Known exploitation",
                    source="test",
                    source_url="http://intel/cve",
                ),
                ThreatIntelRef(
                    id=2,
                    indicator_type="domain",
                    indicator_value="malicious.example",
                    pulse_id="pulse-1",
                    pulse_name="Known domain",
                    source="test",
                    source_url="http://intel/domain",
                ),
                ThreatIntelRef(
                    id=3,
                    indicator_type="hash",
                    indicator_value="unlinked-hash",
                    pulse_id="pulse-2",
                    pulse_name="Unlinked indicator",
                    source="test",
                    source_url="http://intel/hash",
                ),
                VulnLink(
                    id=1,
                    advisory_id="ADV-1",
                    server_id="server-a",
                    match_basis="indicator",
                    match_confidence=0.95,
                    match_value="CVE-2025-0001",
                ),
                VulnLink(
                    id=2,
                    advisory_id="ADV-2",
                    server_id="server-b",
                    match_basis="indicator",
                    match_confidence=0.85,
                    match_value="malicious.example",
                ),
            ]
        )
        db.commit()

        def override_get_session():
            with testing_session() as session:
                yield session

        that_app = FastAPI()

        @that_app.get("/api/threat-intel/indicators")
        def indicators(
            type: str | None = None,
            server_id: str | None = None,
            limit: int = 50,
            offset: int = 0,
            db=Depends(get_session),
        ):
            return list_indicators(
                db,
                indicator_type=type,
                server_id=server_id,
                limit=limit,
                offset=offset,
            )

        that_app.dependency_overrides[get_session] = override_get_session
        response = TestClient(that_app).get("/api/threat-intel/indicators")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 2
        assert any(
            item["indicator_value"] == "CVE-2025-0001"
            and item["server_id"] == "server-a"
            for item in payload["items"]
        )
        assert "cve" in payload["agg"]["by_indicator_type"]

    print("PASS")


if __name__ == "__main__":
    _self_test()