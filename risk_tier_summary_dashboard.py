"""FastAPI router exposing GET /risk_tier_summary -- risk tier distribution across the
scored registry. Reads from mcp_llm_axis_scores (axis_name='overall_risk') via the
app DB session. Mirrors verdict_breakdown_api.py patterns exactly.

r11-178: the tier list was a seven-label trust vocabulary (TRUSTED_GENERAL ..
INSUFFICIENT) that no overall_risk row carries, so on prod (2026-12-25) every tier read
0 and total 0 over 1,205,785 rows / 463,320 servers. It also counted every history
row, not servers. Now: one count per server on its NEWEST overall_risk row (latest
scored_at, id tie-break -- the serving read's rule), in the stored vocabulary
LOW/MEDIUM/HIGH/CRITICAL. A label outside it is counted in unrecognised_label_servers,
never silently dropped, so a vocabulary drift cannot read as an empty registry again.
The newest-per-server pass costs ~8-11s on prod PG, so it runs off the request path in
a SharedSnapshot (one elected worker, FU-667); the route reads one row and 503s while
the first compute is warming (an unknown is not a fabricated zero)."""
from __future__ import annotations

import base64
import json
import os
import time
import urllib.request
from typing import Dict, Optional

import jwt
from jwt import PyJWKClient
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.db import SessionLocal, get_session
from app.models import McpLlmAxisScore
from app.read_surface_guard import (SNAPSHOT_REFRESH_SECONDS, SNAPSHOT_TTL_SECONDS,
                                     SharedSnapshot)

router = APIRouter(prefix="/api", tags=["risk_tier_summary"])

# The overall_risk label vocabulary as stored (and as every public tier route serves it).
ALL_TIERS = ("LOW", "MEDIUM", "HIGH", "CRITICAL")

# ===================== Clerk auth =====================
LOOKUP_CAP = int(os.getenv("PUBLIC_LOOKUP_CAP", "20"))
_CLERK_PK = os.getenv("CLERK_PUBLISHABLE_KEY", "")
_CLERK_SK = os.getenv("CLERK_SECRET_KEY", "")


def _clerk_host() -> str:
    try:
        return base64.b64decode(_CLERK_PK.split("_")[2] + "===").decode().rstrip("$")
    except Exception:
        return ""


_CLERK_ISS = f"https://{_clerk_host()}" if _clerk_host() else ""
_jwks: Optional[PyJWKClient] = None


def _jwks_client() -> Optional[PyJWKClient]:
    global _jwks
    if _jwks is None and _CLERK_ISS:
        _jwks = PyJWKClient(_CLERK_ISS + "/.well-known/jwks.json", timeout=8, lifespan=3600)
    return _jwks


try:
    if _CLERK_ISS:
        _jwks_client().get_signing_keys()
except Exception:
    pass


_role_cache: Dict[str, tuple] = {}


def _resolve_role(sub: str) -> str:
    now = time.time()
    hit = _role_cache.get(sub)
    if hit and hit[1] > now:
        return hit[0]
    role = "public"
    try:
        req = urllib.request.Request(
            f"https://api.clerk.com/v1/users/{sub}",
            headers={"Authorization": f"Bearer {_CLERK_SK}",
                     "User-Agent": "mcplookup/1.0"})
        with urllib.request.urlopen(req, timeout=3) as r:
            data = json.loads(r.read().decode())
        cand = ((data.get("public_metadata") or {}).get("role") or "").strip().lower()
        if cand in ("admin", "insider", "public"):
            role = cand
    except Exception as exc:
        import sys
        print(f"[role-resolve] Clerk API lookup failed for {sub}: {exc}", file=sys.stderr)
    _role_cache[sub] = (role, now + 300)
    return role


class Principal(BaseModel):
    user_id: str
    role: str = "public"


_bearer = HTTPBearer(auto_error=False)


def get_principal(creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer)) -> Principal:
    if creds is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    if not _CLERK_ISS:
        raise HTTPException(status_code=503, detail="Auth not configured")
    try:
        signing = _jwks_client().get_signing_key_from_jwt(creds.credentials)
        claims = jwt.decode(creds.credentials, signing.key, algorithms=["RS256"],
                            issuer=_CLERK_ISS, leeway=10, options={"verify_aud": False})
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired session token")
    sub = claims.get("sub")
    if not sub:
        raise HTTPException(status_code=401, detail="Invalid token")
    rc = claims.get("role")
    if not rc and isinstance(claims.get("public_metadata"), dict):
        rc = claims["public_metadata"].get("role")
    rc = (rc or "").strip().lower()
    role = rc if rc in ("admin", "insider", "public") else _resolve_role(sub)
    return Principal(user_id=sub, role=role)


