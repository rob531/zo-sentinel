"""Title and description coverage for MCP tool-list snapshots."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict

from fastapi import Depends, FastAPI
from sqlalchemy import and_, case, func, not_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def title_presence_metrics(db: Session) -> Dict[str, Any]:
    """Return title/description coverage and a per-source breakdown."""
    title_present = and_(
        McpToolListSnapshot.title.is_not(None),
        func.trim(McpToolListSnapshot.title) != "",
    )
    description_present = and_(
        McpToolListSnapshot.description.is_not(None),
        func.trim(McpToolListSnapshot.description) != "",
    )
    neither_present = and_(not_(title_present), not_(description_present))

    totals = db.execute(
        select(
            func.count(McpToolListSnapshot.id).label("total"),
            func.sum(case((title_present, 1), else_=0)).label("with_title"),
            func.sum(case((description_present, 1), else_=0)).label(
                "with_description"
            ),
            func.sum(case((neither_present, 1), else_=0)).label("with_neither"),
        )
    ).one()

    total = int(totals.total or 0)
    with_title = int(totals.with_title or 0)
    with_description = int(totals.with_description or 0)
    with_neither = int(totals.with_neither or 0)

    source_rows = db.execute(
        select(
            McpToolListSnapshot.source.label("source"),
            func.count(McpToolListSnapshot.id).label("total"),
            func.sum(case((title_present, 1), else_=0)).label("with_title"),
        )
        .group_by(McpToolListSnapshot.source)
        .order_by(McpToolListSnapshot.source)
    ).all()

    by_source = [
        {
            "source": source or "unknown",
            "total": int(source_total or 0),
            "with_title": int(source_with_title or 0),
        }
        for source, source_total, source_with_title in source_rows
    ]

    return {
        "total": total,
        "with_title": with_title,
        "with_description": with_description,
        "with_neither": with_neither,
        "title_pct": (with_title * 100.0 / total) if total else 0.0,
        "description_pct": (
            (with_description * 100.0 / total) if total else 0.0
        ),
        "by_source": by_source,
    }


title_presence = title_presence_metrics
title_presence_summary = title_presence_metrics
compute_title_presence = title_presence_metrics
get_title_presence = title_presence_metrics


if __name__ == "__main__":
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
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    def override_session():
        with SessionLocal() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_session

    @test_app.get("/api/tools/title-presence")
    def title_presence_endpoint(db: Session = Depends(get_session)):
        return title_presence_metrics(db)

    with SessionLocal() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id=1,
                    read_date=date(2024, 1, 1),
                    tool_name="title-only",
                    title="A title",
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id=1,
                    read_date=date(2024, 1, 1),
                    tool_name="description-only",
                    description="A description",
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id=1,
                    read_date=date(2024, 1, 1),
                    tool_name="both",
                    title="A title",
                    description="A description",
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id=1,
                    read_date=date(2024, 1, 1),
                    tool_name="neither",
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get("/api/tools/title-presence")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total"] == 4
    assert payload["with_title"] == 2
    assert payload["with_description"] == 2
    assert payload["with_neither"] == 1
    assert payload["title_pct"] == 50.0
    assert payload["description_pct"] == 50.0
    assert len(payload["by_source"]) == 1
    assert payload["by_source"][0]["total"] == 4
    assert payload["by_source"][0]["with_title"] == 2
    print("PASS")