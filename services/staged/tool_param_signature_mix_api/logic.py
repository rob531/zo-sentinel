from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _param_names(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return [value]
    if not isinstance(value, (list, tuple)):
        return [str(value)]
    return ["" if item is None else str(item) for item in value]


def get_param_signature_mix(db: Session, limit: int = 25) -> Dict[str, Any]:
    """Return the most common parameter-name signatures in the snapshot table."""
    rows = db.execute(
        select(
            McpToolListSnapshot.param_names,
            McpToolListSnapshot.tool_sha256,
            McpToolListSnapshot.server_id,
        )
    ).all()

    grouped: Dict[str, Dict[str, set]] = {}
    for param_names, tool_sha256, server_id in rows:
        signature = "|".join(sorted(_param_names(param_names)))
        group = grouped.setdefault(signature, {"tools": set(), "servers": set()})
        if tool_sha256 is not None:
            group["tools"].add(str(tool_sha256))
        if server_id is not None:
            group["servers"].add(str(server_id))

    counts = {
        signature: (len(group["tools"]), len(group["servers"]))
        for signature, group in grouped.items()
    }
    total_tool_memberships = sum(tool_count for tool_count, _ in counts.values())

    ordered = sorted(
        grouped,
        key=lambda signature: (-counts[signature][0], signature),
    )
    if limit < 0:
        limit = 0

    signatures = []
    for signature in ordered[:limit]:
        tool_count, server_count = counts[signature]
        signatures.append(
            {
                "signature": signature,
                "tool_count": tool_count,
                "server_count": server_count,
                "share": (
                    tool_count / total_tool_memberships
                    if total_tool_memberships
                    else 0.0
                ),
            }
        )

    return {
        "total_distinct_signatures": len(grouped),
        "signatures": signatures,
    }


def _self_test() -> None:
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.metadata.create_all(test_engine)
    test_session = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    rows = [
        McpToolListSnapshot(
            id=1,
            server_id="server-a",
            read_date=now,
            tool_name="alpha",
            param_names=["zeta", "alpha"],
            tool_sha256="sha-alpha-1",
            observed_at=now,
        ),
        McpToolListSnapshot(
            id=2,
            server_id="server-b",
            read_date=now,
            tool_name="beta",
            param_names=["alpha", "zeta"],
            tool_sha256="sha-beta-1",
            observed_at=now,
        ),
        McpToolListSnapshot(
            id=3,
            server_id="server-c",
            read_date=now,
            tool_name="gamma",
            param_names=["only"],
            tool_sha256="sha-gamma-1",
            observed_at=now,
        ),
        McpToolListSnapshot(
            id=4,
            server_id="server-d",
            read_date=now,
            tool_name="delta",
            param_names=["left", "right"],
            tool_sha256="sha-delta-1",
            observed_at=now,
        ),
    ]
    with test_session() as db:
        db.add_all(rows)
        db.commit()

    def override_get_session():
        with test_session() as db:
            yield db

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/tools/param-signature")
    def param_signature_endpoint(
        limit: int = 25,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return get_param_signature_mix(db, limit)

    with TestClient(test_app) as client:
        response = client.get("/api/tools/param-signature")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_distinct_signatures"] == 3
        assert len(payload["signatures"]) == 3
        assert payload["signatures"][0]["signature"] == "alpha|zeta"
        assert payload["signatures"][0]["tool_count"] == 2
        assert all(
            payload["signatures"][index]["tool_count"]
            >= payload["signatures"][index + 1]["tool_count"]
            for index in range(len(payload["signatures"]) - 1)
        )

    print("PASS")


if __name__ == "__main__":
    _self_test()