# ===================== Pydantic response models =====================
class TierCount(BaseModel):
    tier: str
    count: int


class RiskTierSummary(BaseModel):
    tiers: Dict[str, int]
    total: int
    # Servers whose newest overall_risk label is outside ALL_TIERS (NULL included).
    unrecognised_label_servers: int = 0
    computed_at: Optional[str] = None
    # True once the snapshot is older than its TTL (its refresher has stopped).
    stale: Optional[bool] = None


def _compute(db: Session) -> dict:
    """One count per server: its newest overall_risk row (scored_at DESC NULLS LAST, id DESC)."""
    rn = func.row_number().over(
        partition_by=McpLlmAxisScore.server_id,
        order_by=(McpLlmAxisScore.scored_at.desc().nullslast(), McpLlmAxisScore.id.desc()),
    ).label("rn")
    newest = (select(McpLlmAxisScore.label.label("label"), rn)
              .where(McpLlmAxisScore.axis_name == "overall_risk").subquery())
    rows = db.execute(
        select(newest.c.label, func.count()).where(newest.c.rn == 1).group_by(newest.c.label)
    ).all()
    counts: Dict[str, int] = {tier: 0 for tier in ALL_TIERS}
    unrecognised = 0
    for label, cnt in rows:
        key = (label or "").strip().upper()
        if key in counts:
            counts[key] += int(cnt)
        else:
            unrecognised += int(cnt)
    return {"tiers": counts, "total": sum(counts.values()),
            "unrecognised_label_servers": unrecognised}


# advisory_lock_key in the FU-667 667_0xx band (667001-667005 taken).
_snapshot = SharedSnapshot(
    "risk_tier_summary_dashboard", _compute, SessionLocal, advisory_lock_key=667006,
    ttl_seconds=SNAPSHOT_TTL_SECONDS, refresh_interval_seconds=SNAPSHOT_REFRESH_SECONDS)


# ===================== Endpoint =====================
@router.get("/risk_tier_summary", response_model=RiskTierSummary)
def get_risk_tier_summary(
        db: Session = Depends(get_session),
        principal: Principal = Depends(get_principal)) -> RiskTierSummary:
    """Count of servers per risk tier: each server's newest overall_risk label."""
    snap = _snapshot.get(db)
    return RiskTierSummary(tiers=snap["tiers"], total=snap["total"],
                           unrecognised_label_servers=snap.get("unrecognised_label_servers", 0),
                           computed_at=snap.get("computed_at"), stale=snap.get("stale"))


if __name__ == "__main__":
    from datetime import datetime, timedelta
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    t0 = datetime(2026, 12, 1)
    s = TS()
    # srv1: history HIGH (old model) -> newest LOW; srv2 CRITICAL; srv3 unrecognised label.
    s.add(McpLlmAxisScore(id=1, server_id="srv1", axis_name="overall_risk", label="HIGH",
                          model_version="v3.0_40974559", scored_at=t0))
    s.add(McpLlmAxisScore(id=2, server_id="srv1", axis_name="overall_risk", label="LOW",
                          model_version="v3.4_4971edc314ed", scored_at=t0 + timedelta(days=1)))
    s.add(McpLlmAxisScore(id=3, server_id="srv2", axis_name="overall_risk", label="CRITICAL",
                          model_version="v3.4_4971edc314ed", scored_at=t0))
    s.add(McpLlmAxisScore(id=4, server_id="srv3", axis_name="overall_risk", label="KNOWN_THREAT",
                          model_version="v3.0_40974559", scored_at=t0))
    # Non-overall_risk rows should be ignored
    s.add(McpLlmAxisScore(id=5, server_id="srv1", axis_name="auth_strength",
                          label="STRONG", model_version="v3.0_40974559", scored_at=t0))
    s.commit(); s.close()

    app = FastAPI(); app.include_router(router)

    def _override_session():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_principal] = lambda: Principal(user_id="t", role="admin")
    _snapshot._session_factory = TS
    _snapshot.start = lambda: None  # no daemon in the self-test
    _snapshot._thread = None

    c = TestClient(app)
    r = c.get("/api/risk_tier_summary")
    assert r.status_code == 503, r.text  # warming: unknown, not zero
    assert _snapshot.refresh_if_stale(force=True), _snapshot._last_error
    r = c.get("/api/risk_tier_summary")
    assert r.status_code == 200, r.text
    j = r.json()
    assert set(j["tiers"]) == set(ALL_TIERS), j
    assert j["tiers"] == {"LOW": 1, "MEDIUM": 0, "HIGH": 0, "CRITICAL": 1}, j
    assert j["total"] == 2 and j["unrecognised_label_servers"] == 1, j
    print("risk_tier_summary_dashboard self-test OK")
