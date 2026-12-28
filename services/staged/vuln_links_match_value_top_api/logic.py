"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from typing import Dict, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink


def compute_top_match_values(
    db_session: Session,
    match_basis: Optional[str] = None,
    limit: Optional[int] = 25,
) -> Dict[str, object]:
    """Return the most frequently matched values in ``vuln_links``."""
    filters = []
    if match_basis is not None:
        filters.append(VulnLink.match_basis == match_basis)

    total_stmt = select(func.count(VulnLink.id))
    distinct_stmt = select(func.count(func.distinct(VulnLink.match_value)))
    if filters:
        total_stmt = total_stmt.where(*filters)
        distinct_stmt = distinct_stmt.where(*filters)

    total = int(db_session.execute(total_stmt).scalar_one() or 0)
    distinct_values = int(db_session.execute(distinct_stmt).scalar_one() or 0)

    rows_stmt = (
        select(
            VulnLink.match_value,
            VulnLink.match_basis,
            func.count(VulnLink.id).label("links"),
            func.count(func.distinct(VulnLink.server_id)).label("servers"),
        )
        .group_by(VulnLink.match_value, VulnLink.match_basis)
        .order_by(
            func.count(VulnLink.id).desc(),
            VulnLink.match_value.asc(),
            VulnLink.match_basis.asc(),
        )
    )
    if filters:
        rows_stmt = rows_stmt.where(*filters)
    if limit is not None:
        rows_stmt = rows_stmt.limit(max(0, int(limit)))

    values = []
    for match_value, basis, links, servers in db_session.execute(rows_stmt).all():
        values.append(
            {
                "match_value": str(match_value or ""),
                "match_basis": str(basis or ""),
                "links": int(links),
                "servers": int(servers),
            }
        )

    return {
        "total": total,
        "distinct_values": distinct_values,
        "values": values,
    }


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
    VulnLink.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_factory() as session:
        session.add_all(
            [
                VulnLink(
                    id=1,
                    advisory_id=1,
                    server_id=1,
                    match_basis="package",
                    match_value="lodash",
                    match_confidence=0.9,
                ),
                VulnLink(
                    id=2,
                    advisory_id=1,
                    server_id=2,
                    match_basis="package",
                    match_value="lodash",
                    match_confidence=0.9,
                ),
                VulnLink(
                    id=3,
                    advisory_id=1,
                    server_id=3,
                    match_basis="package",
                    match_value="lodash",
                    match_confidence=0.9,
                ),
                VulnLink(
                    id=4,
                    advisory_id=1,
                    server_id=4,
                    match_basis="package",
                    match_value="requests",
                    match_confidence=0.9,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/vuln-links/top-match-values")
    def top_match_values(db_session: Session = Depends(get_session)):
        return compute_top_match_values(db_session)

    response = TestClient(that_app).get("/api/vuln-links/top-match-values")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    assert payload["values"][0]["links"] == 3
    assert payload["distinct_values"] == 2


if __name__ == "__main__":
    _self_test()
    print("PASS")