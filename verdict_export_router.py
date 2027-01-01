"""verdict_export_router.py -- CSV audit export endpoints for servers and filtered portfolios."""
from __future__ import annotations

import csv
from datetime import datetime
from io import StringIO
from typing import List
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.rating_view import pool_safe_canonical
from app.models import McpLlmAxisScore, McpServerRegistry
from app.rating_view import published_scores
from clerk_m2m_auth import Principal, get_principal
from serving_model_allowlist import serving_model_allowlist

router = APIRouter(tags=["export"])


class AxisScore(BaseModel):
    axis_name: str
    label: str
    p_top: float
    p_critical: float
    p_danger: float


class VerdictExportResponse(BaseModel):
    scores: List[AxisScore]


def _recency(r):
    """Sort key for 'newest': a row with no scored_at is older than any dated row; id breaks ties."""
    return (r.scored_at is not None, r.scored_at or datetime.min, r.id or 0)


def _render_server_csv(db: Session, server_id: str, include_headers: bool = True) -> Response:
    # An alias listing (server_identity: the same server listed by another directory) reads
    # its canonical's rows, as /s/{alias} (301), the badge, MCP get_assessment and (#19491)
    # /verdict_summary, /entity, scoring-consistency and risk_axes do (app/identity.py). On
    # prod 2026-12-26 this route answered all 13 sampled aliases with the alias row's own
    # (mostly empty) scores while the canonical was scored (r11-218). Fails open to the id.
    requested_id, server_id = server_id, pool_safe_canonical(db, server_id)
    scores = db.query(McpLlmAxisScore).filter(
        McpLlmAxisScore.server_id == server_id
    ).all()
    unscored = not scores
    # The SERVED row per axis, the same pick as GET /axis-scores/summary/{id}
    # (axis_scores_query_api) and /servers/{id}/axis-scores-summary: the operator serving
    # allowlist first (POSTMORTEM_20261030), then the newest scored_at per axis. This used to
    # write EVERY stored row in table order, with no scored_at or model_version column, so one
    # CSV carried overall_risk HIGH, HIGH and CRITICAL and its first row was a retired verdict.
    # History stays at /axis-scores/servers/{id} and /servers/{id}/scoring-timeline.
    allowlist = serving_model_allowlist()
    if allowlist is not None:
        allowed = set(allowlist)
        scores = [s for s in scores if s.model_version in allowed]
    newest = {}
    for s in scores:
        cur = newest.get(s.axis_name)
        if cur is None or _recency(s) > _recency(cur):
            newest[s.axis_name] = s
    scores = [newest[k] for k in sorted(newest)]

    # overall_risk is the published tier; the model's own label for it is the last column of that row.
    scores, model_overall = published_scores(db, server_id, scores)
    if unscored and not scores:        # a public report states a tier without a score of ours
        raise HTTPException(status_code=404, detail="Server not found")

    output = StringIO()
    writer = csv.writer(output)
    if include_headers:
        writer.writerow(["axis_name", "label", "p_top", "p_critical", "p_danger", "model_overall_risk"])
    for score in scores:
        writer.writerow([
            score.axis_name,
            score.label,
            score.p_top,
            score.p_critical,
            score.p_danger,
            model_overall if score.axis_name == "overall_risk" else None,
        ])
    headers = {"Content-Disposition": f'attachment; filename="{server_id}.csv"'}
    if requested_id != server_id:      # the file is the main listing's; the id asked for is a header
        headers["X-Requested-Server-Id"] = quote(requested_id, safe="")
    return Response(content=output.getvalue(), media_type="text/csv", headers=headers)


@router.get("/export/{server_id}")
def get_verdict_export(
    server_id: str,
    include_headers: bool = True,
    db: Session = Depends(get_session),
) -> Response:
    """Export per-server 7-axis rows as CSV."""
    return _render_server_csv(db, server_id, include_headers=include_headers)


@router.get("/api/export/server/{server_id}.csv")
def export_server_csv(
    server_id: str,
    include_headers: bool = True,
    db: Session = Depends(get_session),
    principal: Principal = Depends(get_principal),
) -> Response:
    """Authenticated CSV export of a single server's risk axes."""
    return _render_server_csv(db, server_id, include_headers=include_headers)


