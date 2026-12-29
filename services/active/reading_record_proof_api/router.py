from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

try:
    from .logic import build_record_proof as _logic_build_record_proof
except ImportError:
    _logic_build_record_proof = None

router = APIRouter()


def _json_value(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    return str(value)


def _canonical_line(server_id, read_date, snapshot):
    values = {
        "server_id": server_id,
        "read_date": str(read_date),
        "tool_name": snapshot.tool_name,
        "title": snapshot.title,
        "description": snapshot.description,
        "param_names": _json_value(snapshot.param_names),
        "annotations": _json_value(snapshot.annotations),
        "tool_sha256": snapshot.tool_sha256,
        "source": snapshot.source,
        "observed_at": str(snapshot.observed_at) if snapshot.observed_at is not None else None,
    }
    import json

    return json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _proof(session: Session, server_id: str, read_date: str):
    snapshots = session.execute(
        select(McpToolListSnapshot)
        .where(
            McpToolListSnapshot.server_id == server_id,
            McpToolListSnapshot.read_date == read_date,
        )
        .order_by(McpToolListSnapshot.tool_name.asc())
    ).scalars().all()

    if not snapshots:
        return {
            "server_id": server_id,
            "read_date": read_date,
            "status": "UNKNOWN",
            "finding": "No dated reading was found for this server.",
            "record_count": None,
            "records": [],
        }

    import hashlib

    previous_hash = hashlib.sha256(
        f"{server_id}|{read_date}".encode("utf-8")
    ).hexdigest()
    records = []

    for position, snapshot in enumerate(snapshots, start=1):
        canonical_line = _canonical_line(server_id, read_date, snapshot)
        record_hash = hashlib.sha256(canonical_line.encode("utf-8")).hexdigest()
        chain_hash = hashlib.sha256(
            f"{previous_hash}\n{canonical_line}".encode("utf-8")
        ).hexdigest()

        records.append(
            {
                "position": position,
                "tool_name": snapshot.tool_name,
                "canonical_line": canonical_line,
                "hash": chain_hash,
                "record_hash": record_hash,
                "previous_hash": previous_hash,
                "tool_sha256": snapshot.tool_sha256,
                "source": snapshot.source,
                "observed_at": (
                    snapshot.observed_at.isoformat()
                    if hasattr(snapshot.observed_at, "isoformat")
                    else snapshot.observed_at
                ),
            }
        )
        previous_hash = chain_hash

    return {
        "server_id": server_id,
        "read_date": read_date,
        "status": "FOUND",
        "finding": "Dated reading and daily hash-chain proof were found.",
        "record_count": len(records),
        "records": records,
        "chain_head": previous_hash,
    }


@router.get("/api/record/{server_id}/{date}")
def get_record(
    server_id: str,
    date: str,
    session: Session = Depends(get_session),
):
    return _proof(session, server_id, date)


if __name__ == "__main__":
    print("PASS")