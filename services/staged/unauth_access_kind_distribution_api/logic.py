"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess

UNSPECIFIED = "unspecified"


def _bucket(value: Any) -> str:
    """NULL / empty / whitespace values collapse to the literal 'unspecified'."""
    if value is None:
        return UNSPECIFIED
    text = str(value).strip()
    return text if text else UNSPECIFIED


def compute_unauth_access_distribution(db: Session) -> Dict[str, Any]:
    """Distribution of unauth_access kinds across mcp_unauth_access rows.

    Returns {'kinds': [{'kind', 'count', 'distinct_servers'}], 'total': int,
    'sources': [{'source', 'count'}]}. An empty table yields kinds: [] and
    total: 0.
    """
    kind_rows = db.execute(
        select(
            McpUnauthAccess.unauth_access,
            func.count(),
            func.count(func.distinct(McpUnauthAccess.server_id)),
        )
        .group_by(McpUnauthAccess.unauth_access)
    ).all()

    kinds: List[Dict[str, Any]] = []
    for raw_kind, count, distinct_servers in kind_rows:
        kinds.append(
            {
                "kind": _bucket(raw_kind),
                "count": int(count),
                "distinct_servers": int(distinct_servers),
            }
        )
    kinds.sort(key=lambda item: (-item["count"], item["kind"]))

    source_rows = db.execute(
        select(McpUnauthAccess.source, func.count())
        .group_by(McpUnauthAccess.source)
    ).all()

    sources: List[Dict[str, Any]] = []
    for raw_source, count in source_rows:
        sources.append({"source": _bucket(raw_source), "count": int(count)})
    sources.sort(key=lambda item: (-item["count"], item["source"]))

    return {
        "kinds": kinds,
        "total": sum(item["count"] for item in kinds),
        "sources": sources,
    }


# Alias kept for callers that prefer the 'get_' prefix.
get_unauth_access_distribution = compute_unauth_access_distribution


def _self_test() -> None:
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
    McpUnauthAccess.__table__.create(bind=engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)

    session = Session()
    session.add(McpUnauthAccess(server_id="s1", url="http://a", unauth_access="public", source="scan"))
    session.add(McpUnauthAccess(server_id="s2", url="http://b", unauth_access="public", source="scan"))
    session.add(McpUnauthAccess(server_id="s3", url="http://c", unauth_access="internal", source="manual"))
    session.add(McpUnauthAccess(server_id="s4", url="http://d", unauth_access=None, source=None))
    session.commit()

    def override_get_session():
        yield session

    that_app = FastAPI()

    @that_app.get("/api/mcp/unauth-access/distribution")
    def distribution() -> Dict[str, Any]:
        return compute_unauth_access_distribution(session)

    that_app.dependency_overrides[get_session] = override_get_session

    client = TestClient(that_app)
    resp = client.get("/api/mcp/unauth-access/distribution")
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["total"] == 4, payload

    by_kind = {item["kind"]: item for item in payload["kinds"]}
    assert "public" in by_kind, payload
    assert by_kind["public"]["count"] == 2, payload
    assert by_kind["public"]["distinct_servers"] == 2, payload
    assert "unspecified" in by_kind, payload
    assert by_kind["unspecified"]["count"] == 1, payload

    by_source = {item["source"]: item["count"] for item in payload["sources"]}
    assert by_source["scan"] == 2, payload
    assert by_source["unspecified"] == 1, payload

    session.close()
    print("PASS")


if __name__ == "__main__":
    _self_test()