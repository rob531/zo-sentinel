"""server_compare_api.py -- side-by-side risk comparison of multiple MCP servers.

Mirrors verdict_breakdown_api.py (the exemplar): imports the REAL data layer, applies
the trust-gating override, reuses the Clerk auth + lookup charging, and ships a runnable
__main__ self-test. published_overall_risk + trusted are DERIVED from trust_gate() (they
are NOT stored DB axes). Mounted via app.main _OPTIONAL_ROUTERS.

GET /api/compare?ids=a,b,c  (2-8 ids) -> per-server 7-axis matrix + trust-gated overall.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpLlmAxisScore
from app import rating_view as _rating
from rating_evidence import UNRATED
from trust_gating_override import trust_gate
from verdict_breakdown_api import (
    get_principal, charge_lookup, Principal, _latest_model_version, AXES,
    _answering_id, _withheld_ids,
)

router = APIRouter(prefix="/api", tags=["compare"])


class AxisCell(BaseModel):
    label: Optional[str] = None
    label_index: Optional[int] = None
    p_top: Optional[float] = None


class CompareServer(BaseModel):
    server_id: str
    found: bool = True
    name: Optional[str] = None
    url: Optional[str] = None
    model_version: Optional[str] = None
    model_overall_risk: Optional[str] = None       # raw model overall_risk label
    published_overall_risk: Optional[str] = None    # trust_gate-capped (DERIVED, not stored)
    trusted: bool = False
    axes: Dict[str, AxisCell] = {}
    # Parity with GET /api/verdict/{id} (r11-182): the same trust_gate record, so a side-by-side
    # pick never hides what the single-server page warns about. All additive.
    status: str = "scored"                          # scored | unrated | unassessed | not_found
    scored_at: Optional[str] = None
    trust_basis: Optional[str] = None
    masquerade_flag: bool = False                   # possible brand impersonation
    display_label: Optional[str] = None
    report: Optional[dict] = None                   # the published report that set the tier
    # Additive (r11-302), the /api/verdict/{id} rule (r11-259): an alias listing is answered by
    # its canonical (requested_server_id = the id asked for), and a held-back pool listing whose
    # tier the public page hides serves no labels (status "withheld").
    requested_server_id: Optional[str] = None
    tier_withheld: bool = False


class CompareResponse(BaseModel):
    servers: List[CompareServer]
    axes_order: List[str] = list(AXES)


@router.get("/compare", response_model=CompareResponse)
def compare_servers(ids: str = Query(..., description="comma-separated server_ids (2-8)"),
                    db: Session = Depends(get_session),
                    principal: Principal = Depends(get_principal)) -> CompareResponse:
    """Compare 2-8 servers side by side. Bounded (iterates the ids; no full-table scans)."""
    server_ids = [s.strip() for s in ids.split(",") if s.strip()]
    if not (2 <= len(server_ids) <= 8):
        raise HTTPException(status_code=400, detail="Provide between 2 and 8 server_ids")
    charge_lookup(db, principal)   # a comparison counts as one lookup

    # Each id is answered as GET /api/verdict/{id} answers it (r11-302: on prod 2026-12-27 this
    # route served alias listings their own stale rows and hidden pool listings their tier).
    answering = [(_answering_id(db, s) if db.get(McpServerRegistry, s) is not None else s)
                 for s in server_ids]
    withheld = _withheld_ids(db, sorted(set(answering)))   # failed pool read -> withholds all
    out: List[CompareServer] = []
    for requested, sid in zip(server_ids, answering):
        req_out = requested if requested != sid else None
        mv = _latest_model_version(db, sid)
        reg = db.get(McpServerRegistry, sid)
        # What a public report, version floor or decided rating states is not a model label: it shows for a
        # held-back listing, and a public report shows for one with no score.
        stated = _rating.record_gates(db, [sid]).get(sid) if reg and (mv is None or sid in withheld) else None
        if stated:
            out.append(CompareServer(
                server_id=sid, requested_server_id=req_out, found=True, name=reg.name, url=reg.url,
                status="scored", published_overall_risk=stated["published_overall_risk"],
                display_label=stated["display_label"], report=stated["report"]))
            continue
        if mv is None:
            if reg is None:
                out.append(CompareServer(server_id=sid, requested_server_id=req_out,
                                         found=False, status="not_found"))
            else:   # listed but not scored yet: what /api/verdict calls unassessed, not "not found"
                out.append(CompareServer(
                    server_id=sid, requested_server_id=req_out,
                    found=True, name=reg.name, url=reg.url, status="unassessed",
                    published_overall_risk="UNASSESSED",
                    scored_at=(reg.last_assessed.isoformat() if reg.last_assessed else None),
                    display_label="Queued for automated 7-axis assessment"))
            continue
        if sid in withheld:
            # The pool's registry tier and score rows hold a pre-recalibration verdict on purpose
            # (app.rating_view.tier_hidden): serve the listing, never a label.
            out.append(CompareServer(
                server_id=sid, requested_server_id=req_out, found=True,
                name=reg.name if reg else None, url=reg.url if reg else None,
                status="withheld", tier_withheld=True, display_label="Rating withheld"))
            continue
        rows = db.execute(select(McpLlmAxisScore).where(
            McpLlmAxisScore.server_id == sid,
            McpLlmAxisScore.model_version == mv)).scalars().all()
        url = reg.url if reg else None
        name = reg.name if reg else None
        scored_ts = max((r.scored_at for r in rows if r.scored_at), default=None)
        labels = {r.axis_name: r.label for r in rows if r.label}
        axes = {r.axis_name: AxisCell(label=r.label, label_index=r.label_index, p_top=r.p_top)
                for r in rows}
        gate = _rating.gate_for(db, reg, labels) if reg else trust_gate(url, name, labels, None)
        shown, _ev = _rating.published(db, reg, labels,
                                       gate.get("published_overall_risk") or labels.get("overall_risk"))
        if shown == UNRATED:
            axes.pop("overall_risk", None)
        out.append(CompareServer(
            server_id=sid, requested_server_id=req_out, found=True, name=name, url=url,
            model_version=mv,
            model_overall_risk=(None if shown == UNRATED else
                                gate.get("original_overall_risk") or labels.get("overall_risk")),
            published_overall_risk=shown,
            trusted=bool(gate.get("trusted")),
            axes=axes,
            status=("unrated" if shown == UNRATED else "scored"),
            scored_at=(scored_ts.isoformat() if scored_ts else (
                reg.last_assessed.isoformat() if reg and reg.last_assessed else None)),
            trust_basis=gate.get("trust_basis"),
            masquerade_flag=bool(gate.get("masquerade_flag")),
            display_label=gate.get("display_label"),
            report=gate.get("report")))
    return CompareResponse(servers=out)


if __name__ == "__main__":  # CI-safe self-test: real imports, SQLite via dependency override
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
    s = TS()
    _i = 1
    for _sid, _name in (("s1", "Server One"), ("s2", "Server Two")):
        s.add(McpServerRegistry(server_id=_sid, name=_name,
                                url=f"https://github.com/example/{_sid}"))
        for _ax in AXES:
            s.add(McpLlmAxisScore(id=_i, server_id=_sid, axis_name=_ax,
                                  label=("HIGH" if _ax == "overall_risk" else "MODERATE"),
                                  label_index=1, p_top=0.7, model_version="v3.0_test"))
            _i += 1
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
    c = TestClient(app)
    r = c.get("/api/compare?ids=s1,s2"); assert r.status_code == 200, r.text
    j = r.json()
    assert len(j["servers"]) == 2, j
    for _sv in j["servers"]:
        assert _sv["found"] is True, _sv
        assert len(_sv["axes"]) == 7, _sv
        assert _sv["published_overall_risk"], _sv
    assert len(j["axes_order"]) == 7, j
    assert c.get("/api/compare?ids=s1").status_code == 400      # needs >=2
    assert c.get("/api/compare?ids=a,b,c,d,e,f,g,h,i").status_code == 400  # >8
    print("PASS")
