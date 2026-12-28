"""Logic layer for the MCP unauthenticated access mode distribution service."""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


def get_access_mode_distribution(db: Session) -> Dict[str, object]:
    """Return the access-mode histogram with per-source counts."""
    rows = db.execute(
        select(
            McpUnauthAccess.unauth_access,
            McpUnauthAccess.source,
            func.count(),
        )
        .group_by(McpUnauthAccess.unauth_access, McpUnauthAccess.source)
    ).all()

    modes: Dict[str, List[Dict[str, object]]] = {}
    total = 0

    for unauth_access, source, count in rows:
        mode = unauth_access or "unknown"
        source_name = source or "unknown"
        count_value = int(count)
        total += count_value

        sources = modes.setdefault(mode, [])
        for source_bucket in sources:
            if source_bucket["source"] == source_name:
                source_bucket["count"] = int(source_bucket["count"]) + count_value
                break
        else:
            sources.append({"source": source_name, "count": count_value})

    by_mode = [
        {
            "unauth_access": mode,
            "count": sum(int(item["count"]) for item in sources),
            "sources": sorted(
                sources,
                key=lambda item: str(item["source"]),
            ),
        }
        for mode, sources in sorted(modes.items())
    ]

    return {"total": total, "by_mode": by_mode}


access_mode_distribution = get_access_mode_distribution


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
    McpUnauthAccess.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with TestingSession() as session:
        session.add_all(
            [
                McpUnauthAccess(
                    server_id="server-1",
                    url="http://example.test/1",
                    unauth_access="enabled",
                    source="registry",
                ),
                McpUnauthAccess(
                    server_id="server-2",
                    url="http://example.test/2",
                    unauth_access="enabled",
                    source="registry",
                ),
                McpUnauthAccess(
                    server_id="server-3",
                    url="http://example.test/3",
                    unauth_access="disabled",
                    source="scanner",
                ),
                McpUnauthAccess(
                    server_id="server-4",
                    url="http://example.test/4",
                    unauth_access="enabled",
                    source="scanner",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/unauth/access-mode-distribution")
    def access_mode_distribution_endpoint(db: Session = Depends(get_session)):
        return get_access_mode_distribution(db)

    response = TestClient(test_app).get("/api/unauth/access-mode-distribution")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    assert sum(bucket["count"] for bucket in payload["by_mode"]) == 4
    print("PASS")