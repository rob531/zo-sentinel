"""GET /api/scoring/delta compares only score rows the other raw-score routes show."""
import os

os.environ.setdefault("DATABASE_URL", "sqlite://")

from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import axis_scores_query_api as AXQ
import server_risk_axes_api as SRA
import verdict_export_router as VER
from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry
from services.active.axis_score_delta_consumer.router import router as delta_router

T0 = datetime(2026, 12, 1)
AXES = ("overall_risk", "auth_strength")


@pytest.fixture()
def client(monkeypatch):
    for k in ("SERVING_FULL_MODEL_ALLOWLIST", "SERVING_VERSION_ORDER", "UNRATED_DISPLAY"):
        monkeypatch.delenv(k, raising=False)
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng)
    n = 0
    with S() as s:
        for sid, name, desc, tier, versions in [
                ("held", "monospay", "AI agent payments", "HIGH", ("v3", "v5")),
                ("rel", "x402 relay", "relay", "HIGH", ("v3", "v6c_x402_hybrid")),
                ("shop", "shop", "e-commerce payment catalog", "LOW", ("v3", "v5")),
                ("thin", "thin", "small tools", "UNRATED", ("v3", "v5"))]:
            s.add(McpServerRegistry(server_id=sid, name=name, description=desc, risk_tier=tier,
                                    url=f"https://{sid}.example.com/mcp"))
            for ax in AXES:
                for day, mv in enumerate(versions):
                    n += 1
                    s.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=ax, label="HIGH", label_index=2,
                                          p_top=(.7316, .5519)[day], model_version=mv,
                                          scored_at=T0 + timedelta(days=day)))
        s.commit()
    app = FastAPI()
    for r in (delta_router, AXQ.router, SRA.router, VER.router):
        app.include_router(r)

    def _s():
        with S() as s:
            yield s
    app.dependency_overrides[get_session] = _s
    return TestClient(app)


def _axes(client, sid):
    r = client.get("/api/scoring/delta", params={"server_id": sid})
    assert r.status_code == 200, r.text
    return [a["axis_name"] for a in r.json()["axes"]]


def test_held_back_server_has_no_axes(client):
    assert _axes(client, "held") == []


def test_released_server_with_one_shown_row_has_no_delta(client):
    assert _axes(client, "rel") == []


def test_unrated_server_has_no_overall_axis(client, monkeypatch):
    monkeypatch.setenv("UNRATED_DISPLAY", "1")
    assert _axes(client, "thin") == ["auth_strength"]


@pytest.mark.parametrize("sid", ["shop", "thin"])
def test_ordinary_servers_unchanged(client, sid):
    assert _axes(client, sid) == sorted(AXES)


@pytest.mark.parametrize("path", ["/api/scoring/delta?server_id={}", "/axis-scores?server_id={}",
                                  "/axis-scores/servers/{}", "/axis-scores/summary/{}",
                                  "/servers/{}/risk_axes", "/export/{}"])
def test_raw_score_routes_agree_for_a_held_back_server(client, path):
    held, shop = client.get(path.format("held")).text, client.get(path.format("shop")).text
    assert "0.7316" not in held and "0.5519" not in held
    assert "0.5519" in shop or "/risk_axes" in path
