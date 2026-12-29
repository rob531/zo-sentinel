"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, Text, create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import VulnAdvisory

try:  # optional intra-service collaborator (relative import, promotion-safe)
    from .logic import alias_count_band_report as _logic_report
except Exception:  # pragma: no cover - logic.py may not be present yet
    _logic_report = None

router = APIRouter(prefix="/api/vuln/advisories", tags=["vuln"])

BANDS = ("0", "1", "2-4", "5+")
TOP_SHARED_LIMIT = 10


class BandCount(BaseModel):
    band: str
    count: int


class SharedAlias(BaseModel):
    alias: str
    count: int


class AliasCountBandResponse(BaseModel):
    bands: list[BandCount]
    advisories_with_aliases: int
    advisories_without_aliases: int
    top_shared_aliases: list[SharedAlias]
    total: int


def _alias_list(raw) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", "replace")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            return [raw]
    if isinstance(raw, dict):
        raw = list(raw.values())
    if isinstance(raw, (list, tuple, set)):
        return [str(item) for item in raw if item is not None]
    return [str(raw)]


def _band_for(count: int) -> str:
    if count <= 0:
        return "0"
    if count == 1:
        return "1"
    if count <= 4:
        return "2-4"
    return "5+"


def _build_report(db: Session) -> dict:
    rows = db.execute(select(VulnAdvisory.id, VulnAdvisory.aliases)).all()
    band_counts: Counter[str] = Counter()
    first_alias_counts: Counter[str] = Counter()
    with_aliases = 0
    without_aliases = 0
    for _row_id, raw_aliases in rows:
        aliases = _alias_list(raw_aliases)
        band_counts[_band_for(len(aliases))] += 1
        if aliases:
            with_aliases += 1
            first_alias_counts[aliases[0]] += 1
        else:
            without_aliases += 1
    total = with_aliases + without_aliases
    shared = [
        {"alias": alias, "count": count}
        for alias, count in sorted(first_alias_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        if count > 1
    ][:TOP_SHARED_LIMIT]
    return {
        "bands": [{"band": band, "count": band_counts.get(band, 0)} for band in BANDS],
        "advisories_with_aliases": with_aliases,
        "advisories_without_aliases": without_aliases,
        "top_shared_aliases": shared,
        "total": total,
    }


def _report(db: Session) -> dict:
    if _logic_report is not None:
        try:
            data = _logic_report(db)
            if isinstance(data, dict) and "bands" in data and "total" in data:
                return data
        except Exception:
            pass
    return _build_report(db)


@router.get("/alias-count-band", response_model=AliasCountBandResponse)
def get_alias_count_band(db: Session = Depends(get_session)) -> AliasCountBandResponse:
    return AliasCountBandResponse(**_report(db))


def _fixture_table() -> Table:
    md = MetaData()
    return Table(
        "vuln_advisories",
        md,
        Column("id", Integer, primary_key=True, autoincrement=True),
        Column("feed", String, nullable=False),
        Column("summary", String),
        Column("severity", String),
        Column("ecosystem", String),
        Column("package", String),
        Column("affected_ranges", Text),
        Column("aliases", Text),
        Column("source_url", String, nullable=False),
        Column("published_at", DateTime),
        Column("fetched_at", DateTime),
        Column("identities", Text),
        Column("content_hash", String),
    )


def _fixture_rows() -> list[dict]:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return [
        {
            "id": 1,
            "feed": "osv",
            "summary": "no aliases",
            "severity": "HIGH",
            "ecosystem": "PyPI",
            "package": "pkg-a",
            "source_url": "https://example.test/advisory/1",
            "aliases": [],
        },
        {
            "id": 2,
            "feed": "ghsa",
            "summary": "single alias",
            "severity": "MEDIUM",
            "ecosystem": "npm",
            "package": "pkg-b",
            "source_url": "https://example.test/advisory/2",
            "aliases": ["CVE-2024-0001"],
        },
        {
            "id": 3,
            "feed": "osv",
            "summary": "two aliases",
            "severity": "LOW",
            "ecosystem": "npm",
            "package": "pkg-c",
            "source_url": "https://example.test/advisory/3",
            "aliases": ["CVE-2024-0002", "GHSA-aaaa-bbbb-cccc"],
        },
        {
            "id": 4,
            "feed": "nvd",
            "summary": "five aliases",
            "severity": "CRITICAL",
            "ecosystem": "PyPI",
            "package": "pkg-d",
            "source_url": "https://example.test/advisory/4",
            "aliases": [
                "CVE-2024-0001",
                "CVE-2024-0003",
                "CVE-2024-0004",
                "CVE-2024-0005",
                "CVE-2024-0006",
            ],
        },
    ]


def _seed(db: Session, table: Table, rows: list[dict]) -> None:
    try:
        for row in rows:
            db.add(
                VulnAdvisory(
                    id=row["id"],
                    feed=row["feed"],
                    summary=row["summary"],
                    severity=row["severity"],
                    ecosystem=row["ecosystem"],
                    package=row["package"],
                    source_url=row["source_url"],
                    published_at=datetime.now(timezone.utc).replace(tzinfo=None),
                    fetched_at=datetime.now(timezone.utc).replace(tzinfo=None),
                    aliases=row["aliases"],
                    affected_ranges=[],
                    identities=[],
                    content_hash=f"hash-{row['id']}",
                )
            )
        db.commit()
        return
    except Exception:
        db.rollback()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for row in rows:
        db.execute(
            table.insert().values(
                id=row["id"],
                feed=row["feed"],
                summary=row["summary"],
                severity=row["severity"],
                ecosystem=row["ecosystem"],
                package=row["package"],
                source_url=row["source_url"],
                published_at=now,
                fetched_at=now,
                aliases=json.dumps(row["aliases"]),
                affected_ranges=json.dumps([]),
                identities=json.dumps([]),
                content_hash=f"hash-{row['id']}",
            )
        )
    db.commit()


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    table = _fixture_table()
    table.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    db = SessionLocal()
    _seed(db, table, _fixture_rows())

    test_app = FastAPI()
    test_app.include_router(router)

    def _override_get_session():
        yield db

    test_app.dependency_overrides[get_session] = _override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/vuln/advisories/alias-count-band")
        assert response.status_code == 200, response.text
        body = response.json()
        assert sum(int(band["count"]) for band in body["bands"]) == 4, body
        assert body["total"] == 4, body
        assert body["advisories_with_aliases"] == 3, body
        assert body["advisories_without_aliases"] == 1, body
        shared = [entry for entry in body["top_shared_aliases"] if entry["alias"] == "CVE-2024-0001"]
        assert len(shared) == 1 and int(shared[0]["count"]) == 2, body

    db.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()