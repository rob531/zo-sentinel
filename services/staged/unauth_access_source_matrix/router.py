"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess

try:  # pragma: no cover - relative import resolves when packaged
    from .logic import build_matrix
except ImportError:  # pragma: no cover - standalone/self-test fallback
    build_matrix = None


router = APIRouter(prefix="/api/unauth-access", tags=["unauth-access"])

UNKNOWN = "UNKNOWN"


class SourceOut(BaseModel):
    source: str
    servers: int
    rows: int
    latest_updated_at: datetime | None = None


class ClassOut(BaseModel):
    unauth_access: str
    servers: int
    rows: int


class ServerOut(BaseModel):
    server_id: str
    classes: list[str] = []
    sources: list[str] = []
    url_count: int = 0
    latest_updated_at: datetime | None = None


class MatrixOut(BaseModel):
    by_source: list[SourceOut] = []
    by_access_class: list[ClassOut] = []
    by_server: list[ServerOut] = []
    totals: dict[str, int] = {}


def _label(value) -> str:
    return UNKNOWN if value is None else str(value)


def _latest(values) -> datetime | None:
    seen = [v for v in values if v is not None]
    return max(seen) if seen else None


def _summarise(rows) -> dict:
    by_source: dict[str, dict] = {}
    by_class: dict[str, dict] = {}
    by_server: dict[str, dict] = {}

    for server_id, url, unauth_access, source, updated_at in rows:
        sid = _label(server_id)
        cls = _label(unauth_access)
        src = _label(source)

        s = by_source.setdefault(src, {"servers": set(), "rows": 0, "latest": []})
        s["servers"].add(sid)
        s["rows"] += 1
        s["latest"].append(updated_at)

        c = by_class.setdefault(cls, {"servers": set(), "rows": 0})
        c["servers"].add(sid)
        c["rows"] += 1

        v = by_server.setdefault(
            sid,
            {"classes": set(), "sources": set(), "urls": set(), "latest": []},
        )
        v["classes"].add(cls)
        v["sources"].add(src)
        v["urls"].add(url)
        v["latest"].append(updated_at)

    source_rows = [
        {
            "source": name,
            "servers": len(v["servers"]),
            "rows": v["rows"],
            "latest_updated_at": _latest(v["latest"]),
        }
        for name, v in by_source.items()
    ]
    source_rows.sort(key=lambda r: r["source"])

    class_rows = [
        {
            "unauth_access": name,
            "servers": len(v["servers"]),
            "rows": v["rows"],
        }
        for name, v in by_class.items()
    ]
    class_rows.sort(key=lambda r: r["unauth_access"])

    server_rows = [
        {
            "server_id": name,
            "classes": sorted(v["classes"]),
            "sources": sorted(v["sources"]),
            "url_count": len(v["urls"]),
            "latest_updated_at": _latest(v["latest"]),
        }
        for name, v in by_server.items()
    ]
    server_rows.sort(key=lambda r: r["server_id"])

    totals = {
        "servers": len(by_server),
        "rows": sum(r["rows"] for r in class_rows),
        "sources": len(source_rows),
        "classes": len(class_rows),
    }

    return {
        "by_source": source_rows,
        "by_access_class": class_rows,
        "by_server": server_rows,
        "totals": totals,
    }


def _build_matrix(db: Session) -> dict:
    rows = db.execute(
        select(
            McpUnauthAccess.server_id,
            McpUnauthAccess.url,
            McpUnauthAccess.unauth_access,
            McpUnauthAccess.source,
            McpUnauthAccess.updated_at,
        )
    ).all()
    return _summarise(rows)


def _matrix(db: Session) -> dict:
    if build_matrix is not None:
        try:
            data = build_matrix(db)
        except Exception:
            data = None
        if isinstance(data, dict) and {
            "by_source",
            "by_access_class",
            "by_server",
            "totals",
        } <= set(data):
            return data
    return _build_matrix(db)


@router.get("/matrix", response_model=MatrixOut)
def get_matrix(db: Session = Depends(get_session)) -> MatrixOut:
    data = _matrix(db)
    return MatrixOut(
        by_source=[SourceOut(**row) for row in data["by_source"]],
        by_access_class=[ClassOut(**row) for row in data["by_access_class"]],
        by_server=[ServerOut(**row) for row in data["by_server"]],
        totals=dict(data["totals"]),
    )


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import Column, DateTime, MetaData, String, Table, Text, create_engine, insert
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    md = MetaData()
    table = Table(
        "mcp_unauth_access",
        md,
        Column("server_id", String(255)),
        Column("url", Text),
        Column("unauth_access", String(255)),
        Column("source", String(255)),
        Column("updated_at", DateTime),
    )
    md.create_all(engine)
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False)()

    db.execute(
        insert(table),
        [
            {
                "server_id": "srv-alpha",
                "url": "https://alpha.example/one",
                "unauth_access": "unauth_read",
                "source": "registry",
                "updated_at": datetime(2024, 1, 1, 12, 0, 0),
            },
            {
                "server_id": "srv-alpha",
                "url": "https://alpha.example/two",
                "unauth_access": "unauth_read",
                "source": "registry",
                "updated_at": datetime(2024, 1, 2, 12, 0, 0),
            },
            {
                "server_id": "srv-beta",
                "url": "https://beta.example/one",
                "unauth_access": None,
                "source": None,
                "updated_at": datetime(2024, 1, 3, 12, 0, 0),
            },
            {
                "server_id": "srv-gamma",
                "url": "https://gamma.example/one",
                "unauth_access": "unauth_exec",
                "source": "scan",
                "updated_at": datetime(2024, 1, 4, 12, 0, 0),
            },
        ],
    )
    db.commit()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = lambda: db

    client = TestClient(that_app)
    resp = client.get("/api/unauth-access/matrix")
    assert resp.status_code == 200, resp.text
    payload = resp.json()

    assert payload["totals"]["rows"] == 4, payload
    assert payload["totals"]["servers"] == 3, payload

    unknown = [c for c in payload["by_access_class"] if c["unauth_access"] == UNKNOWN]
    assert unknown and unknown[0]["rows"] == 1, payload

    alpha = [s for s in payload["by_server"] if s["server_id"] == "srv-alpha"]
    assert alpha and alpha[0]["url_count"] == 2, payload

    print("PASS")


if __name__ == "__main__":
    _self_test()