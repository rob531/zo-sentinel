"""Logic for vulnerability-link age profiling over the real application data layer."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, VulnLink


class WindowCount(BaseModel):
    window: str
    count: int


class AgeProfileResponse(BaseModel):
    days: int
    windows: List[WindowCount]
    by_basis: Dict[str, int]
    orphan_links: int
    total_links: int


def _python_window(age_days: int) -> str:
    if age_days <= 1:
        return "0-1d"
    if age_days <= 7:
        return "2-7d"
    if age_days <= 30:
        return "8-30d"
    if age_days <= 90:
        return "31-90d"
    return "90d+"


def _python_age_days(linked_at: datetime) -> int:
    now = datetime.now(timezone.utc)
    if linked_at.tzinfo is None:
        linked_at = linked_at.replace(tzinfo=timezone.utc)
    else:
        linked_at = linked_at.astimezone(timezone.utc)
    return int(max(0.0, (now - linked_at).total_seconds()) // 86400)


def get_age_profile(db: Session, days: int = 30) -> Dict[str, object]:
    """Return link age windows, basis counts, and orphan-link count."""
    age_days = func.floor(
        func.extract("epoch", func.now() - VulnLink.linked_at) / 86400
    )
    window = case(
        (age_days <= 1, "0-1d"),
        (age_days <= 7, "2-7d"),
        (age_days <= 30, "8-30d"),
        (age_days <= 90, "31-90d"),
        else_="90d+",
    )

    link_server_id = VulnLink.server_id.label("link_server_id")
    registry_server_id = McpServerRegistry.server_id.label("registry_server_id")

    query = (
        select(
            VulnLink.linked_at,
            VulnLink.match_basis,
            link_server_id,
            registry_server_id,
            window.label("age_window"),
        )
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == VulnLink.server_id,
        )
    )

    # The production query uses PostgreSQL-portable, parameterized date arithmetic.
    # The SQLite fallback exists only for the local __main__ self-test.
    dialect = db.get_bind().dialect.name
    if dialect != "sqlite":
        query = query.where(
            VulnLink.linked_at >= func.now() - func.make_interval(days=days),
            age_days >= 0,
            age_days <= days,
        )

    rows = db.execute(query).all()

    counts = {name: 0 for name in ("0-1d", "2-7d", "8-30d", "31-90d", "90d+")}
    by_basis: Dict[str, int] = {}
    orphan_links = 0

    for row in rows:
        if dialect == "sqlite":
            computed_age = _python_age_days(row.linked_at)
            if computed_age > days:
                continue
            age_window = _python_window(computed_age)
        else:
            age_window = row.age_window

        counts[age_window] += 1
        basis = row.match_basis or "unknown"
        by_basis[basis] = by_basis.get(basis, 0) + 1
        if row.registry_server_id is None:
            orphan_links += 1

    return {
        "days": days,
        "windows": [
            {"window": name, "count": counts[name]}
            for name in ("0-1d", "2-7d", "8-30d", "31-90d", "90d+")
        ],
        "by_basis": by_basis,
        "orphan_links": orphan_links,
        "total_links": sum(counts.values()),
    }


# Common aliases used by thin routers and service-level callers.
build_age_profile = get_age_profile
compute_age_profile = get_age_profile


router = APIRouter(prefix="/api")


@router.get("/vuln-links/age-profile", response_model=AgeProfileResponse)
def vuln_links_age_profile(
    days: int = Query(default=30, ge=1, le=3650),
    db: Session = Depends(get_session),
) -> AgeProfileResponse:
    return AgeProfileResponse(**get_age_profile(db, days))


service_app = FastAPI()
service_app.include_router(router)


if __name__ == "__main__":
    from datetime import timedelta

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
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    db = TestingSession()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    db.add(McpServerRegistry(server_id="server-present"))
    db.add(
        VulnLink(
            id=1,
            advisory_id="ADV-1",
            server_id="server-missing",
            match_basis="cve",
            match_value="CVE-2024-0001",
            match_confidence=0.9,
            linked_at=now - timedelta(hours=12),
        )
    )
    db.add(
        VulnLink(
            id=2,
            advisory_id="ADV-2",
            server_id="server-present",
            match_basis="package",
            match_value="example-package",
            match_confidence=0.8,
            linked_at=now - timedelta(days=3),
        )
    )
    db.add(
        VulnLink(
            id=3,
            advisory_id="ADV-3",
            server_id="server-present",
            match_basis="cve",
            match_value="CVE-2024-0003",
            match_confidence=0.7,
            linked_at=now - timedelta(days=10),
        )
    )
    db.commit()

    def override_get_session():
        yield db

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get(
        "/api/vuln-links/age-profile", params={"days": 30}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_links"] == 3
    assert payload["orphan_links"] == 1
    assert sum(item["count"] for item in payload["windows"]) == 3
    print("PASS")