"""POST /api/shared-ground resolves a name only when it belongs to one server."""
import itertools

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models as M
from app.db import get_session
from services.active.shared_dependency_api.router import router


@pytest.fixture()
def env(monkeypatch):
    """(client, add): the service router on its own app and an empty in-memory database."""
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    M.Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    ids = itertools.count(1)

    def session():
        with Session() as s:
            yield s

    def add(*rows):
        with Session() as s:
            for row in rows:
                col = row.__table__.columns.get("id")
                if col is not None and row.id is None and "CHAR" not in str(col.type):
                    row.id = next(ids)
            s.add_all(rows)
            s.commit()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = session
    return TestClient(app), add


def _reg(i, name, tier="LOW"):
    return M.McpServerRegistry(server_id=i, name=name, url=f"https://{i}.example.net/mcp", risk_tier=tier)


def _identity(i, canon):
    return M.ServerIdentity(server_id=i, canonical_server_id=canon, base_key=canon, identity_key=canon,
                            identity_class="c", rule="r")


def _post(client, *servers):
    r = client.post("/api/shared-ground", json={"servers": list(servers)})
    assert r.status_code == 200, r.text
    body = r.json()
    return [s["server_id"] for s in body["servers"]], body


def test_a_name_held_by_two_servers_is_reported_not_picked(env):
    client, add = env
    add(_reg("a", "weather", "CRITICAL"), _reg("w2", "Weather"))
    ids, body = _post(client, "weather")
    assert ids == [] and body["unresolved_servers"] == ["weather"]
    found = [f for f in body["findings"] if f["code"] == "AMBIGUOUS_SERVER"]
    assert len(found) == 1 and found[0]["servers"] == ["weather"]
    assert found[0]["evidence"] == {"candidate_ids": ["a", "w2"], "candidate_count": 2}
    assert "UNKNOWN_SERVER" not in {f["code"] for f in body["findings"]}
    assert body["counts"]["servers_unresolved"] == 1


def test_ids_win_over_names(env):
    client, add = env
    add(_reg("a", "weather"), _reg("w2", "Weather"), _reg("weather", "other"))
    assert _post(client, "a")[0] == ["a"]
    assert _post(client, "W2")[0] == ["w2"]
    assert _post(client, "weather")[0] == ["weather"]


def test_unique_and_missing_names(env):
    client, add = env
    add(_reg("a", "weather"))
    assert _post(client, "Weather")[0] == ["a"]
    ids, body = _post(client, "nope")
    assert ids == [] and "UNKNOWN_SERVER" in {f["code"] for f in body["findings"]}


def test_listings_of_one_server_resolve_to_its_main_listing(env):
    client, add = env
    add(_reg("a", "weather"), _reg("z", "weather"), _identity("a", "z"), _identity("z", "z"))
    assert _post(client, "weather")[0] == ["z"]
