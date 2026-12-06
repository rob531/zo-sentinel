"""logic.py -- unauthenticated-access URL shape analysis.

Reads the real McpUnauthAccess model through the application's SQLAlchemy
session and exposes a small FastAPI router for the URL-shape profile.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


class UnauthUrlShape(BaseModel):
    host: str
    path_depth: int
    count: int
    servers: int
    sources: List[str]


class UnauthUrlShapeResponse(BaseModel):
    total_rows: int
    shapes: List[UnauthUrlShape]
    by_source: List[Dict[str, object]]
    generated_at: str


router = APIRouter(prefix="/api", tags=["unauth-access"])


def _source_counts(db: Session, source: Optional[str] = None) -> List[Dict[str, object]]:
    statement = select(
        McpUnauthAccess.source,
        func.count(),
    ).where(McpUnauthAccess.unauth_access != "")

    if source is not None:
        statement = statement.where(McpUnauthAccess.source == source)

    statement = statement.group_by(McpUnauthAccess.source)
    rows = db.execute(statement).all()
    return [
        {"source": row_source or "", "count": int(count)}
        for row_source, count in sorted(
            rows,
            key=lambda item: (item[0] or ""),
        )
    ]


def build_unauth_url_shape_profile(
    db: Session,
    source: Optional[str] = None,
    limit: int = 50,
) -> UnauthUrlShapeResponse:
    """Build the URL-shape profile from exposed unauthenticated-access rows."""
    if limit < 1:
        limit = 1

    statement = select(
        McpUnauthAccess.server_id,
        McpUnauthAccess.url,
        McpUnauthAccess.source,
    ).where(McpUnauthAccess.unauth_access != "")

    if source is not None:
        statement = statement.where(McpUnauthAccess.source == source)

    rows = db.execute(statement).all()
    grouped: Dict[tuple[str, int], Dict[str, object]] = {}

    for server_id, url, row_source in rows:
        try:
            parsed = urlsplit(url or "")
            host = parsed.hostname or ""
            path_depth = len([segment for segment in parsed.path.split("/") if segment])
        except (TypeError, ValueError):
            host = ""
            path_depth = 0

        key = (host, path_depth)
        if key not in grouped:
            grouped[key] = {
                "count": 0,
                "server_ids": set(),
                "sources": set(),
            }

        entry = grouped[key]
        entry["count"] = int(entry["count"]) + 1
        entry["server_ids"].add(server_id)
        entry["sources"].add(row_source or "")

    shape_values = []
    for (host, path_depth), entry in grouped.items():
        shape_values.append(
            UnauthUrlShape(
                host=host,
                path_depth=path_depth,
                count=int(entry["count"]),
                servers=len(entry["server_ids"]),
                sources=sorted(entry["sources"]),
            )
        )

    shape_values.sort(key=lambda shape: (-shape.count, shape.host, shape.path_depth))

    return UnauthUrlShapeResponse(
        total_rows=len(rows),
        shapes=shape_values[:limit],
        by_source=_source_counts(db, source),
        generated_at=datetime.now(timezone.utc).isoformat(),
    )


@router.get(
    "/unauth-access/url-shape",
    response_model=UnauthUrlShapeResponse,
)
def get_unauth_url_shape(
    source: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1),
    db: Session = Depends(get_session),
) -> UnauthUrlShapeResponse:
    return build_unauth_url_shape_profile(db, source=source, limit=limit)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine)

    test_db = TestSession()
    test_db.add_all(
        [
            McpUnauthAccess(
                server_id="server-a",
                source="catalog",
                unauth_access="/open",
                url="https://one.example/a/resource",
            ),
            McpUnauthAccess(
                server_id="server-b",
                source="catalog",
                unauth_access="/open",
                url="https://two.example/resource",
            ),
            McpUnauthAccess(
                server_id="server-c",
                source="catalog",
                unauth_access="/open",
                url="https://one.example/a/other",
            ),
        ]
    )
    test_db.commit()

    def override_get_session():
        yield test_db

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/unauth-access/url-shape")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 3
    assert payload["shapes"][0]["host"] in {"one.example", "two.example"}
    assert payload["shapes"][0]["count"] == sum(
        shape["count"]
        for shape in payload["shapes"]
        if shape["host"] == payload["shapes"][0]["host"]
    )
    assert len(payload["by_source"]) == 1
    print("PASS")
    test_db.close()
    test_engine.dispose()