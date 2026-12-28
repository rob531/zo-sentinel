"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

router = APIRouter(prefix="/api", tags=["handshake"])

NONE_SCHEME = "(none)"


def _scheme_of(value: Optional[str]) -> str:
    """Lowercased token before the first space of a www_auth challenge."""
    if value is None:
        return NONE_SCHEME
    token = str(value).strip()
    if not token:
        return NONE_SCHEME
    return token.split()[0].lower()


def www_auth_distribution(db: Session) -> Dict[str, Any]:
    """Summarise the www_auth column of mcp_handshake_readings."""
    total = int(
        db.execute(select(func.count()).select_from(McpHandshakeReading)).scalar() or 0
    )
    with_auth = int(
        db.execute(
            select(func.count())
            .select_from(McpHandshakeReading)
            .where(
                McpHandshakeReading.www_auth.isnot(None),
                func.trim(McpHandshakeReading.www_auth) != "",
            )
        ).scalar()
        or 0
    )

    rows = db.execute(
        select(McpHandshakeReading.server_id, McpHandshakeReading.www_auth)
    ).all()

    counts: Dict[str, int] = {}
    for _server_id, www_auth in rows:
        scheme = _scheme_of(www_auth)
        counts[scheme] = counts.get(scheme, 0) + 1

    schemes: List[Dict[str, Any]] = [
        {"scheme": scheme, "count": count}
        for scheme, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    coverage = round((with_auth / total) * 100.0, 2) if total else 0.0

    return {
        "total_readings": total,
        "with_www_auth": with_auth,
        "without_www_auth": total - with_auth,
        "auth_coverage_pct": coverage,
        "schemes": schemes,
    }


compute_www_auth_distribution = www_auth_distribution


@router.get("/handshake/www-auth-distribution")
def get_www_auth_distribution(
    source: Optional[str] = None,
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return www_auth_distribution(db)


def _create_portable_table(engine) -> None:
    """Create the handshake table in SQLite with portable column types."""
    from sqlalchemy import Column, Integer, MetaData, String, Text
    from sqlalchemy.types import DateTime, JSON

    source = McpHandshakeReading.__table__
    md = MetaData()
    cols = []
    for col in source.columns:
        ctype = col.type
        name = ctype.__class__.__name__
        if name in ("JSONB", "JSON", "ARRAY", "UUID", "ENUM"):
            ctype = Text()
        elif name == "DATETIME":
            ctype = DateTime()
        cols.append(
            Column(
                col.name,
                ctype,
                primary_key=bool(col.primary_key),
                nullable=bool(col.nullable),
            )
        )
    table = Table = None
    from sqlalchemy import Table as _Table

    table = _Table(source.name, md, *cols)
    table.create(bind=engine, checkfirst=True)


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
    try:
        McpHandshakeReading.__table__.create(bind=engine, checkfirst=True)
    except Exception:
        _create_portable_table(engine)

    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    def override_session():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    seed = SessionLocal()
    seed.add_all(
        [
            McpHandshakeReading(
                id=1,
                server_id="srv-1",
                read_date=datetime(2024, 1, 1),
                www_auth="Bearer x",
                source="seed",
            ),
            McpHandshakeReading(
                id=2,
                server_id="srv-2",
                read_date=datetime(2024, 1, 2),
                www_auth="Basic y",
                source="seed",
            ),
            McpHandshakeReading(
                id=3,
                server_id="srv-3",
                read_date=datetime(2024, 1, 3),
                www_auth=None,
                source="seed",
            ),
            McpHandshakeReading(
                id=4,
                server_id="srv-4",
                read_date=datetime(2024, 1, 4),
                www_auth="",
                source="seed",
            ),
        ]
    )
    seed.commit()
    seed.close()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_session

    client = TestClient(that_app)
    response = client.get("/api/handshake/www-auth-distribution")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total_readings"] == 4, payload
    assert payload["with_www_auth"] == 2, payload
    assert payload["without_www_auth"] == 2, payload
    assert payload["auth_coverage_pct"] == 50.0, payload
    scheme_names = {entry["scheme"] for entry in payload["schemes"]}
    assert "bearer" in scheme_names, payload
    assert "basic" in scheme_names, payload
    print("PASS")