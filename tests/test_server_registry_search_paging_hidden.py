"""A tier-filtered page's cursor never names a row it hid (r11-45).

?risk_tier= drops rows whose shown tier differs from the stored one (held-back
agent-payments servers). If next_cursor named the last row READ, a dropped row's id
would come back in the cursor and reveal that its stored tier matched the filter.
"""
import os
from datetime import datetime

os.environ.setdefault("APP_JWT_SECRET", "test-secret-at-least-32-bytes-long-xx")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import server_registry_search_api as sapi
from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry

HIDDEN = {"hybrid", "pay"}


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v5")
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    with TS() as s:
        s.add_all([
            McpServerRegistry(server_id="a1", name="tools a", url="https://e.com/a",
                              registry_source="npm", risk_tier="HIGH"),
            McpServerRegistry(server_id="hybrid", name="x402 rescored", url="https://e.com/h",
                              registry_source="npm", risk_tier="HIGH"),
            McpServerRegistry(server_id="pay", name="x402 payments", url="https://e.com/p",
                              registry_source="npm", risk_tier="HIGH"),
            McpServerRegistry(server_id="z1", name="tools z", url="https://e.com/z",
                              registry_source="npm", risk_tier="HIGH"),
        ])
        for i, (sid, mv, label, day) in enumerate([
                ("pay", "v5", "HIGH", 1),
                ("hybrid", "v5", "HIGH", 1),
                ("hybrid", "v6c_x402_hybrid", "LOW", 2)], start=1):
            s.add(McpLlmAxisScore(id=i, server_id=sid, model_version=mv,
                                  axis_name="overall_risk", label=label,
                                  scored_at=datetime(2026, 12, day)))
        s.commit()

    def session():
        with TS() as s:
            yield s

    app = FastAPI()
    app.include_router(sapi.router)
    app.dependency_overrides[get_session] = session
    return TestClient(app, raise_server_exceptions=False)


def _get(client, **params):
    r = client.get("/servers/search", params={"risk_tier": "HIGH", **params})
    return r


def test_rows_are_hidden_at_all(client):
    # Guard against a vacuous pass: the fixture really does hide the payments rows.
    r = client.get("/servers/search", params={"q": "x402"})
    assert {x["server_id"]: x["risk_tier"] for x in r.json()["results"]} == {
        "hybrid": None, "pay": None}


@pytest.mark.parametrize("limit", [1, 2, 3])
def test_walk_never_puts_a_hidden_id_in_the_cursor(client, limit):
    seen, cursors, after = [], [], None
    for _ in range(10):
        p = {"limit": limit}
        if after:
            p["after"] = after
        r = _get(client, **p)
        assert r.status_code == 200, r.text
        body = r.json()
        seen += [x["server_id"] for x in body["results"]]
        after = body["next_cursor"]
        if not after:
            break
        cursors.append(after)
    assert seen == ["a1", "z1"]
    assert not any(h in c for c in cursors for h in HIDDEN), cursors


def test_first_page_cursor_is_the_shown_row(client):
    body = _get(client, limit=1).json()
    assert [x["server_id"] for x in body["results"]] == ["a1"]
    assert sapi._parse_cursor(body["next_cursor"]) == ("a", "a1")


def test_budget_out_on_hidden_rows_still_makes_progress(client, monkeypatch):
    # Argon r11-45 v2: pinned to the last SHOWN row, a page whose budget ran out on
    # hidden rows made the next page re-read them and dead-end. Now it resumes after
    # the last row scanned (sealed), so the walk reaches z1.
    monkeypatch.setattr(sapi, "_MAX_READ_ROUNDS", 1)
    monkeypatch.setattr(sapi, "MAX_LIMIT", 1)  # one round of 2 rows: hybrid, pay
    r = _get(client, limit=1, after=sapi._seal_cursor("a", "a1"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["results"] == [] and body["next_cursor"]
    assert not any(h in body["next_cursor"] for h in HIDDEN)
    nxt = _get(client, limit=1, after=body["next_cursor"]).json()
    assert [x["server_id"] for x in nxt["results"]] == ["z1"]
    assert nxt["next_cursor"] is None


def test_small_limit_does_not_shrink_the_read_budget(client, monkeypatch):
    # limit=1 still reads a full page per round, so one round reads past both hidden rows.
    monkeypatch.setattr(sapi, "_MAX_READ_ROUNDS", 1)
    r = _get(client, limit=1, after=sapi._seal_cursor("a", "a1"))
    assert r.status_code == 200, r.text
    assert [x["server_id"] for x in r.json()["results"]] == ["z1"]
