"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry

MODEL_BANDS = ("HIGH", "MEDIUM", "LOW")
LEGACY_BANDS = ("HIGH", "MEDIUM", "LOW")
AXIS_NAME = "overall_risk"


class TopDivergentServer(BaseModel):
    server_id: str
    name: str | None = None
    trust_score: float
    p_top: float
    gap: float
    risk_tier: str | None = None


class BandPair(BaseModel):
    model_band: str
    legacy_band: str
    count: int


class DivergenceResponse(BaseModel):
    band_matrix: list[BandPair]
    assessed_servers: int
    divergent_servers: int
    divergent_ratio: float
    top_divergent: list[TopDivergentServer]
    generated_at: str


def _model_band(p_top: float) -> str:
    if p_top >= 0.75:
        return "HIGH"
    if p_top >= 0.45:
        return "MEDIUM"
    return "LOW"


def _legacy_band(trust_score: float) -> str:
    if trust_score >= 70:
        return "HIGH"
    if trust_score >= 40:
        return "MEDIUM"
    return "LOW"


def _ts_key(row: Any) -> tuple[bool, datetime, int]:
    ts = row.scored_at
    if ts is None:
        return (False, datetime.min, int(row.id or 0))
    if ts.tzinfo is not None:
        ts = ts.astimezone(timezone.utc).replace(tzinfo=None)
    return (True, ts, int(row.id or 0))


def _compute_divergence(db: Session) -> dict[str, Any]:
    registry_rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.registry_source,
            McpServerRegistry.trust_score,
            McpServerRegistry.risk_tier,
            McpServerRegistry.verdict,
        )
    ).all()

    score_rows = db.execute(
        select(
            McpLlmAxisScore.server_id,
            McpLlmAxisScore.p_top,
            McpLlmAxisScore.p_critical,
            McpLlmAxisScore.p_danger,
            McpLlmAxisScore.scored_at,
            McpLlmAxisScore.id,
        ).where(McpLlmAxisScore.axis_name == AXIS_NAME)
    ).all()

    latest: dict[str, Any] = {}
    for row in score_rows:
        if row.server_id is None:
            continue
        current = latest.get(row.server_id)
        if current is None or _ts_key(row) > _ts_key(current):
            latest[row.server_id] = row

    counts: dict[tuple[str, str], int] = {
        (m, l): 0 for m in MODEL_BANDS for l in LEGACY_BANDS
    }
    divergent: list[dict[str, Any]] = []
    assessed = 0

    for row in registry_rows:
        if row.server_id is None or row.trust_score is None:
            continue
        score = latest.get(row.server_id)
        if score is None or score.p_top is None:
            continue

        trust_score = float(row.trust_score)
        p_top = float(score.p_top)
        model_band = _model_band(p_top)
        legacy_band = _legacy_band(trust_score)
        assessed += 1
        counts[(model_band, legacy_band)] += 1

        if model_band != legacy_band:
            gap = abs(trust_score / 100.0 - p_top)
            divergent.append(
                {
                    "server_id": str(row.server_id),
                    "name": row.name,
                    "trust_score": trust_score,
                    "p_top": p_top,
                    "gap": float(gap),
                    "risk_tier": row.risk_tier,
                }
            )

    divergent.sort(key=lambda d: (-d["gap"], d["server_id"]))
    top_divergent = divergent[:20]

    return {
        "band_matrix": [
            {"model_band": m, "legacy_band": l, "count": counts[(m, l)]}
            for m in MODEL_BANDS
            for l in LEGACY_BANDS
        ],
        "assessed_servers": assessed,
        "divergent_servers": len(divergent),
        "divergent_ratio": round(len(divergent) / assessed, 6) if assessed else 0.0,
        "top_divergent": top_divergent,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


try:  # pragma: no cover - relative intra-service import (preferred)
    from .logic import compute_divergence  # type: ignore[attr-defined]
except ImportError:  # pragma: no cover - standalone single-file fallback
    compute_divergence = _compute_divergence  # type: ignore[assignment]


router = APIRouter(prefix="/api", tags=["model_p_top_tier_divergence"])


@router.get("/axis/trust-vs-model-divergence", response_model=DivergenceResponse)
def get_trust_vs_model_divergence(
    db: Session = Depends(get_session),
) -> DivergenceResponse:
    return DivergenceResponse(**compute_divergence(db))


def _self_test() -> None:
    from fastapi import FastAPI

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(bind=engine)
    McpLlmAxisScore.__table__.create(bind=engine)

    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = SessionLocal()

    db.add(
        McpServerRegistry(
            server_id="srv-aligned",
            name="aligned-server",
            registry_source="manual",
            trust_score=80.0,
            risk_tier="high",
            verdict="ok",
        )
    )
    db.add(
        McpServerRegistry(
            server_id="srv-divergent",
            name="divergent-server",
            registry_source="manual",
            trust_score=30.0,
            risk_tier="low",
            verdict="ok",
        )
    )
    db.add(
        McpServerRegistry(
            server_id="srv-no-axis",
            name="no-axis-server",
            registry_source="manual",
            trust_score=60.0,
            risk_tier="medium",
            verdict="ok",
        )
    )
    db.add(
        McpLlmAxisScore(
            id=1,
            server_id="srv-aligned",
            axis_name="overall_risk",
            model_version="sft-v1",
            p_top=0.90,
            p_critical=0.05,
            p_danger=0.05,
            scored_at=datetime(2024, 1, 1, 12, 0, 0),
        )
    )
    db.add(
        McpLlmAxisScore(
            id=2,
            server_id="srv-divergent",
            axis_name="overall_risk",
            model_version="sft-v1",
            p_top=0.80,
            p_critical=0.10,
            p_danger=0.10,
            scored_at=datetime(2024, 1, 1, 12, 0, 0),
        )
    )
    db.commit()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = lambda: db

    path = "/api/axis/trust-vs-model-divergence"
    try:
        from fastapi.testclient import TestClient

        with TestClient(that_app) as client:
            resp = client.get(path)
        status = resp.status_code
        payload = resp.json()
    except ImportError:  # pragma: no cover - httpx fallback
        import asyncio

        import httpx

        async def _run() -> httpx.Response:
            transport = httpx.ASGITransport(app=that_app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as ac:
                return await ac.get(path)

        resp = asyncio.run(_run())
        status = resp.status_code
        payload = resp.json()

    assert status == 200, f"expected 200, got {status}: {payload}"
    assert payload["assessed_servers"] == 2, payload
    assert payload["divergent_servers"] == 1, payload
    assert payload["top_divergent"][0]["server_id"] == "srv-divergent", payload
    gap = payload["top_divergent"][0]["gap"]
    assert isinstance(gap, float) and gap > 0, payload
    db.close()
    print("PASS")


if __name__ == "__main__":
    _self_test()