"""HTTP surface for vulnerability-link server coverage."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry, VulnLink

try:
    from .logic import link_server_coverage as _logic_link_server_coverage
except ImportError:
    try:
        from .logic import get_link_server_coverage as _logic_link_server_coverage
    except ImportError:
        _logic_link_server_coverage = None


router = APIRouter(prefix="/api", tags=["vuln"])


class OrphanLink(BaseModel):
    server_id: str
    link_count: int


class TopServer(BaseModel):
    server_id: str
    name: Optional[str]
    risk_tier: Optional[str]
    link_count: int
    max_match_confidence: float


class MatchBasisCount(BaseModel):
    match_basis: str
    count: int


class LinkServerCoverageResponse(BaseModel):
    total_links: int
    distinct_servers: int
    orphan_link_count: int
    orphan_links: list[OrphanLink]
    top_servers: list[TopServer]
    by_match_basis: list[MatchBasisCount]


def _coverage_from_db(db: Session, include_orphans: bool) -> dict:
    total_links = int(
        db.execute(select(func.count(VulnLink.id))).scalar_one()
    )
    distinct_servers = int(
        db.execute(
            select(func.count(func.distinct(VulnLink.server_id)))
        ).scalar_one()
    )

    orphan_rows = db.execute(
        select(
            VulnLink.server_id,
            func.count(VulnLink.id).label("link_count"),
        )
        .select_from(VulnLink)
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == VulnLink.server_id,
        )
        .where(McpServerRegistry.server_id.is_(None))
        .group_by(VulnLink.server_id)
        .order_by(func.count(VulnLink.id).desc(), VulnLink.server_id)
    ).all()

    orphan_links = [
        {"server_id": server_id, "link_count": int(link_count)}
        for server_id, link_count in orphan_rows
    ]

    top_rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
            func.count(VulnLink.id).label("link_count"),
            func.max(VulnLink.match_confidence).label(
                "max_match_confidence"
            ),
        )
        .select_from(McpServerRegistry)
        .join(VulnLink, VulnLink.server_id == McpServerRegistry.server_id)
        .group_by(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
        )
        .order_by(
            func.count(VulnLink.id).desc(),
            McpServerRegistry.server_id,
        )
    ).all()

    top_servers = [
        {
            "server_id": server_id,
            "name": name,
            "risk_tier": risk_tier,
            "link_count": int(link_count),
            "max_match_confidence": float(max_match_confidence or 0.0),
        }
        for server_id, name, risk_tier, link_count, max_match_confidence in top_rows
    ]

    basis_rows = db.execute(
        select(
            VulnLink.match_basis,
            func.count(VulnLink.id).label("count"),
        )
        .group_by(VulnLink.match_basis)
        .order_by(func.count(VulnLink.id).desc(), VulnLink.match_basis)
    ).all()

    by_match_basis = [
        {"match_basis": match_basis, "count": int(count)}
        for match_basis, count in basis_rows
    ]

    orphan_link_count = sum(item["link_count"] for item in orphan_links)
    return {
        "total_links": total_links,
        "distinct_servers": distinct_servers,
        "orphan_link_count": orphan_link_count,
        "orphan_links": orphan_links if include_orphans else [],
        "top_servers": top_servers,
        "by_match_basis": by_match_basis,
    }


@router.get(
    "/vuln/link-server-coverage",
    response_model=LinkServerCoverageResponse,
)
def get_link_server_coverage(
    limit: int = 50,
    include_orphans: bool = True,
    db: Session = Depends(get_session),
) -> LinkServerCoverageResponse:
    if _logic_link_server_coverage is not None:
        result = _logic_link_server_coverage(db, limit, include_orphans)
    else:
        result = _coverage_from_db(db, include_orphans)

    if hasattr(result, "model_dump"):
        result = result.model_dump()
    return LinkServerCoverageResponse(**result)


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    VulnLink.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    with testing_session() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="registered-a",
                    name="Registered A",
                    risk_tier="low",
                ),
                McpServerRegistry(
                    server_id="registered-b",
                    name="Registered B",
                    risk_tier="high",
                ),
            ]
        )
        session.add_all(
            [
                VulnLink(
                    id=1,
                    advisory_id="advisory-1",
                    server_id="registered-a",
                    match_basis="version",
                    match_value="1.0",
                    match_confidence=0.9,
                    linked_at=datetime.utcnow(),
                ),
                VulnLink(
                    id=2,
                    advisory_id="advisory-2",
                    server_id="registered-b",
                    match_basis="version",
                    match_value="2.0",
                    match_confidence=0.8,
                    linked_at=datetime.utcnow(),
                ),
                VulnLink(
                    id=3,
                    advisory_id="advisory-3",
                    server_id="unregistered",
                    match_basis="url",
                    match_value="https://example.invalid",
                    match_confidence=0.5,
                    linked_at=datetime.utcnow(),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with testing_session() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session
    that_app.include_router(router)

    response = TestClient(that_app).get("/api/vuln/link-server-coverage")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_links"] == 3
    assert payload["distinct_servers"] == 3
    assert payload["orphan_link_count"] == 1
    assert payload["orphan_links"][0]["server_id"] == "unregistered"
    print("PASS")


if __name__ == "__main__":
    _self_test()