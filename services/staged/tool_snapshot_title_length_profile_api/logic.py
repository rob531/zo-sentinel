"""Data and computation layer for the tool snapshot title-length profile API."""

from __future__ import annotations

from typing import Dict, List, Optional

from fastapi import Depends
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


_BANDS = ("0", "1-10", "11-30", "31-80", "81+")
_UNTITLED = or_(
    McpToolListSnapshot.title.is_(None),
    McpToolListSnapshot.title == "",
)


def title_length_profile(
    db: Session, source: Optional[str] = None
) -> Dict[str, object]:
    """Return title-length buckets for MCP tool-list snapshots."""
    filters = []
    if source is not None:
        filters.append(McpToolListSnapshot.source == source)

    title_length = func.length(McpToolListSnapshot.title)
    band = case(
        (_UNTITLED, "0"),
        (title_length.between(1, 10), "1-10"),
        (title_length.between(11, 30), "11-30"),
        (title_length.between(31, 80), "31-80"),
        else_="81+",
    )

    total = db.execute(
        select(func.count())
        .select_from(McpToolListSnapshot)
        .where(*filters)
    ).scalar_one()

    untitled = db.execute(
        select(func.count())
        .select_from(McpToolListSnapshot)
        .where(*filters, _UNTITLED)
    ).scalar_one()

    rows = db.execute(
        select(band, func.count())
        .select_from(McpToolListSnapshot)
        .where(*filters)
        .group_by(band)
    ).all()

    counts = {name: 0 for name in _BANDS}
    for name, count in rows:
        counts[str(name)] = int(count)

    buckets: List[Dict[str, object]] = [
        {"band": name, "count": counts[name]} for name in _BANDS
    ]
    return {
        "source": source,
        "total": int(total),
        "untitled": int(untitled),
        "buckets": buckets,
    }


def get_title_length_profile(
    db: Session, source: Optional[str] = None
) -> Dict[str, object]:
    """Compatibility wrapper for callers using the get_* naming convention."""
    return title_length_profile(db, source)


def compute_title_length_profile(
    db: Session, source: Optional[str] = None
) -> Dict[str, object]:
    """Compatibility wrapper for callers using the compute_* naming convention."""
    return title_length_profile(db, source)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    server_id=1,
                    tool_name="empty",
                    title="",
                    description="",
                    source="seed",
                    read_date="2024-01-01",
                ),
                McpToolListSnapshot(
                    server_id=1,
                    tool_name="short",
                    title="ab",
                    description="",
                    source="seed",
                    read_date="2024-01-01",
                ),
                McpToolListSnapshot(
                    server_id=1,
                    tool_name="medium-one",
                    title="12345678901",
                    description="",
                    source="seed",
                    read_date="2024-01-01",
                ),
                McpToolListSnapshot(
                    server_id=1,
                    tool_name="medium-two",
                    title="12345678901234567890",
                    description="",
                    source="seed",
                    read_date="2024-01-01",
                ),
                McpToolListSnapshot(
                    server_id=1,
                    tool_name="long",
                    title="x" * 40,
                    description="",
                    source="seed",
                    read_date="2024-01-01",
                ),
                McpToolListSnapshot(
                    server_id=1,
                    tool_name="very-long",
                    title="x" * 90,
                    description="",
                    source="seed",
                    read_date="2024-01-01",
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    @that_app.get("/api/tools/title-length-profile")
    def profile_endpoint(source: Optional[str] = None, db: Session = Depends(get_session)):
        return title_length_profile(db, source)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get(
        "/api/tools/title-length-profile", params={"source": "seed"}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 6
    assert payload["untitled"] == 1
    assert next(
        bucket["count"]
        for bucket in payload["buckets"]
        if bucket["band"] == "11-30"
    ) == 2
    print("PASS")