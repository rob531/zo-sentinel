"""Held-back (agent-payments) servers show no labels on raw-score routes (r11-68).

The public page and the MCP tool hide every label of a server in the agent-payments pool
(served_tier.held_back) unless the version the page serves is hybrid-released. GET
/export/{server_id} is unauthenticated and returned the stored labels of such servers (live
2026-12-23: 67 held-back servers, overall 5 CRITICAL / 28 HIGH / 34 MEDIUM). shown_scores is the
shared filter for raw-score routes; GET /verdict/{id}/detail reads scores directly, so it
carries the same gate.
"""
from __future__ import annotations

import os

os.environ.setdefault("DATABASE_URL", "sqlite://")

from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry
from app.rating_view import shown_scores
import axis_scores_query_api as AXQ
import server_risk_axes_api as SRA
import verdict_axis_detail_api as VAD
import verdict_export_router as VER

HYBRID = "v6c_x402_hybrid"
T0 = datetime(2026, 12, 1)
BAD = ("CRITICAL", "HIGH", "WEAK")


@pytest.fixture(autouse=True)
def _allowlist_off(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)


@pytest.fixture()
def Session_():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng)
    with S() as s:
        s.add_all([
            McpServerRegistry(server_id="pay", name="acme/x402-mcp", url="https://github.com/acme/x402-mcp"),
            McpServerRegistry(server_id="desc", name="Acme Pay", description="Agent payments for MCP",
                              url="https://acme.example"),
            McpServerRegistry(server_id="rel", name="relay/ap2-gateway", url="https://github.com/relay/ap2"),
            McpServerRegistry(server_id="regr", name="regress/x402", url="https://github.com/regress/x402"),
            McpServerRegistry(server_id="plain", name="acme/notes-mcp", url="https://github.com/acme/notes"),
            # Word boundaries: "sap2000" is not AP2.
            McpServerRegistry(server_id="sap", name="aoisaki01/sap2000-mcp", url="https://github.com/a/sap2000"),
        ])
        n = 0
        # (server, model_version, overall label, day offset)
        for sid, mv, lbl, day in [("pay", "v3.0", "CRITICAL", 0), ("desc", "v3.0", "HIGH", 0),
                                  ("rel", "v3.0", "CRITICAL", 0), ("rel", HYBRID, "LOW", 2),
                                  ("regr", HYBRID, "LOW", 0), ("regr", "v3.4", "CRITICAL", 2),
                                  ("plain", "v3.0", "MEDIUM", 0), ("sap", "v3.0", "CRITICAL", 0)]:
            for ax, l in (("overall_risk", lbl), ("auth_strength", "WEAK" if mv != HYBRID else "STRONG")):
                n += 1
                s.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=ax, label=l, model_version=mv,
                                      p_top=0.8, p_critical=0.5, p_danger=0.4,
                                      scored_at=T0 + timedelta(days=day)))
        s.commit()
    return S


@pytest.fixture()
def client(Session_):
    app = FastAPI()
    for r in (VER.router, SRA.router, AXQ.router, VAD.router):
        app.include_router(r)

    def _s():
        s = Session_()
        try:
            yield s
        finally:
            s.close()
    app.dependency_overrides[get_session] = _s
    return TestClient(app)


def _rows(client, sid) -> list:
    r = client.get(f"/export/{sid}")
    assert r.status_code in (200, 404)
    return [ln for ln in r.text.splitlines()[1:] if ln] if r.status_code == 200 else []


def _clean(text: str) -> bool:
    return not any(b in text for b in BAD)


@pytest.mark.parametrize("sid", ["pay", "desc", "regr"])
def test_export_hides_every_label_of_a_hidden_server(client, sid):
    # regr: hybrid once, then a newer v3.4 rescore -> the page serves v3.4 and hides it.
    assert _rows(client, sid) == []


def test_export_shows_only_hybrid_rows_of_a_released_server(client):
    rows = _rows(client, "rel")
    assert any(ln.startswith("overall_risk,LOW,") for ln in rows)
    assert _clean("\n".join(rows))


def test_allowlist_kill_switch_hides_a_released_server(client, monkeypatch):
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v3.0,v3.4")
    assert _rows(client, "rel") == []
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", f"v3.0,{HYBRID}")
    assert any(ln.startswith("overall_risk,LOW,") for ln in _rows(client, "rel"))


@pytest.mark.parametrize("sid,tier", [("plain", "MEDIUM"), ("sap", "CRITICAL")])
def test_export_unchanged_outside_the_pool(client, sid, tier):
    rows = _rows(client, sid)
    assert any(ln.startswith(f"overall_risk,{tier},") for ln in rows)
    assert any(ln.startswith("auth_strength,WEAK,") for ln in rows)


@pytest.mark.parametrize("sid", ["pay", "rel", "regr"])
def test_risk_axes_route_never_serves_an_old_label(client, sid):
    r = client.get(f"/servers/{sid}/risk_axes")
    assert r.status_code in (200, 404)
    assert _clean(r.text)


@pytest.mark.parametrize("sid", ["pay", "rel", "regr"])
def test_axis_summary_route_never_serves_an_old_label(client, sid):
    r = client.get(f"/axis-scores/summary/{sid}")
    assert r.status_code in (200, 404)
    assert _clean(r.text)


def test_version_less_routes_still_show_a_released_server(client):
    assert client.get("/servers/rel/risk_axes").json()["axes"]["overall_risk"]["label"] == "LOW"
    summary = client.get("/axis-scores/summary/rel").text
    assert '"LOW"' in summary and _clean(summary)


@pytest.mark.parametrize("sid", ["pay", "desc", "regr"])
def test_detail_route_hides_a_hidden_server(client, sid):
    r = client.get(f"/verdict/{sid}/detail")
    assert r.status_code == 200
    j = r.json()
    assert j["axes"] == {} and j["risk_tier"] is None and j["verdict"] is None
    assert j["derived"]["published_overall_risk"] is None


def test_detail_route_unchanged_outside_the_pool_and_for_released(client):
    j = client.get("/verdict/sap/detail").json()
    assert j["risk_tier"] == "CRITICAL" and j["axes"]["overall_risk"]["label"] == "CRITICAL"
    j = client.get("/verdict/rel/detail").json()
    assert j["axes"]["overall_risk"]["label"] == "LOW"


def test_rows_without_model_version_never_show_for_the_pool(Session_):
    with Session_() as s:
        rows = s.execute(select(McpLlmAxisScore.server_id, McpLlmAxisScore.axis_name,
                                McpLlmAxisScore.label)).all()
        kept = {r.server_id for r in shown_scores(s, rows)}
    assert kept == {"plain", "sap"}


def test_unknown_server_rows_pass_through(Session_):
    with Session_() as s:
        s.add(McpLlmAxisScore(id=999, server_id="ghost", axis_name="overall_risk", label="HIGH",
                              model_version="v3.0"))
        s.commit()
        rows = s.query(McpLlmAxisScore).filter(McpLlmAxisScore.server_id == "ghost").all()
        assert [r.label for r in shown_scores(s, rows)] == ["HIGH"]


def test_empty_input(Session_):
    with Session_() as s:
        assert shown_scores(s, []) == []
