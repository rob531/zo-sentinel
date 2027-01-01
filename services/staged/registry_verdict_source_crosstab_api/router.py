"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

try:  # pragma: no cover - relative import works when mounted as a package
    from .logic import verdict_source_crosstab
except ImportError:  # pragma: no cover - standalone execution fallback
    verdict_source_crosstab = None  # type: ignore[assignment]

router = APIRouter(prefix="/api/registry", tags=["registry"])


class VerdictCount(BaseModel):
    verdict: str
    count: int


class TierCount(BaseModel):
    risk_tier: str
    count: int


class SourceCrosstab(BaseModel):
    registry_source: str
    servers: int
    verdicts: list[VerdictCount]
    tiers: list[TierCount]
    avg_trust_score: float | None = None
    avg_confidence: float | None = None
    last_assessed_max: datetime | None = None


class CrosstabResponse(BaseModel):
    total_servers: int
    by_source: list[SourceCrosstab]


def _label(value: Any) -> str:
    if value is None:
        return "UNKNOWN"
    text = str(value).strip()
    return text if text else "UNKNOWN"


def _crosstab(db: Session) -> dict[str, Any]:
    source_rows = db.execute(
        select(
            McpServerRegistry.registry_source,
            func.count(McpServerRegistry.server_id),
            func.avg(McpServerRegistry.trust_score),
            func.avg(McpServerRegistry.confidence),
            func.max(McpServerRegistry.last_assessed),
        ).group_by(McpServerRegistry.registry_source)
    ).all()

    verdict_rows = db.execute(
        select(
            McpServerRegistry.registry_source,
            McpServerRegistry.verdict,
            func.count(McpServerRegistry.server_id),
        ).group_by(
            McpServerRegistry.registry_source,
            McpServerRegistry.verdict,
        )
    ).all()

    tier_rows = db.execute(
        select(
            McpServerRegistry.registry_source,
            McpServerRegistry.risk_tier,
            func.count(McpServerRegistry.server_id),
        ).group_by(
            McpServerRegistry.registry_source,
            McpServerRegistry.risk_tier,
        )
    ).all()

    sources: dict[str, dict[str, Any]] = {}
    for raw_source, servers, avg_trust, avg_conf, last_assessed in source_rows:
        key = _label(raw_source)
        sources[key] = {
            "registry_source": key,
            "servers": int(servers or 0),
            "avg_trust_score": float(avg_trust) if avg_trust is not None else None,
            "avg_confidence": float(avg_conf) if avg_conf is not None else None,
            "last_assessed_max": last_assessed,
            "_verdicts": {},
            "_tiers": {},
        }

    for raw_source, raw_verdict, count in verdict_rows:
        key = _label(raw_source)
        if key not in sources:
            sources[key] = {
                "registry_source": key,
                "servers": 0,
                "avg_trust_score": None,
                "avg_confidence": None,
                "last_assessed_max": None,
                "_verdicts": {},
                "_tiers": {},
            }
        sources[key]["_verdicts"][_label(raw_verdict)] = (
            sources[key]["_verdicts"].get(_label(raw_verdict), 0) + int(count or 0)
        )

    for raw_source, raw_tier, count in tier_rows:
        key = _label(raw_source)
        if key not in sources:
            sources[key] = {
                "registry_source": key,
                "servers": 0,
                "avg_trust_score": None,
                "avg_confidence": None,
                "last_assessed_max": None,
                "_verdicts": {},
                "_tiers": {},
            }
        tier_label = str(raw_tier).strip() if raw_tier is not None else "UNKNOWN"
        sources[key]["_tiers"][tier_label] = (
            sources[key]["_tiers"].get(tier_label, 0) + int(count or 0)
        )

    by_source: list[dict[str, Any]] = []
    total = 0
    for key in sorted(sources):
        entry = sources[key]
        total += entry["servers"]
        by_source.append(
            {
                "registry_source": entry["registry_source"],
                "servers": entry["servers"],
                "verdicts": [
                    {"verdict": name, "count": count}
                    for name, count in sorted(entry["_verdicts"].items())
                ],
                "tiers": [
                    {"risk_tier": name, "count": count}
                    for name, count in sorted(entry["_tiers"].items())
                ],
                "avg_trust_score": entry["avg_trust_score"],
                "avg_confidence": entry["avg_confidence"],
                "last_assessed_max": entry["last_assessed_max"],
            }
        )

    return {"total_servers": total, "by_source": by_source}


def _normalize(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        if hasattr(payload, "model_dump"):
            payload = payload.model_dump()
        else:
            payload = dict(getattr(payload, "__dict__", {}) or {})
    by_source = []
    for source in payload.get("by_source") or []:
        if not isinstance(source, dict):
            source = dict(getattr(source, "__dict__", {}) or {})
        by_source.append(
            {
                "registry_source": source.get("registry_source"),
                "servers": source.get("servers", 0),
                "verdicts": [
                    {"verdict": v.get("verdict"), "count": v.get("count", 0)}
                    for v in (source.get("verdicts") or [])
                ],
                "tiers": [
                    {"risk_tier": t.get("risk_tier"), "count": t.get("count", 0)}
                    for t in (source.get("tiers") or [])
                ],
                "avg_trust_score": source.get("avg_trust_score"),
                "avg_confidence": source.get("avg_confidence"),
                "last_assessed_max": source.get("last_assessed_max"),
            }
        )
    return {
        "total_servers": payload.get("total_servers", payload.get("total", 0)),
        "by_source": by_source,
    }


@router.get("/verdict-source-crosstab", response_model=CrosstabResponse)
def get_verdict_source_crosstab(
    db: Session = Depends(get_session),
) -> CrosstabResponse:
    payload = verdict_source_crosstab(db) if verdict_source_crosstab else _crosstab(db)
    return CrosstabResponse(**_normalize(payload))


if __name__ == "__main__":  # pragma: no cover - local self-test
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
    McpServerRegistry.__table__.create(bind=engine, checkfirst=True)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    db = session_factory()

    db.add_all(
        [
            McpServerRegistry(
                server_id="selftest-1",
                name="selftest-one",
                registry_source="github",
                verdict="safe",
                risk_tier="low",
                trust_score=0.91,
                confidence=0.88,
                last_assessed=datetime(2026, 1, 5, 12, 0, 0),
            ),
            McpServerRegistry(
                server_id="selftest-2",
                name="selftest-two",
                registry_source="github",
                verdict="safe",
                risk_tier="medium",
                trust_score=0.72,
                confidence=0.65,
                last_assessed=datetime(2026, 1, 6, 12, 0, 0),
            ),
            McpServerRegistry(
                server_id="selftest-3",
                name="selftest-three",
                registry_source="npm",
                verdict="unsafe",
                risk_tier="high",
                trust_score=0.22,
                confidence=0.41,
                last_assessed=datetime(2026, 1, 7, 12, 0, 0),
            ),
        ]
    )
    db.commit()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = lambda: db

    client = TestClient(that_app)
    response = client.get("/api/registry/verdict-source-crosstab")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_servers"] == 3, body
    assert len(body["by_source"]) == 2, body
    by_source = {entry["registry_source"]: entry for entry in body["by_source"]}
    assert "github" in by_source, body
    verdicts = {entry["verdict"] for entry in by_source["github"]["verdicts"]}
    assert "safe" in verdicts, body
    print("PASS")