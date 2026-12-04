"""Logic for correlating vulnerability links with exploit-surface axis scores."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.models import (
    McpLlmAxisScore,
    McpServerRegistry,
    VulnAdvisory,
    VulnLink,
)


EXPLOIT_SURFACE_AXIS = "exploit_surface"


def _text(value: Any, default: str = "unknown") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text or default


def _number(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def get_axis_correlation(db: Session) -> Dict[str, Any]:
    """Return vulnerability-link and exploit-surface score correlation data."""
    rows = db.execute(
        select(
            VulnLink.id,
            VulnLink.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
            VulnAdvisory.severity,
            VulnLink.match_basis,
            VulnLink.match_confidence,
            McpLlmAxisScore.p_top,
        )
        .select_from(VulnLink)
        .join(
            VulnAdvisory,
            VulnLink.advisory_id == VulnAdvisory.id,
        )
        .join(
            McpServerRegistry,
            VulnLink.server_id == McpServerRegistry.server_id,
        )
        .join(
            McpLlmAxisScore,
            and_(
                McpLlmAxisScore.server_id == VulnLink.server_id,
                McpLlmAxisScore.axis_name == EXPLOIT_SURFACE_AXIS,
            ),
        )
        .order_by(VulnLink.id)
    ).all()

    items: List[Dict[str, Any]] = []
    basis_counts: Dict[str, int] = {}
    severity_counts: Dict[str, int] = {}
    tier_counts: Dict[str, int] = {}
    server_ids = set()
    p_top_values: List[float] = []

    for row in rows:
        server_id = str(row.server_id)
        basis = _text(row.match_basis)
        severity = _text(row.severity)
        tier = _text(row.risk_tier)
        confidence = _number(row.match_confidence)
        p_top = _number(row.p_top)

        server_ids.add(server_id)
        basis_counts[basis] = basis_counts.get(basis, 0) + 1
        severity_counts[severity] = severity_counts.get(severity, 0) + 1
        tier_counts[tier] = tier_counts.get(tier, 0) + 1
        if p_top is not None:
            p_top_values.append(p_top)

        items.append(
            {
                "server_id": server_id,
                "server_name": row.name,
                "risk_tier": row.risk_tier,
                "advisory_id": row.advisory_id if hasattr(row, "advisory_id") else None,
                "severity": row.severity,
                "match_basis": row.match_basis,
                "match_confidence": confidence,
                "p_top": p_top,
            }
        )

    # The advisory id is included in the query as a separate column so the
    # response does not depend on model relationship configuration.
    if items:
        advisory_rows = db.execute(
            select(
                VulnLink.id,
                VulnLink.advisory_id,
            )
            .where(VulnLink.id.in_([row.id for row in rows]))
        ).all()
        advisory_by_link = {
            str(link_id): advisory_id
            for link_id, advisory_id in advisory_rows
        }
        for item, row in zip(items, rows):
            item["advisory_id"] = advisory_by_link.get(str(row.id))

    by_match_basis = [
        {"basis": basis, "count": count}
        for basis, count in sorted(basis_counts.items())
    ]
    by_severity = [
        {"severity": severity, "count": count}
        for severity, count in sorted(severity_counts.items())
    ]
    tier_breakdown = [
        {"risk_tier": tier, "count": count}
        for tier, count in sorted(tier_counts.items())
    ]

    mean_p_top = (
        sum(p_top_values) / len(p_top_values)
        if p_top_values
        else 0.0
    )

    return {
        "total_links": len(rows),
        "servers_with_links": len(server_ids),
        "by_match_basis": by_match_basis,
        "by_severity": by_severity,
        "mean_exploit_surface_p_top": mean_p_top,
        "tier_breakdown": tier_breakdown,
        "items": items,
    }


# Keep the common service-layer entry-point names available to thin routers.
get_axis_correlation_data = get_axis_correlation
compute_axis_correlation = get_axis_correlation
axis_correlation = get_axis_correlation


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.metadata.create_all(
        engine,
        tables=[
            McpServerRegistry.__table__,
            McpLlmAxisScore.__table__,
            VulnAdvisory.__table__,
            VulnLink.__table__,
        ],
    )
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()

    now = datetime.now(timezone.utc)
    db.add_all(
        [
            McpServerRegistry(
                server_id="server-a",
                name="Server A",
                risk_tier="high",
            ),
            McpServerRegistry(
                server_id="server-b",
                name="Server B",
                risk_tier="medium",
            ),
            McpLlmAxisScore(
                id=1,
                server_id="server-a",
                axis_name=EXPLOIT_SURFACE_AXIS,
                model_version="test",
                p_top=0.8,
                scored_at=now,
            ),
            McpLlmAxisScore(
                id=2,
                server_id="server-b",
                axis_name=EXPLOIT_SURFACE_AXIS,
                model_version="test",
                p_top=0.4,
                scored_at=now,
            ),
            VulnAdvisory(
                id=1,
                feed="test-feed",
                source_url="https://example.invalid/a",
                severity="HIGH",
                fetched_at=now,
            ),
            VulnAdvisory(
                id=2,
                feed="test-feed",
                source_url="https://example.invalid/b",
                severity="LOW",
                fetched_at=now,
            ),
            VulnLink(
                id=1,
                advisory_id=1,
                server_id="server-a",
                match_basis="cve",
                match_confidence=0.95,
                match_value="CVE-TEST-1",
                linked_at=now,
            ),
            VulnLink(
                id=2,
                advisory_id=2,
                server_id="server-b",
                match_basis="package",
                match_confidence=0.75,
                match_value="test-package",
                linked_at=now,
            ),
        ]
    )
    db.commit()

    that_app = FastAPI()

    @that_app.get("/api/vuln/axis-correlation")
    def axis_correlation_endpoint():
        return get_axis_correlation(db)

    client = TestClient(that_app)
    response = client.get("/api/vuln/axis-correlation")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_links"] == 2
    assert sum(item["count"] for item in payload["by_match_basis"]) == 2
    assert {item["p_top"] for item in payload["items"]} == {0.8, 0.4}
    assert payload["tier_breakdown"]
    print("PASS")
    db.close()
    engine.dispose()