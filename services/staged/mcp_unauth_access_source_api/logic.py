"""Logic for the MCP unauthenticated-access source breakdown."""

from __future__ import annotations

from typing import Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


def _source_label(source: object) -> str:
    if source is None:
        return "unknown"
    text = str(source).strip()
    return text or "unknown"


def _unauth_label(value: object) -> str:
    if value is None:
        return "null"
    text = str(value).strip().lower()
    return text or "unknown"


def get_unauth_access_sources(
    db: Session, source: Optional[str] = None
) -> Dict[str, object]:
    """Return counts, server counts, and access-value distribution by source."""
    statement = select(
        McpUnauthAccess.source,
        McpUnauthAccess.unauth_access,
        McpUnauthAccess.server_id,
    )
    if source is not None:
        statement = statement.where(McpUnauthAccess.source == source)

    rows = db.execute(statement).all()

    total = len(rows)
    grouped: Dict[str, Dict[str, object]] = {}
    for row_source, unauth_access, server_id in rows:
        source_name = _source_label(row_source)
        bucket = grouped.setdefault(
            source_name,
            {
                "source": source_name,
                "findings": 0,
                "servers": set(),
                "unauth_mix": {},
            },
        )
        bucket["findings"] = int(bucket["findings"]) + 1
        bucket["servers"].add(server_id)
        access_name = _unauth_label(unauth_access)
        mix = bucket["unauth_mix"]
        mix[access_name] = int(mix.get(access_name, 0)) + 1

    by_source = []
    for source_name in sorted(grouped):
        bucket = grouped[source_name]
        by_source.append(
            {
                "source": source_name,
                "findings": bucket["findings"],
                "servers": len(bucket["servers"]),
                "unauth_mix": dict(
                    sorted(bucket["unauth_mix"].items())
                ),
            }
        )

    return {"total": total, "by_source": by_source}


def unauth_access_sources(
    db: Session, source: Optional[str] = None
) -> Dict[str, object]:
    """Compatibility alias for the source-breakdown query."""
    return get_unauth_access_sources(db, source)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as db:
        db.add_all(
            [
                McpUnauthAccess(
                    server_id="server-a",
                    url="https://a.example/mcp",
                    unauth_access="allowed",
                    source="alpha",
                ),
                McpUnauthAccess(
                    server_id="server-b",
                    url="https://b.example/mcp",
                    unauth_access="denied",
                    source="alpha",
                ),
                McpUnauthAccess(
                    server_id="server-c",
                    url="https://c.example/mcp",
                    unauth_access="allowed",
                    source="beta",
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    @test_app.get("/api/mcp/unauth-access/sources")
    def sources_endpoint(
        source: Optional[str] = None,
        db: Session = Depends(get_session),
    ):
        return get_unauth_access_sources(db, source)

    def override_session():
        with SessionLocal() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_session

    response = TestClient(test_app).get(
        "/api/mcp/unauth-access/sources"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert {item["source"] for item in payload["by_source"]} == {
        "alpha",
        "beta",
    }
    alpha = next(item for item in payload["by_source"] if item["source"] == "alpha")
    beta = next(item for item in payload["by_source"] if item["source"] == "beta")
    assert alpha["findings"] == 2
    assert alpha["servers"] == 2
    assert alpha["unauth_mix"] == {"allowed": 1, "denied": 1}
    assert beta["findings"] == 1
    assert beta["servers"] == 1
    assert beta["unauth_mix"] == {"allowed": 1}
    print("PASS")