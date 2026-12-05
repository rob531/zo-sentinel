"""logic.py -- data/computation layer for unauth_access_source_mix service.

Provides compute_source_mix which aggregates McpUnauthAccess rows by source and
unauth_access classification over a recent time window.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess

router = APIRouter()


def _coalesce(value: Any) -> str:
    """Return value or the literal string 'unknown' when falsy."""
    return value if value else "unknown"


def compute_source_mix(db: Session, days: int = 30, limit: int = 20) -> Dict[str, Any]:
    """Aggregate unauth access data.

    Returns a dict matching the contract:
    {
        "total_servers": int,
        "by_source": [{"source": str, "count": int, "servers": int}, ...],
        "by_class": [{"unauth_access": str, "count": int}, ...],
        "top_servers": [
            {"server_id": str, "url": str, "source": str, "updated_at": str}, ...
        ],
        "generated_at": str,
    }
    """
    cutoff = datetime.utcnow() - timedelta(days=days)

    # total distinct servers in the window
    total_servers = db.execute(
        select(func.count(func.distinct(McpUnauthAccess.server_id))).where(
            McpUnauthAccess.updated_at >= cutoff
        )
    ).scalar_one()

    # rows grouped by source
    source_rows = db.execute(
        select(
            McpUnauthAccess.source,
            func.count(),
            func.count(func.distinct(McpUnauthAccess.server_id)),
        )
        .where(McpUnauthAccess.updated_at >= cutoff)
        .group_by(McpUnauthAccess.source)
    ).all()
    by_source: List[Dict[str, Any]] = []
    for src, cnt, srv_cnt in source_rows:
        src = _coalesce(src)
        by_source.append({"source": src, "count": int(cnt), "servers": int(srv_cnt)})

    # rows grouped by unauth_access classification
    class_rows = db.execute(
        select(McpUnauthAccess.unauth_access, func.count())
        .where(McpUnauthAccess.updated_at >= cutoff)
        .group_by(McpUnauthAccess.unauth_access)
    ).all()
    by_class: List[Dict[str, Any]] = []
    for cls, cnt in class_rows:
        cls = _coalesce(cls)
        by_class.append({"unauth_access": cls, "count": int(cnt)})

    # top servers by most recent updated_at
    top_rows = db.execute(
        select(
            McpUnauthAccess.server_id,
            McpUnauthAccess.url,
            McpUnauthAccess.source,
            McpUnauthAccess.updated_at,
        )
        .where(McpUnauthAccess.updated_at >= cutoff)
        .order_by(desc(McpUnauthAccess.updated_at))
        .limit(limit)
    ).all()
    top_servers: List[Dict[str, Any]] = []
    for srv_id, url, src, upd in top_rows:
        top_servers.append(
            {
                "server_id": srv_id,
                "url": url,
                "source": _coalesce(src),
                "updated_at": upd.isoformat(),
            }
        )

    return {
        "total_servers": int(total_servers),
        "by_source": by_source,
        "by_class": by_class,
        "top_servers": top_servers,
        "generated_at": datetime.utcnow().isoformat(),
    }


@router.get("/api/unauth/source-mix")
def get_source_mix(
    days: int = Query(30, ge=1),
    limit: int = Query(20, ge=1),
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """FastAPI endpoint exposing compute_source_mix."""
    return compute_source_mix(db, days=days, limit=limit)


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this module directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import sys
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Build an in‑memory SQLite DB that mirrors the real models
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # Import Base from the app's model module (it is the declarative base)
    from app.models import Base  # type: ignore

    Base.metadata.create_all(engine)
    TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # Dependency override yielding a test session
    def get_test_session() -> Session:  # pragma: no cover
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    # Seed test data (4 rows, 2 sources, 2 classes)
    now = datetime.utcnow()
    seed = [
        McpUnauthAccess(
            server_id="srv-1",
            url="https://example.com/1",
            unauth_access="class-a",
            source="src-1",
            updated_at=now - timedelta(days=1),
        ),
        McpUnauthAccess(
            server_id="srv-2",
            url="https://example.com/2",
            unauth_access="class-a",
            source="src-1",
            updated_at=now - timedelta(days=2),
        ),
        McpUnauthAccess(
            server_id="srv-3",
            url="https://example.com/3",
            unauth_access="class-b",
            source="src-2",
            updated_at=now - timedelta(days=3),
        ),
        McpUnauthAccess(
            server_id="srv-4",
            url="https://example.com/4",
            unauth_access="class-b",
            source="src-2",
            updated_at=now - timedelta(days=4),
        ),
    ]
    with TestSession() as s:
        s.add_all(seed)
        s.commit()

    # Assemble FastAPI app with router and override
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = get_test_session

    client = TestClient(app)

    resp = client.get("/api/unauth/source-mix?days=30&limit=20")
    if resp.status_code != 200:
        print(f"FAIL: unexpected status {resp.status_code}", file=sys.stderr)
        sys.exit(1)

    data = resp.json()
    try:
        assert data["total_servers"] == 4
        assert len(data["by_source"]) == 2
        assert len(data["by_class"]) == 2
        assert len(data["top_servers"]) <= 20
    except AssertionError as e:
        print(f"FAIL: {e}", file=sys.stderr)
        sys.exit(1)

    print("PASS")