"""axis_change_attribution_probe.py -- FastAPI probe: GET /probes/axes/attribution.

Detects axis label changes between model versions and attributes them to
signals/enrichments available in the mesh/pipeline store.
Reads app tables via SQLAlchemy only. (GR-29, 2026-11-27: signal/mesh attribution
used to come from the factory write_service bus, which is not in the Fly image, so
every lookup failed silently and returned nothing. mcp_signal_scores and mesh_memory
have no Postgres plane; attribution is the model label until they do.)
"""
from __future__ import annotations

from typing import Optional
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, func, text
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry
from app.rating_view import shown_scores
from trust_gating_override import trust_gate

router = APIRouter(prefix="/api/probes", tags=["probes"])

AXES = ("overall_risk", "auth_strength", "capability_breadth", "data_sensitivity",
        "network_egress", "maintainer_trust", "exploit_surface")


class AxisChange(BaseModel):
    server_id: str
    server_name: Optional[str] = None
    url: Optional[str] = None
    axis_name: str
    old_label: Optional[str] = None
    new_label: Optional[str] = None
    old_model_version: Optional[str] = None
    new_model_version: str
    attribution_sources: list[str] = []


class AttributionResponse(BaseModel):
    changes: list[AxisChange]
    total: int
    since_version: Optional[str] = None


def _attribution_sources(server_id: str, axis_name: str, new_label: Optional[str]) -> list[str]:
    """Gather attribution sources for an axis label change."""
    sources = []
    if new_label:
        sources.append(f"model_label:{new_label}")
    return list(dict.fromkeys(sources))  # dedupe preserve order


@router.get("/axes/attribution", response_model=AttributionResponse)
def get_axis_attribution(
    since_version: Optional[str] = None,
    axis: Optional[str] = None,
    limit: int = 100,
    db: Session = Depends(get_session),
) -> AttributionResponse:
    """Detect axis label changes between model versions and attribute each
    to signals/enrichments found in the mesh/pipeline store.

    - since_version: only show changes where new_model_version > this
    - axis: filter to one axis (e.g. 'overall_risk')
    - limit: max servers to analyse (default 100)
    """
    if limit < 1 or limit > 500:
        raise HTTPException(status_code=400, detail="limit must be 1-500")
    if axis and axis not in AXES:
        raise HTTPException(status_code=400, detail=f"axis must be one of {AXES}")

    axes_to_check = (axis,) if axis else AXES

    # Find servers with scores in more than one model_version (i.e. a change occurred)
    subq = (
        select(McpLlmAxisScore.server_id, func.count(func.distinct(McpLlmAxisScore.model_version)).label("vc"))
        .where(McpLlmAxisScore.axis_name.in_(axes_to_check))
        .group_by(McpLlmAxisScore.server_id)
        .having(func.count(func.distinct(McpLlmAxisScore.model_version)) > 1)
        .subquery()
    )
    multi_version_servers = [
        r[0] for r in db.execute(select(subq.c.server_id).limit(limit)).all()
    ]

    if not multi_version_servers:
        return AttributionResponse(changes=[], total=0, since_version=since_version)

    changes: list[AxisChange] = []

    # Bulk-load every axis-score row and registry row for the candidate servers in
    # TWO queries, replacing the former per-server N+1 (one version query, one
    # registry get, and an old/new label query per version-pair per axis -- up to
    # ~limit * pairs * len(axes) * 2 round-trips, measured as 100 per-server
    # round-trips on prod). This is RESULT-IDENTICAL: uq_axis_scores_natural
    # (server_id, axis_name, model_version) guarantees at most one row per
    # (server, axis, version), so the former `.first()` label lookups are exactly a
    # dict keyed on that triple, and the per-server version list is the distinct
    # model_versions seen for the checked axes ordered by min(scored_at).
    score_rows = db.execute(
        select(
            McpLlmAxisScore.server_id,
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.model_version,
            McpLlmAxisScore.label,
            McpLlmAxisScore.scored_at,
        ).where(
            McpLlmAxisScore.server_id.in_(multi_version_servers),
            McpLlmAxisScore.axis_name.in_(axes_to_check),
        )
    ).all()

    label_by: dict[tuple[str, str, str], Optional[str]] = {}
    ver_min_scored: dict[str, dict[str, Optional[datetime]]] = {}
    for sid, ax_name, mv, lbl, sat in shown_scores(db, score_rows):
        label_by[(sid, ax_name, mv)] = lbl
        vm = ver_min_scored.setdefault(sid, {})
        if mv not in vm:
            vm[mv] = sat
        else:
            cur = vm[mv]
            if sat is not None and (cur is None or sat < cur):
                vm[mv] = sat

    reg_rows = db.execute(
        select(McpServerRegistry.server_id, McpServerRegistry.name, McpServerRegistry.url)
        .where(McpServerRegistry.server_id.in_(multi_version_servers))
    ).all()
    reg_by = {sid: (nm, u) for sid, nm, u in reg_rows}

    for server_id in multi_version_servers:
        vm = ver_min_scored.get(server_id, {})
        # Versions present for the checked axes, ordered by min(scored_at) ascending
        # with NULL mins last -- matches the former
        # `GROUP BY model_version ORDER BY min(scored_at)` under Postgres (NULLS LAST).
        # model_version is a deterministic secondary key so an exact min(scored_at)
        # tie is ordered predictably (the former bare ORDER BY min(scored_at) left
        # ties undefined); in practice each rescore wave stamps a distinct scored_at
        # so ties do not arise across versions.
        versions = sorted(vm.keys(), key=lambda v: (vm[v] is None, vm[v], v))
        if len(versions) < 2:
            continue

        if since_version:
            since_idx = -1
            for i, v in enumerate(versions):
                if v == since_version:
                    since_idx = i
                    break
            if since_idx < 0:
                continue
            pairs = [(versions[i - 1], versions[i]) for i in range(since_idx + 1, len(versions))]
        else:
            # Compare adjacent versions
            pairs = [(versions[i - 1], versions[i]) for i in range(1, len(versions))]

        name, url = reg_by.get(server_id, (None, None))

        for old_ver, new_ver in pairs:
            for ax in axes_to_check:
                old_label = label_by.get((server_id, ax, old_ver))
                new_label = label_by.get((server_id, ax, new_ver))

                if old_label != new_label:
                    attribution = _attribution_sources(server_id, ax, new_label)
                    changes.append(AxisChange(
                        server_id=server_id,
                        server_name=name,
                        url=url,
                        axis_name=ax,
                        old_label=old_label,
                        new_label=new_label,
                        old_model_version=old_ver,
                        new_model_version=new_ver,
                        attribution_sources=attribution,
                    ))

    return AttributionResponse(
        changes=changes,
        total=len(changes),
        since_version=since_version,
    )


