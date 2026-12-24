"""logic.py -- read-only vulnerability link-to-server coverage service."""
from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Dict, List

from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, distinct, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry, VulnLink


class OrphanLink(BaseModel):
    server_id: str
    link_count: int


class TopServer(BaseModel):
    server_id: str
    name: str | None
    risk_tier: str | None
    link_count: int
    max_match_confidence: float


class MatchBasisCount(BaseModel):
    match_basis: str
    count: int


class LinkServerCoverageResponse(BaseModel):
    total_links: int
    distinct_servers: int
    orphan_link_count: int
    orphan_links: List[OrphanLink] = Field(default_factory=list)
    top_servers: List[TopServer] = Field(default_factory=list)
    by_match_basis: List[MatchBasisCount] = Field(default_factory=list)


def build_link_server_coverage(
    db: Session,
    limit: int = 50,
    include_orphans: bool = True,
) -> LinkServerCoverageResponse:
    """Build link coverage from the real vulnerability and registry tables."""
    total_links = int(
        db.execute(select(func.count(VulnLink.id))).scalar() or 0
    )
    distinct_servers = int(
        db.execute(select(func.count(distinct(VulnLink.server_id)))).scalar() or 0
    )

    server_rows = db.execute(
        select(
            VulnLink.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
            func.count(VulnLink.id).label("link_count"),
            func.max(VulnLink.match_confidence).label("max_match_confidence"),
        )
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == VulnLink.server_id,
        )
        .group_by(
            VulnLink.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
        )
    ).all()

    orphan_rows = [
        row
        for row in server_rows
        if row.name is None and row.risk_tier is None
        and row.server_id not in db.execute(
            select(McpServerRegistry.server_id).where(
                McpServerRegistry.server_id == row.server_id
            )
        ).all()
    ]

    top_servers = [
        TopServer(
            server_id=str(row.server_id),
            name=row.name,
            risk_tier=row.risk_tier,
            link_count=int(row.link_count),
            max_match_confidence=float(row.max_match_confidence),
        )
        for row in sorted(
            server_rows,
            key=lambda item: (
                -int(item.link_count),
                -float(item.max_match_confidence),
                str(item.server_id),
            ),
        )
        if row.server_id not in {item.server_id for item in orphan_rows}
    ][: max(0, limit)]

    orphan_links = [
        OrphanLink(
            server_id=str(row.server_id),
            link_count=int(row.link_count),
        )
        for row in sorted(
            orphan_rows,
            key=lambda item: (-int(item.link_count), str(item.server_id)),
        )
    ]

    basis_rows = db.execute(
        select(VulnLink.match_basis, func.count(VulnLink.id).label("count"))
        .group_by(VulnLink.match_basis)
        .order_by(func.count(VulnLink.id).desc(), VulnLink.match_basis)
    ).all()

    by_match_basis = [
        MatchBasisCount(
            match_basis=str(row.match_basis),
            count=int(row.count),
        )
        for row in basis_rows
    ]

    return LinkServerCoverageResponse(
        total_links=total_links,
        distinct_servers=distinct_servers,
        orphan_link_count=sum(item.link_count for item in orphan_links),
        orphan_links=orphan_links if include_orphans else [],
        top_servers=top_servers,
        by_match_basis=by_match_basis,
    )


def get_link_server_coverage(
    db: Session = Depends(get_session),
    limit: int = Query(default=50, ge=0),
    include_orphans: bool = Query(default=True),
) -> LinkServerCoverageResponse:
    """Return vulnerability links grouped by their registered servers."""
    return build_link_server_coverage(
        db=db,
        limit=limit,
        include_orphans=include_orphans,
    )


app = FastAPI()
app.get(
    "/api/vuln/link-server-coverage",
    response_model=LinkServerCoverageResponse,
)(get_link_server_coverage)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    VulnLink.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)
    that_session = session_factory()
    that_session.add_all(
        [
            McpServerRegistry(
                server_id="registered-a",
                name="Registered A",
                risk_tier="high",
            ),
            McpServerRegistry(
                server_id="registered-b",
                name="Registered B",
                risk_tier="medium",
            ),
        ]
    )
    that_session.add_all(
        [
            VulnLink(
                id=1,
                advisory_id="advisory-1",
                server_id="registered-a",
                match_basis="host",
                match_value="registered-a",
                match_confidence=0.95,
                linked_at=datetime.now(timezone.utc),
            ),
            VulnLink(
                id=2,
                advisory_id="advisory-2",
                server_id="registered-b",
                match_basis="cpe",
                match_value="registered-b",
                match_confidence=0.85,
                linked_at=datetime.now(timezone.utc),
            ),
            VulnLink(
                id=3,
                advisory_id="advisory-3",
                server_id="unregistered",
                match_basis="host",
                match_value="unregistered",
                match_confidence=0.75,
                linked_at=datetime.now(timezone.utc),
            ),
        ]
    )
    that_session.commit()

    def override_session() -> Iterator[Session]:
        yield that_session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_session
    that_app.get(
        "/api/vuln/link-server-coverage",
        response_model=LinkServerCoverageResponse,
    )(get_link_server_coverage)

    response = TestClient(that_app).get("/api/vuln/link-server-coverage")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_links"] == 3
    assert payload["distinct_servers"] == 3
    assert payload["orphan_link_count"] == 1
    assert payload["orphan_links"][0]["server_id"] == "unregistered"
    print("PASS")
    that_session.close()
    engine.dispose()