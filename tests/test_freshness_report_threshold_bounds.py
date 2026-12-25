"""FU-2110 (r11-152): /registry/freshness-report stale_threshold_days bounds.

Prod 2026-12-25: ?stale_threshold_days=9223372036854775808 -> 500 (bigint bind
overflow), ?stale_threshold_days=-1 -> 200 with every source "100% stale".
Out-of-range values must be a 422 that never reaches the database; in-range
custom values still compute.
"""
import os

os.environ.setdefault("APP_JWT_SECRET", "test-secret-at-least-32-bytes-long-xx")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "sqlite://")

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import registry_source_freshness_report_api as mod
from app.db import get_session
from app.models import Base, McpServerRegistry


@pytest.fixture()
def client_and_calls(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, future=True)
    now = datetime.now(timezone.utc)
    s = TS()
    s.add_all([
        McpServerRegistry(server_id="n1", registry_source="npm", url="u",
                          last_scanned=now - timedelta(days=2)),
        McpServerRegistry(server_id="n2", registry_source="npm", url="u",
                          last_scanned=now - timedelta(days=90)),
    ])
    s.commit(); s.close()

    calls = []
    real = mod._compute

    def spy(session, days):
        calls.append(days)
        return real(session, days)

    monkeypatch.setattr(mod, "_compute", spy)
    app = FastAPI(); app.include_router(mod.router)

    def _ov():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _ov
    return TestClient(app, raise_server_exceptions=False), calls


@pytest.mark.parametrize("bad", ["-1", "0", "366", "9223372036854775807",
                                 "9223372036854775808", "-9223372036854775809"])
def test_out_of_range_threshold_is_422_and_never_queries(client_and_calls, bad):
    c, calls = client_and_calls
    r = c.get(f"/registry/freshness-report?stale_threshold_days={bad}")
    assert r.status_code == 422, (bad, r.status_code, r.text[:200])
    assert calls == [], calls


@pytest.mark.parametrize("ok,stale_pct", [("1", 100.0), ("60", 50.0), ("365", 0.0)])
def test_in_range_threshold_still_computes(client_and_calls, ok, stale_pct):
    c, calls = client_and_calls
    r = c.get(f"/registry/freshness-report?stale_threshold_days={ok}")
    assert r.status_code == 200, r.text
    npm = {x["source"]: x for x in r.json()["sources"]}["npm"]
    assert npm["stale_servers_pct"] == stale_pct
    assert calls == [int(ok)]


def test_openapi_advertises_bounds(client_and_calls):
    c, _ = client_and_calls
    params = c.get("/openapi.json").json()["paths"]["/registry/freshness-report"]["get"]["parameters"]
    schema = {p["name"]: p["schema"] for p in params}["stale_threshold_days"]
    assert schema.get("minimum") == 1 and schema.get("maximum") == 365, schema