if __name__ == "__main__":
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

    # Seed: two servers, two model versions each
    # Server "srv1" has a label change: overall_risk MEDIUM -> HIGH
    s = TS()
    s.add(McpServerRegistry(server_id="srv1", name="Test MCP", url="https://example.com/test"))
    s.add(McpServerRegistry(server_id="srv2", name="Stable MCP", url="https://example.com/stable"))
    # v1 scores
    idx = 1
    for ax, lbl in (("overall_risk", "MEDIUM"), ("auth_strength", "WEAK"),
                    ("maintainer_trust", "NEW"), ("exploit_surface", "LOW")):
        s.add(McpLlmAxisScore(
            id=idx, server_id="srv1", axis_name=ax, label=lbl, model_version="v1.0"
        )); idx += 1
    for ax, lbl in (("overall_risk", "LOW"), ("auth_strength", "STRONG")):
        s.add(McpLlmAxisScore(
            id=idx, server_id="srv2", axis_name=ax, label=lbl, model_version="v1.0"
        )); idx += 1
    # v2 scores -- srv1 changes overall_risk MEDIUM->HIGH; srv2 unchanged
    for ax, lbl in (("overall_risk", "HIGH"), ("auth_strength", "WEAK"),
                    ("maintainer_trust", "ESTABLISHED"), ("exploit_surface", "MODERATE")):
        s.add(McpLlmAxisScore(
            id=idx, server_id="srv1", axis_name=ax, label=lbl, model_version="v2.0"
        )); idx += 1
    for ax, lbl in (("overall_risk", "LOW"), ("auth_strength", "STRONG")):
        s.add(McpLlmAxisScore(
            id=idx, server_id="srv2", axis_name=ax, label=lbl, model_version="v2.0"
        )); idx += 1
    s.commit(); s.close()

    app = FastAPI(); app.include_router(router)

    def _override_session():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _override_session
    c = TestClient(app)

    # Happy path: at least one attributed axis change should be returned
    r = c.get("/api/probes/axes/attribution")
    assert r.status_code == 200, f"Expected 200, got {r.status_code}: {r.text}"
    j = r.json()
    assert j["total"] >= 1, f"Expected at least 1 change, got {j}"
    # srv1's overall_risk changed MEDIUM->HIGH between v1.0 and v2.0
    overall_changes = [c for c in j["changes"] if c["axis_name"] == "overall_risk" and c["server_id"] == "srv1"]
    assert len(overall_changes) >= 1, f"No overall_risk change for srv1: {j}"
    chg = overall_changes[0]
    assert chg["old_label"] == "MEDIUM", chg
    assert chg["new_label"] == "HIGH", chg
    assert chg["old_model_version"] == "v1.0", chg
    assert chg["new_model_version"] == "v2.0", chg
    assert "model_label:HIGH" in chg["attribution_sources"], chg

    # Filter by axis
    r2 = c.get("/api/probes/axes/attribution?axis=overall_risk")
    assert r2.status_code == 200, r2.text
    j2 = r2.json()
    assert all(c["axis_name"] == "overall_risk" for c in j2["changes"]), j2

    # Filter by since_version (only changes after v1.0)
    r3 = c.get("/api/probes/axes/attribution?since_version=v1.0")
    assert r3.status_code == 200, r3.text
    j3 = r3.json()
    for c3 in j3["changes"]:
        assert c3["new_model_version"] != "v1.0", f"Should not include v1.0 changes: {c3}"
        assert c3["old_model_version"] == "v1.0", c3

    # Invalid axis
    r4 = c.get("/api/probes/axes/attribution?axis=invalid_axis")
    assert r4.status_code == 400, r4.text

    # limit bounds
    r5 = c.get("/api/probes/axes/attribution?limit=0")
    assert r5.status_code == 400, r5.text

    # ------------------------------------------------------------------ #
    # EQUIVALENCE HARNESS (two-pole anti-vanity).                          #
    # The optimized bulk handler must return an AttributionResponse        #
    # IDENTICAL to the original per-row algorithm across a parameter       #
    # matrix on a richer fixture (distinct scored_at, 3-version chains,    #
    # an axis absent from a middle version, a multi-version server with no #
    # label change, a single-version server excluded by HAVING, and a      #
    # server with no registry row). This is the reference oracle: if the   #
    # rewrite ever diverges from the original semantics the matrix fails.  #
    # ------------------------------------------------------------------ #
    from datetime import timedelta as _td

    def _reference_attribution(rdb, since_version, axis, limit):
        """The ORIGINAL per-server/per-row algorithm, frozen here as the oracle."""
        axl = (axis,) if axis else AXES
        rsubq = (
            select(McpLlmAxisScore.server_id,
                   func.count(func.distinct(McpLlmAxisScore.model_version)).label("vc"))
            .where(McpLlmAxisScore.axis_name.in_(axl))
            .group_by(McpLlmAxisScore.server_id)
            .having(func.count(func.distinct(McpLlmAxisScore.model_version)) > 1)
            .subquery()
        )
        multi = [r[0] for r in rdb.execute(select(rsubq.c.server_id).limit(limit)).all()]
        out: list[AxisChange] = []
        for sid in multi:
            vrows = rdb.execute(
                select(McpLlmAxisScore.model_version)
                .where(McpLlmAxisScore.server_id == sid,
                       McpLlmAxisScore.axis_name.in_(axl))
                .group_by(McpLlmAxisScore.model_version)
                .order_by(func.min(McpLlmAxisScore.scored_at).asc())
            ).scalars().all()
            vers = list(vrows)
            if len(vers) < 2:
                continue
            if since_version:
                si = -1
                for i, v in enumerate(vers):
                    if v == since_version:
                        si = i
                        break
                if si < 0:
                    continue
                prs = [(vers[i - 1], vers[i]) for i in range(si + 1, len(vers))]
            else:
                prs = [(vers[i - 1], vers[i]) for i in range(1, len(vers))]
            rreg = rdb.get(McpServerRegistry, sid)
            nm = rreg.name if rreg else None
            u = rreg.url if rreg else None
            for ov, nv in prs:
                for ax in axl:
                    orow = rdb.execute(select(McpLlmAxisScore).where(
                        McpLlmAxisScore.server_id == sid,
                        McpLlmAxisScore.axis_name == ax,
                        McpLlmAxisScore.model_version == ov)).scalars().first()
                    nrow = rdb.execute(select(McpLlmAxisScore).where(
                        McpLlmAxisScore.server_id == sid,
                        McpLlmAxisScore.axis_name == ax,
                        McpLlmAxisScore.model_version == nv)).scalars().first()
                    ol = orow.label if orow else None
                    nl = nrow.label if nrow else None
                    if ol != nl:
                        out.append(AxisChange(
                            server_id=sid, server_name=nm, url=u, axis_name=ax,
                            old_label=ol, new_label=nl, old_model_version=ov,
                            new_model_version=nv,
                            attribution_sources=_attribution_sources(sid, ax, nl)))
        return AttributionResponse(changes=out, total=len(out), since_version=since_version)

    eng2 = create_engine("sqlite://", connect_args={"check_same_thread": False},
                         poolclass=StaticPool)
    Base.metadata.create_all(eng2)
    TS2 = sessionmaker(bind=eng2, autoflush=False, autocommit=False)
    base_ts = datetime(2026, 1, 1, 0, 0, 0)
    s2 = TS2()
    s2.add(McpServerRegistry(server_id="srvA", name="A MCP", url="https://ex/a"))
    s2.add(McpServerRegistry(server_id="srvB", name="B MCP", url="https://ex/b"))
    s2.add(McpServerRegistry(server_id="srvC", name="C MCP", url="https://ex/c"))
    # srvD intentionally has NO registry row (name/url must come back None).
    _i = [0]
    def _add(sid, ax, lbl, ver, day):
        _i[0] += 1
        s2.add(McpLlmAxisScore(id=_i[0], server_id=sid, axis_name=ax, label=lbl,
                               model_version=ver, scored_at=base_ts + _td(days=day)))
    # srvA: 3 versions, distinct scored_at. overall_risk LOW->MEDIUM->HIGH (two changes);
    # auth_strength WEAK->WEAK->STRONG (one change, v2->v3); maintainer_trust present only
    # in v1 (NEW) and v3 (ESTABLISHED) -- absent from v2 (exercises None old/new label).
    _add("srvA", "overall_risk", "LOW", "v1", 1)
    _add("srvA", "auth_strength", "WEAK", "v1", 1)
    _add("srvA", "maintainer_trust", "NEW", "v1", 1)
    _add("srvA", "overall_risk", "MEDIUM", "v2", 2)
    _add("srvA", "auth_strength", "WEAK", "v2", 2)
    _add("srvA", "overall_risk", "HIGH", "v3", 3)
    _add("srvA", "auth_strength", "STRONG", "v3", 3)
    _add("srvA", "maintainer_trust", "ESTABLISHED", "v3", 3)
    # srvB: 2 versions, identical labels -> multi-version candidate but zero changes.
    _add("srvB", "overall_risk", "LOW", "v1", 1)
    _add("srvB", "overall_risk", "LOW", "v2", 2)
    # srvC: single version -> excluded by HAVING count>1.
    _add("srvC", "overall_risk", "HIGH", "v1", 1)
    # srvD: 2 versions, a change, but no registry row -> name/url None.
    _add("srvD", "data_sensitivity", "LOW", "v1", 1)
    _add("srvD", "data_sensitivity", "HIGH", "v2", 2)
    s2.commit(); s2.close()

    app2 = FastAPI(); app2.include_router(router)
    def _override_session2():
        d = TS2()
        try:
            yield d
        finally:
            d.close()
    app2.dependency_overrides[get_session] = _override_session2
    c2 = TestClient(app2)

    matrix = [
        {}, {"axis": "overall_risk"}, {"axis": "auth_strength"},
        {"axis": "maintainer_trust"}, {"axis": "data_sensitivity"},
        {"since_version": "v1"}, {"since_version": "v2"}, {"since_version": "v99"},
        {"limit": 1}, {"axis": "overall_risk", "since_version": "v2"},
    ]
    for params in matrix:
        q = "&".join(f"{k}={v}" for k, v in params.items())
        url_ = "/api/probes/axes/attribution" + (f"?{q}" if q else "")
        got = c2.get(url_)
        assert got.status_code == 200, f"{url_}: {got.status_code} {got.text}"
        rs = TS2()
        try:
            ref = _reference_attribution(rs,
                                         params.get("since_version"),
                                         params.get("axis"),
                                         params.get("limit", 100))
        finally:
            rs.close()
        assert got.json() == ref.model_dump(), (
            f"DIVERGENCE on {url_}:\n optimized={got.json()}\n reference={ref.model_dump()}")

    # Non-degenerate: the matrix must actually exercise changes (not a vacuous pass).
    base_total = c2.get("/api/probes/axes/attribution").json()["total"]
    assert base_total >= 5, f"fixture too thin to be a real test: total={base_total}"
    # Anti-vanity (a): an unreachable since_version returns EMPTY, never fabricated.
    assert c2.get("/api/probes/axes/attribution?since_version=v99").json() == {
        "changes": [], "total": 0, "since_version": "v99"}

    print(f"PASS (equivalence matrix {len(matrix)} cases; base_total={base_total})")
