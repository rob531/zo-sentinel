"""Held-back (agent-payments) servers show no labels on raw-score routes (r11-68).

The public page and the MCP tool hide every label of a server in the agent-payments pool
(served_tier.held_back) until the hybrid model re-scores it. GET /export/{server_id} is
unauthenticated and returned the stored overall_risk of such servers (live 2026-12-23: 93 of
172 held-back search hits, e.g. CRITICAL). shown_scores is the shared filter for raw-score
routes, so the rule lives there.
"""
from __future__ import annotations

import os

os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry
from app.rating_view import shown_scores
import verdict_export_router as VER

HYBRID = "v6c_x402_hybrid"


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
            McpServerRegistry(server_id="plain", name="acme/notes-mcp", url="https://github.com/acme/notes"),
            # Word boundaries: "sap2000" and "imap2" are not AP2.
            McpServerRegistry(server_id="sap", name="aoisaki01/sap2000-mcp", url="https://github.com/a/sap2000"),
        ])
        n = 0
        for sid, mv, lbl in [("pay", "v3.0", "CRITICAL"), ("desc", "v3.0", "HIGH"),
                             ("rel", "v3.0", "HIGH"), ("rel", HYBRID, "LOW"),
                             ("plain", "v3.0", "MEDIUM"), ("sap", "v3.0", "CRITICAL")]:
            for ax, l in (("overall_risk", lbl), ("auth_strength", "WEAK")):
                n += 1
                s.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=ax, label=l, model_version=mv,
                                      p_top=0.8, p_critical=0.5, p_danger=0.4))
        s.commit()
    return S


@pytest.fixture()
def client(Session_):
    app = FastAPI()
    app.include_router(VER.router)

    def _s():
        s = Session_()
        try:
            yield s
        finally:
            s.close()
    app.dependency_overrides[get_session] = _s
    return TestClient(app)


def _labels(text: str) -> list:
    return [ln for ln in text.splitlines()[1:] if ln]


@pytest.mark.parametrize("sid", ["pay", "desc"])
def test_export_hides_every_label_of_a_held_back_server(client, sid):
    r = client.get(f"/export/{sid}")
    assert r.status_code in (200, 404)
    body = r.text
    assert "CRITICAL" not in body and "HIGH" not in body and "WEAK" not in body
    if r.status_code == 200:
        assert _labels(body) == []


def test_export_keeps_hybrid_released_rows_only(client):
    rows = _labels(client.get("/export/rel").text)
    assert rows and all(",HIGH," not in ln for ln in rows)
    assert any(ln.startswith("overall_risk,LOW,") for ln in rows)


@pytest.mark.parametrize("sid,tier", [("plain", "MEDIUM"), ("sap", "CRITICAL")])
def test_export_unchanged_outside_the_pool(client, sid, tier):
    rows = _labels(client.get(f"/export/{sid}").text)
    assert any(ln.startswith(f"overall_risk,{tier},") for ln in rows)
    assert any(ln.startswith("auth_strength,WEAK,") for ln in rows)


def test_rows_without_model_version_follow_the_server_release(Session_):
    """Column-select callers (server_risk_axes_api) carry no model_version."""
    with Session_() as s:
        rows = s.execute(select(McpLlmAxisScore.server_id, McpLlmAxisScore.axis_name,
                                McpLlmAxisScore.label)).all()
        kept = {(r.server_id, r.axis_name, r.label) for r in shown_scores(s, rows)}
    assert not any(sid in ("pay", "desc") for sid, _, _ in kept)
    assert ("rel", "overall_risk", "LOW") in kept      # released server keeps its rows
    assert ("plain", "overall_risk", "MEDIUM") in kept
    assert ("sap", "overall_risk", "CRITICAL") in kept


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
