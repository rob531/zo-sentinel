"""logic.py -- name token distribution computation over the registry."""

from __future__ import annotations

import re
from typing import Dict

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry


TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9]+")
STOPWORDS = {
    "and",
    "for",
    "from",
    "the",
    "this",
    "that",
    "with",
    "mcp",
}


def _tokens_for_name(name: str) -> list[str]:
    """Return normalised product/vendor-like tokens from a registry name."""
    tokens = []
    for token in TOKEN_SPLIT_RE.split(name.lower()):
        if len(token) < 3 or token in STOPWORDS:
            continue
        tokens.append(token)
    return tokens


def name_token_distribution(db: Session, n: int = 25) -> Dict[str, object]:
    """Compute the most common tokens in non-empty registry names.

    ``count`` is the number of name occurrences for a token, while ``servers``
    is the number of distinct server IDs whose name contains that token.
    """
    limit = max(1, min(100, int(n)))
    names = db.execute(
        select(McpServerRegistry.name).where(
            McpServerRegistry.name.is_not(None)
        )
    ).scalars()

    token_counts: Dict[str, int] = {}
    token_servers: Dict[str, set[str]] = {}
    total_servers = 0

    for name in names:
        if name is None or not name.strip():
            continue
        total_servers += 1
        for token in _tokens_for_name(name):
            token_counts[token] = token_counts.get(token, 0) + 1
            token_servers.setdefault(token, set()).add(str(name))

    # The query above intentionally selects names only; server IDs are fetched
    # in a second pass so distinct-server counts remain correct for duplicate
    # registry names.
    server_rows = db.execute(
        select(McpServerRegistry.server_id, McpServerRegistry.name).where(
            McpServerRegistry.name.is_not(None)
        )
    ).all()
    server_ids_by_token: Dict[str, set[str]] = {}
    for server_id, name in server_rows:
        if name is None or not name.strip():
            continue
        for token in _tokens_for_name(name):
            server_ids_by_token.setdefault(token, set()).add(str(server_id))

    ordered_tokens = sorted(
        token_counts.items(), key=lambda item: (-item[1], item[0])
    )[:limit]
    return {
        "total_servers": total_servers,
        "distinct_tokens": len(token_counts),
        "tokens": [
            {
                "token": token,
                "count": count,
                "servers": len(server_ids_by_token.get(token, set())),
            }
            for token, count in ordered_tokens
        ],
    }


def get_name_token_distribution(
    db: Session = Depends(get_session), n: int = 25
) -> Dict[str, object]:
    """FastAPI-facing dependency wrapper for the token distribution."""
    return name_token_distribution(db, n)


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(bind=engine)
    session = Session(engine)
    session.add_all(
        [
            McpServerRegistry(server_id="github-1", name="GitHub MCP"),
            McpServerRegistry(
                server_id="github-enterprise-1", name="GitHub Enterprise MCP"
            ),
            McpServerRegistry(server_id="slack-1", name="Slack MCP"),
        ]
    )
    session.commit()

    that_app = FastAPI()

    @that_app.get("/api/registry/name-token-distribution")
    def distribution(
        n: int = 25, db: Session = Depends(get_session)
    ) -> Dict[str, object]:
        return name_token_distribution(db, n)

    def override_session():
        yield session

    that_app.dependency_overrides[get_session] = override_session
    response = TestClient(that_app).get(
        "/api/registry/name-token-distribution?n=25"
    )
    assert response.status_code == 200
    payload = response.json()
    tokens = {item["token"]: item for item in payload["tokens"]}
    assert tokens["github"]["servers"] == 2
    assert tokens["slack"]["servers"] == 1
    assert payload["distinct_tokens"] >= 2
    print("PASS")