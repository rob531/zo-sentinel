"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

try:  # relative import keeps the module package-portable
    from .logic import hash_duplicate_stats as _logic_stats
except Exception:  # pragma: no cover - logic.py not present in this build
    _logic_stats = None

router = APIRouter(prefix="/api", tags=["ask-corpus"])


def _epoch(value: datetime | None) -> float | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).timestamp()


def _hash_duplicate_stats(db: Session, top_n: int = 10) -> dict:
    """Aggregate duplicate/near-duplicate documents by content_hash."""
    rows = db.execute(
        select(AskCorpusDoc.server_id, AskCorpusDoc.content_hash, AskCorpusDoc.indexed_at)
    ).all()

    groups: dict[str, list[tuple[str | None, float | None]]] = {}
    for server_id, content_hash, indexed_at in rows:
        if content_hash is None:
            continue
        groups.setdefault(str(content_hash), []).append(
            (str(server_id) if server_id is not None else "", _epoch(indexed_at))
        )

    entries = []
    for content_hash, items in groups.items():
        stamps = [t for _, t in items if t is not None]
        server_ids = sorted({s for s, _ in items})
        row_count = len(items)
        if len(stamps) >= 2:
            span = int(round(max(stamps) - min(stamps)))
        else:
            span = 0
        entries.append(
            {
                "content_hash": content_hash,
                "row_count": row_count,
                "server_count": len(server_ids),
                "server_ids": server_ids,
                "age_span_seconds": span,
            }
        )

    duplicate_entries = [e for e in entries if e["row_count"] > 1]
    cross_server = [e for e in duplicate_entries if e["server_count"] > 1]
    same_server = [e for e in duplicate_entries if e["server_count"] == 1]

    if duplicate_entries:
        avg_span = float(sum(e["age_span_seconds"] for e in duplicate_entries) / len(duplicate_entries))
    else:
        avg_span = 0.0

    top = sorted(
        duplicate_entries,
        key=lambda e: (-e["row_count"], -e["server_count"], e["content_hash"]),
    )[:top_n]

    return {
        "total_rows": len(rows),
        "distinct_hashes": len(entries),
        "duplicate_hashes": len(duplicate_entries),
        "cross_server_hashes": len(cross_server),
        "same_server_duplicate_hashes": len(same_server),
        "avg_duplicate_age_seconds": avg_span,
        "top": top,
    }


class DuplicateHashEntry(BaseModel):
    content_hash: str
    row_count: int
    server_count: int
    server_ids: list[str]
    age_span_seconds: int


class HashDuplicateResponse(BaseModel):
    total_rows: int
    distinct_hashes: int
    duplicate_hashes: int
    cross_server_hashes: int
    same_server_duplicate_hashes: int
    avg_duplicate_age_seconds: float
    top: list[DuplicateHashEntry]


@router.get("/ask-corpus/hash-duplicates", response_model=HashDuplicateResponse)
def get_hash_duplicates(db: Session = Depends(get_session)) -> HashDuplicateResponse:
    stats = _logic_stats(db) if _logic_stats is not None else _hash_duplicate_stats(db)
    return HashDuplicateResponse(**stats)


def _seed_rows(session, table) -> None:
    """Seed the contract fixture (5 rows, 3 hashes)."""
    from datetime import datetime as _dt

    rows = [
        ("srv-a", "hash-cross", _dt(2024, 1, 1, 0, 0, 0), "snippet a"),
        ("srv-b", "hash-cross", _dt(2024, 1, 1, 1, 0, 0), "snippet b"),
        ("srv-c", "hash-same", _dt(2024, 1, 2, 0, 0, 0), "snippet c1"),
        ("srv-c", "hash-same", _dt(2024, 1, 2, 0, 10, 0), "snippet c2"),
        ("srv-d", "hash-solo", _dt(2024, 1, 3, 0, 0, 0), "snippet d"),
    ]
    for server_id, content_hash, indexed_at, snippet in rows:
        session.execute(
            table.insert().values(
                server_id=server_id,
                snippet=snippet,
                terms="alpha beta",
                content_hash=content_hash,
                indexed_at=indexed_at,
            )
        )


def _self_test() -> None:
    from fastapi import FastAPI
    from sqlalchemy import Column, Integer, MetaData, Table, create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    orm_table = AskCorpusDoc.__table__
    pk_columns = [c.name for c in orm_table.primary_key.columns]

    md = MetaData()
    mirror_cols = [Column(c.name, c.type, nullable=True) for c in orm_table.columns]
    shadow = Table(
        orm_table.name,
        md,
        Column("_stp_pk", Integer, primary_key=True, autoincrement=True),
        *mirror_cols,
    )
    md.create_all(engine)

    session = sessionmaker(bind=engine, autocommit=False, autoflush=False)()
    _seed_rows(session, shadow)
    session.commit()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = lambda: session

    try:
        from fastapi.testclient import TestClient
    except Exception:  # pragma: no cover - httpx unavailable
        TestClient = None

    if TestClient is not None:
        client = TestClient(that_app)
        resp = client.get("/api/ask-corpus/hash-duplicates")
        status = resp.status_code
        payload = resp.json()
    else:  # pragma: no cover - direct handler invocation fallback
        payload = get_hash_duplicates(session).model_dump()
        status = 200

    assert status == 200, status
    assert payload["total_rows"] == 5, payload
    assert payload["distinct_hashes"] == 3, payload
    assert payload["duplicate_hashes"] == 2, payload
    assert payload["cross_server_hashes"] == 1, payload
    assert payload["same_server_duplicate_hashes"] == 1, payload
    assert payload["top"][0]["server_count"] == 2, payload
    assert payload["top"][0]["content_hash"] == "hash-cross", payload
    assert "snippet" not in payload["top"][0], payload

    session.close()
    print("PASS")


if __name__ == "__main__":
    _self_test()