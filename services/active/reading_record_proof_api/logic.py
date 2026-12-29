"""Logic for dated MCP tool-list records and their daily hash-chain proofs."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Union

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

router = APIRouter()

_DATE_INPUT = Union[str, date]
_ZERO_HASH = "0" * 64
_CHAIN_ALGORITHM = "sha256(previous_chain_sha256 + '\\n' + canonical_line)"


def _date_string(value: _DATE_INPUT) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError) as exc:
        raise ValueError("read_date must be an ISO-8601 date") from exc


def _json_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        items = list(value)
        if isinstance(value, set):
            items.sort(key=lambda item: json.dumps(item, sort_keys=True, default=str))
        return [_json_value(item) for item in items]
    return value


def canonical_snapshot(snapshot: McpToolListSnapshot) -> Dict[str, Any]:
    """Return the canonical semantic representation of one tool snapshot."""
    return {
        "annotations": _json_value(snapshot.annotations),
        "description": snapshot.description,
        "observed_at": _json_value(snapshot.observed_at),
        "param_names": _json_value(snapshot.param_names),
        "read_date": _date_string(snapshot.read_date),
        "server_id": snapshot.server_id,
        "source": snapshot.source,
        "title": snapshot.title,
        "tool_name": snapshot.tool_name,
        "tool_sha256": snapshot.tool_sha256,
    }


def canonical_snapshot_line(snapshot: McpToolListSnapshot) -> str:
    """Serialize one snapshot as deterministic, single-line canonical JSON."""
    return json.dumps(
        canonical_snapshot(snapshot),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def canonical_record_line(
    server_id: str,
    read_date: _DATE_INPUT,
    snapshots: Sequence[McpToolListSnapshot],
) -> str:
    """Serialize all tool observations in one dated server reading."""
    payload = {
        "read_date": _date_string(read_date),
        "server_id": server_id,
        "tools": [canonical_snapshot(snapshot) for snapshot in snapshots],
    }
    return json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _chain_hash(previous_chain_sha256: str, canonical_line: str) -> str:
    return _sha256(f"{previous_chain_sha256}\n{canonical_line}")


def _group_snapshots(
    snapshots: Iterable[McpToolListSnapshot],
) -> Dict[str, List[McpToolListSnapshot]]:
    grouped: Dict[str, List[McpToolListSnapshot]] = defaultdict(list)
    for snapshot in snapshots:
        grouped[snapshot.server_id].append(snapshot)
    for rows in grouped.values():
        rows.sort(key=lambda row: row.tool_name)
    return dict(grouped)


def build_daily_chain(
    snapshots: Iterable[McpToolListSnapshot],
) -> List[Dict[str, Any]]:
    """Build the deterministic chain of all known server readings for a date."""
    grouped = _group_snapshots(snapshots)
    chain: List[Dict[str, Any]] = []
    previous_hash = _ZERO_HASH

    for position, server_id in enumerate(sorted(grouped), start=1):
        line = canonical_record_line(
            server_id,
            grouped[server_id][0].read_date,
            grouped[server_id],
        )
        record_hash = _sha256(line)
        current_hash = _chain_hash(previous_hash, line)
        chain.append(
            {
                "canonical_line": line,
                "chain_index": position,
                "chain_sha256": current_hash,
                "position": position,
                "previous_chain_sha256": previous_hash,
                "record_sha256": record_hash,
                "server_id": server_id,
            }
        )
        previous_hash = current_hash

    return chain


def build_record_proof(
    db: Session,
    server_id: str,
    read_date: _DATE_INPUT,
) -> Dict[str, Any]:
    """Return a dated reading and its proof, or an explicit UNKNOWN finding."""
    normalized_date = _date_string(read_date)
    snapshots = list(
        db.execute(
            select(McpToolListSnapshot)
            .where(McpToolListSnapshot.read_date == normalized_date)
            .order_by(
                McpToolListSnapshot.server_id,
                McpToolListSnapshot.tool_name,
            )
        )
        .scalars()
        .all()
    )
    grouped = _group_snapshots(snapshots)
    target_snapshots = grouped.get(server_id)

    if not target_snapshots:
        return {
            "finding": "No tool-list snapshot was recorded for this server and date.",
            "read_date": normalized_date,
            "server_id": server_id,
            "status": "UNKNOWN",
        }

    canonical_line = canonical_record_line(
        server_id,
        normalized_date,
        target_snapshots,
    )
    record_sha256 = _sha256(canonical_line)
    daily_chain = build_daily_chain(snapshots)
    chain_entry = next(entry for entry in daily_chain if entry["server_id"] == server_id)

    tools = []
    for snapshot in target_snapshots:
        tool_line = canonical_snapshot_line(snapshot)
        tools.append(
            {
                "canonical_line": tool_line,
                "description": snapshot.description,
                "observed_at": _json_value(snapshot.observed_at),
                "param_names": _json_value(snapshot.param_names),
                "snapshot_sha256": _sha256(tool_line),
                "title": snapshot.title,
                "tool_name": snapshot.tool_name,
                "tool_sha256": snapshot.tool_sha256,
            }
        )

    return {
        "canonical_line": canonical_line,
        "chain": {
            "algorithm": _CHAIN_ALGORITHM,
            "chain_index": chain_entry["chain_index"],
            "chain_sha256": chain_entry["chain_sha256"],
            "position": chain_entry["position"],
            "previous_chain_sha256": chain_entry["previous_chain_sha256"],
        },
        "read_date": normalized_date,
        "record_sha256": record_sha256,
        "server_id": server_id,
        "status": "KNOWN",
        "tool_count": len(target_snapshots),
        "tools": tools,
    }


def get_record_proof(
    db: Session,
    server_id: str,
    read_date: _DATE_INPUT,
) -> Dict[str, Any]:
    """Compatibility name for callers that request the record proof directly."""
    return build_record_proof(db, server_id, read_date)


@router.get("/api/record/{server_id}/{read_date}")
def record_proof(
    server_id: str,
    read_date: date,
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """Return the canonical record, hash, and daily-chain position."""
    return build_record_proof(db, server_id, read_date)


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
    McpToolListSnapshot.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    db = SessionLocal()

    db.add(
        McpToolListSnapshot(
            annotations={"scope": "test"},
            description="A self-test tool",
            observed_at=datetime(2026, 12, 29, 12, 0, 0),
            param_names=["value"],
            read_date=date(2026, 12, 29),
            server_id="self-test-server",
            source="self-test",
            title="Self-test",
            tool_name="self_test_tool",
            tool_sha256="a" * 64,
        )
    )
    db.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: db

    with TestClient(test_app) as client:
        response = client.get("/api/record/self-test-server/2026-12-29")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "KNOWN"
        assert body["tool_count"] == 1
        assert len(body["record_sha256"]) == 64
        assert len(body["chain"]["chain_sha256"]) == 64
        assert body["chain"]["position"] == 1

        missing = client.get("/api/record/missing-server/2026-12-29")
        assert missing.status_code == 200, missing.text
        assert missing.json()["status"] == "UNKNOWN"

    db.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()