@router.get("/api/export/portfolio.csv")
def export_portfolio_csv(
    risk: str = "",
    source: str = "",
    limit: int = 250,
    db: Session = Depends(get_session),
    principal: Principal = Depends(get_principal),
) -> Response:
    """Authenticated CSV export of registry servers (filtered optionally by tier/source).

    One row per SERVER, as /servers (#19490) and the perspectives (#19578) list them: an alias
    listing (server_identity canonical <> self) is left out, because its page shows its
    canonical's assessment while this CSV wrote the alias row's own stored tier (prod RO
    2026-12-27: 43/250 default rows were aliases; r11-294). A listing whose tier the public page
    hides (held-back pool, server_verdict_router._hidden_ids) writes risk_tier "withheld" with no
    verdict or trust_score, and never matches a risk filter (membership in a tier-filtered export
    would disclose the tier). A failed pool read withholds every row it was asked about.
    Rows come in server_id order, so the export is deterministic.
    Kill switch: IDENTITY_RESOLVE=0 keeps alias listings (per-listing, as before)."""
    from app.identity import enabled as identity_enabled
    from app.models import ServerIdentity
    from server_verdict_router import _hidden_ids
    from sqlalchemy import and_, exists

    bounded = max(1, min(int(limit), 1000))
    tier_filter = risk.strip().upper()
    stmt = select(McpServerRegistry)
    if tier_filter:
        stmt = stmt.where(func.upper(McpServerRegistry.risk_tier) == tier_filter)
    if source.strip():
        stmt = stmt.where(McpServerRegistry.registry_source == source.strip())
    if identity_enabled():
        stmt = stmt.where(~exists(select(ServerIdentity.server_id).where(and_(
            ServerIdentity.server_id == McpServerRegistry.server_id,
            ServerIdentity.canonical_server_id != ServerIdentity.server_id))))
    stmt = stmt.order_by(McpServerRegistry.server_id)

    rows, hidden, after = [], set(), None
    # A tier-filtered export drops hidden listings, so read on by server_id keyset until the
    # page is full or the filter is exhausted (hidden listings are ~0.3% of a tier, so this
    # is normally one read). Unfiltered exports keep hidden rows, withheld, in one read.
    for _ in range(5):
        page = stmt if after is None else stmt.where(McpServerRegistry.server_id > after)
        want = bounded - len(rows)
        chunk = db.execute(page.limit(want)).scalars().all()
        if not chunk:
            break
        h = _hidden_ids(db, [r.server_id for r in chunk])
        if tier_filter:
            rows.extend(r for r in chunk if r.server_id not in h)
        else:
            rows, hidden = chunk, h
            break
        after = chunk[-1].server_id
        if len(rows) >= bounded or len(chunk) < want:
            break

    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(["server_id", "name", "registry_source", "risk_tier", "verdict", "trust_score", "url"])
    for r in rows:
        withheld = r.server_id in hidden
        writer.writerow([
            r.server_id,
            r.name or "",
            r.registry_source or "",
            "withheld" if withheld else (r.risk_tier or "unassessed"),
            "" if withheld else (r.verdict or ""),
            "" if withheld or r.trust_score is None else r.trust_score,
            r.url or "",
        ])
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="assaymark_portfolio.csv"'},
    )


if __name__ == "__main__":
    import os
    os.environ.setdefault("DATABASE_URL", "sqlite://")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    app = FastAPI()
    app.include_router(router)

    test_engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    def test_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_session] = test_get_session
    app.dependency_overrides[get_principal] = lambda: Principal(user_id="exp-admin", role="admin")

    with TestSession() as session:
        session.add(McpServerRegistry(server_id="test-server-123", name="Demo MCP", registry_source="github", risk_tier="HIGH", url="https://github.com/org/demo"))
        session.add_all([
            McpLlmAxisScore(id=1, server_id="test-server-123", axis_name="overall_risk", label="HIGH", model_version="v3", p_top=0.9, p_critical=0.8, p_danger=0.7),
            McpLlmAxisScore(id=2, server_id="test-server-123", axis_name="auth_strength", label="WEAK", model_version="v3", p_top=0.85, p_critical=0.75, p_danger=0.65),
        ])
        session.commit()

    client = TestClient(app)
    r1 = client.get("/export/test-server-123")
    assert r1.status_code == 200 and r1.headers["content-type"].startswith("text/csv")
    lines = r1.text.splitlines()
    assert len(lines) >= 2 and lines[0] == "axis_name,label,p_top,p_critical,p_danger,model_overall_risk"

    r2 = client.get("/api/export/server/test-server-123.csv")
    assert r2.status_code == 200 and "overall_risk,HIGH" in r2.text

    r3 = client.get("/api/export/portfolio.csv?risk=HIGH")
    assert r3.status_code == 200 and "test-server-123,Demo MCP,github,HIGH" in r3.text
    print("PASS")
