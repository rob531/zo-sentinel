"""Data and computation layer for listing-history server change depth."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


BUCKET_LABELS = ("1", "2-3", "4-10", ">10")
_TOKEN_SEPARATOR = re.compile(r"[,;\s|]+")


def _field_tokens(value: Any) -> Set[str]:
    """Extract distinct changed-field names from supported stored representations."""
    if value is None:
        return set()

    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")

    if isinstance(value, dict):
        value = list(value.keys())
    elif isinstance(value, (list, tuple, set)):
        value = list(value)
    else:
        text = str(value).strip()
        if not text:
            return set()
        if text[0] in "[{\"":
            try:
                value = json.loads(text)
            except (TypeError, ValueError, json.JSONDecodeError):
                value = text
        else:
            value = text

    if isinstance(value, dict):
        return {str(token).strip() for token in value if str(token).strip()}
    if isinstance(value, (list, tuple, set)):
        tokens: Set[str] = set()
        for item in value:
            tokens.update(_field_tokens(item))
        return tokens
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    return {
        token
        for token in _TOKEN_SEPARATOR.split(str(value).strip())
        if token
    }


def _bucket_for(revisions: int) -> str:
    if revisions <= 1:
        return "1"
    if revisions <= 3:
        return "2-3"
    if revisions <= 10:
        return "4-10"
    return ">10"


def compute_server_change_depth(db: Session) -> Dict[str, Any]:
    """Compute revision depth, changed-field depth, and server bucket counts."""
    rows = db.execute(
        select(
            McpListingHistory.server_id,
            McpListingHistory.listing_sha256,
            McpListingHistory.changed_fields,
        )
    ).all()

    revisions_by_server: Dict[str, Set[str]] = {}
    changed_fields_by_server: Dict[str, Set[str]] = {}

    for server_id, listing_sha256, changed_fields in rows:
        if server_id is None:
            continue
        server_key = str(server_id)
        revisions_by_server.setdefault(server_key, set())
        changed_fields_by_server.setdefault(server_key, set())
        if listing_sha256 is not None:
            revisions_by_server[server_key].add(str(listing_sha256))
        changed_fields_by_server[server_key].update(_field_tokens(changed_fields))

    bucket_counts = {label: 0 for label in BUCKET_LABELS}
    server_rows: List[Dict[str, Any]] = []

    for server_id, revisions in revisions_by_server.items():
        revision_count = len(revisions)
        changed_field_count = len(changed_fields_by_server.get(server_id, set()))
        bucket_counts[_bucket_for(revision_count)] += 1
        server_rows.append(
            {
                "server_id": server_id,
                "revisions": revision_count,
                "changed_field_tokens": changed_field_count,
            }
        )

    server_rows.sort(
        key=lambda item: (
            -item["revisions"],
            -item["changed_field_tokens"],
            item["server_id"],
        )
    )

    return {
        "servers": len(server_rows),
        "buckets": [
            {"bucket": label, "server_count": bucket_counts[label]}
            for label in BUCKET_LABELS
        ],
        "top_servers": server_rows,
    }


compute_change_depth = compute_server_change_depth
server_change_depth = compute_server_change_depth
server_change_depth_stats = compute_server_change_depth
build_change_depth_report = compute_server_change_depth
get_server_change_depth = compute_server_change_depth


def _self_test() -> None:
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as session:
        session.add_all(
            [
                McpListingHistory(
                    server_id="server-a",
                    listing_sha256="a-1",
                    changed_fields="name",
                ),
                McpListingHistory(
                    server_id="server-b",
                    listing_sha256="b-1",
                    changed_fields="name,description",
                ),
                McpListingHistory(
                    server_id="server-b",
                    listing_sha256="b-2",
                    changed_fields="description tools",
                ),
                McpListingHistory(
                    server_id="server-c",
                    listing_sha256="c-1",
                    changed_fields="name",
                ),
                McpListingHistory(
                    server_id="server-c",
                    listing_sha256="c-2",
                    changed_fields="name,description",
                ),
                McpListingHistory(
                    server_id="server-c",
                    listing_sha256="c-3",
                    changed_fields="description,tools",
                ),
            ]
        )
        session.commit()

        def override_get_session():
            with session_factory() as override_session:
                yield override_session

        that_app = FastAPI()
        that_app.dependency_overrides[get_session] = override_get_session

        @that_app.get("/api/listing-history/server-change-depth")
        def endpoint(session: Session = Depends(get_session)):
            return compute_server_change_depth(session)

        report = endpoint(session)
        assert report["servers"] == 3
        assert report["buckets"] == [
            {"bucket": "1", "server_count": 1},
            {"bucket": "2-3", "server_count": 2},
            {"bucket": "4-10", "server_count": 0},
            {"bucket": ">10", "server_count": 0},
        ]
        assert report["top_servers"][0]["server_id"] == "server-c"
        assert report["top_servers"][0]["revisions"] == 3
        assert report["top_servers"][0]["changed_field_tokens"] == 3

    print("PASS")


if __name__ == "__main__":
    _self_test()