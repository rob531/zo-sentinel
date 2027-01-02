"""Logic for the handshake tools SHA-256 reuse signal."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import and_, distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def _non_empty_hash_filter():
    return and_(
        McpHandshakeReading.tools_sha256.is_not(None),
        McpHandshakeReading.tools_sha256 != "",
    )


def get_handshake_tools_sha256_reuse_payload(db: Session) -> Dict[str, Any]:
    """Return hashes used by multiple distinct servers.

    This is an identifier-hygiene signal and does not make a security
    judgement about the servers or their tools.
    """
    hash_filter = _non_empty_hash_filter()

    distinct_hash_rows = db.execute(
        select(McpHandshakeReading.tools_sha256)
        .where(hash_filter)
        .distinct()
    ).all()
    distinct_hashes = {row[0] for row in distinct_hash_rows}

    shared_hash_rows = db.execute(
        select(
            McpHandshakeReading.tools_sha256,
            func.count(distinct(McpHandshakeReading.server_id)).label("server_count"),
            func.count().label("total_readings"),
        )
        .where(hash_filter)
        .group_by(McpHandshakeReading.tools_sha256)
        .having(func.count(distinct(McpHandshakeReading.server_id)) > 1)
    ).all()

    shared_hashes = {row.tools_sha256 for row in shared_hash_rows}
    shared_server_rows = db.execute(
        select(
            McpHandshakeReading.tools_sha256,
            McpHandshakeReading.server_id,
        )
        .where(
            hash_filter,
            McpHandshakeReading.tools_sha256.in_(shared_hashes),
        )
        .distinct()
    ).all()

    servers_by_hash: Dict[str, set[str]] = {}
    for tools_sha256, server_id in shared_server_rows:
        servers_by_hash.setdefault(tools_sha256, set()).add(str(server_id))

    reused_hashes: List[Dict[str, Any]] = []
    for row in sorted(shared_hash_rows, key=lambda item: item.tools_sha256):
        server_ids = sorted(servers_by_hash.get(row.tools_sha256, set()))
        reused_hashes.append(
            {
                "tools_sha256": row.tools_sha256,
                "server_count": int(row.server_count),
                "server_ids": server_ids,
                "total_readings": int(row.total_readings),
            }
        )

    protocol_rows = db.execute(
        select(
            McpHandshakeReading.protocol_version,
            func.count(distinct(McpHandshakeReading.tools_sha256)).label(
                "reused_hashes"
            ),
        )
        .where(hash_filter, McpHandshakeReading.tools_sha256.in_(shared_hashes))
        .group_by(McpHandshakeReading.protocol_version)
        .order_by(McpHandshakeReading.protocol_version)
    ).all()

    by_protocol = [
        {
            "protocol_version": row.protocol_version,
            "reused_hashes": int(row.reused_hashes),
        }
        for row in protocol_rows
    ]

    servers_with_shared_tools = {
        server_id
        for entry in reused_hashes
        for server_id in entry["server_ids"]
    }

    return {
        "reused_hashes": reused_hashes,
        "summary": {
            "distinct_hashes": len(distinct_hashes),
            "reused_hashes": len(reused_hashes),
            "servers_with_shared_tools": len(servers_with_shared_tools),
        },
        "by_protocol": by_protocol,
    }


# Compatibility names for thin routers and contract callers.
get_handshake_tools_sha256_reuse = get_handshake_tools_sha256_reuse_payload
get_payload = get_handshake_tools_sha256_reuse_payload
build_payload = get_handshake_tools_sha256_reuse_payload


def _self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    testing_session = sessionmaker(bind=engine)()

    testing_session.add_all(
        [
            McpHandshakeReading(
                read_date=date(2025, 1, 1),
                server_id="server-a",
                tools_sha256="shared-hash",
            ),
            McpHandshakeReading(
                read_date=date(2025, 1, 2),
                server_id="server-a",
                tools_sha256="shared-hash",
            ),
            McpHandshakeReading(
                read_date=date(2025, 1, 2),
                server_id="server-b",
                tools_sha256="shared-hash",
            ),
            McpHandshakeReading(
                read_date=date(2025, 1, 3),
                server_id="server-c",
                tools_sha256="unique-hash",
            ),
            McpHandshakeReading(
                read_date=date(2025, 1, 4),
                server_id="server-d",
                tools_sha256=None,
            ),
        ]
    )
    testing_session.commit()

    def override_get_session():
        yield testing_session

    that_app = FastAPI()

    @that_app.get("/api/handshake/tools-sha256-reuse")
    def handshake_tools_sha256_reuse(db: Session = Depends(get_session)):
        return get_handshake_tools_sha256_reuse_payload(db)

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/handshake/tools-sha256-reuse")
    assert response.status_code == 200
    payload = response.json()
    assert payload["summary"]["reused_hashes"] == 1
    assert payload["reused_hashes"][0]["server_count"] == 2
    assert payload["reused_hashes"][0]["tools_sha256"] == "shared-hash"
    assert all(
        entry["tools_sha256"] is not None
        and entry["tools_sha256"] != ""
        for entry in payload["reused_hashes"]
    )
    print("PASS")


if __name__ == "__main__":
    _self_test()