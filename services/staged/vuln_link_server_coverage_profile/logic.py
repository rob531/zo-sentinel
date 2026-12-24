"""logic.py -- server coverage computation over the real registry and vuln links."""
from __future__ import annotations

from typing import Dict

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, VulnLink


def compute_server_coverage_profile(db: Session) -> Dict[str, object]:
    """Compute vuln-link coverage for each registry source."""
    rows = db.execute(
        select(
            McpServerRegistry.registry_source,
            func.count(func.distinct(McpServerRegistry.server_id)).label(
                "registered_servers"
            ),
            func.count(func.distinct(VulnLink.server_id)).label("linked_servers"),
            func.count(VulnLink.id).label("links"),
            func.avg(VulnLink.match_confidence).label("avg_match_confidence"),
        )
        .outerjoin(
            VulnLink,
            VulnLink.server_id == McpServerRegistry.server_id,
        )
        .group_by(McpServerRegistry.registry_source)
    ).all()

    sources = []
    unlinked_total = 0
    for registry_source, registered_servers, linked_servers, links, avg_confidence in rows:
        registered = int(registered_servers or 0)
        linked = int(linked_servers or 0)
        unlinked_total += registered - linked
        sources.append(
            {
                "registry_source": registry_source,
                "registered_servers": registered,
                "linked_servers": linked,
                "coverage_pct": round((linked / registered) * 100.0, 2)
                if registered
                else 0.0,
                "links": int(links or 0),
                "avg_match_confidence": round(float(avg_confidence), 4)
                if avg_confidence is not None
                else None,
            }
        )

    return {"sources": sources, "unlinked_total": unlinked_total}


def get_server_coverage_profile(db: Session) -> Dict[str, object]:
    """Return the server coverage profile."""
    return compute_server_coverage_profile(db)


def server_coverage_profile(db: Session) -> Dict[str, object]:
    """Return the server coverage profile."""
    return compute_server_coverage_profile(db)


def compute_server_coverage(db: Session) -> Dict[str, object]:
    """Return the server coverage profile."""
    return compute_server_coverage_profile(db)


if __name__ == "__main__":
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
    VulnLink.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="srv-1",
                    registry_source="seeded",
                    name="one",
                ),
                McpServerRegistry(
                    server_id="srv-2",
                    registry_source="seeded",
                    name="two",
                ),
                McpServerRegistry(
                    server_id="srv-3",
                    registry_source="seeded",
                    name="three",
                ),
                McpServerRegistry(
                    server_id="srv-4",
                    registry_source="seeded",
                    name="four",
                ),
                VulnLink(
                    id=1,
                    advisory_id=1,
                    server_id="srv-1",
                    match_basis="seed",
                    match_value="one",
                    match_confidence=0.9,
                ),
                VulnLink(
                    id=2,
                    advisory_id=2,
                    server_id="srv-2",
                    match_basis="seed",
                    match_value="two",
                    match_confidence=0.8,
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = lambda: SessionLocal()

    @test_app.get("/server-coverage")
    def server_coverage(db: Session = Depends(get_session)):
        return compute_server_coverage_profile(db)

    response = TestClient(test_app).get("/server-coverage")
    payload = response.json()
    assert response.status_code == 200
    assert payload["sources"][0]["coverage_pct"] == 50.0
    assert payload["sources"][0]["linked_servers"] == 2
    assert payload["unlinked_total"] == 2
    print("PASS")