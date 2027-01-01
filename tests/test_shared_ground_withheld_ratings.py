"""POST /api/shared-ground shows a rating only where the server's public page shows one."""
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


RATING = ("risk_tier", "verdict", "verdict_reasoning", "trust_score", "confidence")


def _reg(i, name=None, tier="CRITICAL"):
    return M.McpServerRegistry(server_id=i, name=name or i, url=f"https://{i}.example.net/mcp", risk_tier=tier,
                               verdict="V", verdict_reasoning="why", trust_score=0.1, confidence=0.9)


def _identity(i, canon):
    return M.ServerIdentity(server_id=i, canonical_server_id=canon, base_key=canon, identity_key=canon,
                            identity_class="c", rule="r")


def _post(client, *servers):
    r = client.post("/api/shared-ground", json={"servers": list(servers)})
    assert r.status_code == 200, r.text
    body = r.json()
    mixed = [f for f in body["findings"] if f["code"] == "MIXED_RISK_TIER"]
    return {s["server_id"]: s for s in body["servers"]}, mixed


def test_withheld_rating_is_blank_and_marked(env):
    client, add = env
    add(_reg("p", name="x402 pay"), _reg("ok", tier="LOW"))
    got, mixed = _post(client, "p", "ok")
    assert [got["p"][k] for k in RATING] == [None] * 5
    assert got["p"]["tier_withheld"] is True
    assert mixed == []
    assert [got["ok"][k] for k in RATING] == ["LOW", "V", "why", 0.1, 0.9]
    assert got["ok"]["tier_withheld"] is False


def test_mixed_tiers_counts_only_shown_ratings(env):
    client, add = env
    add(_reg("p", name="x402 pay"), _reg("ok", tier="LOW"), _reg("mid", tier="MEDIUM"))
    _, mixed = _post(client, "p", "ok", "mid")
    assert len(mixed) == 1
    assert mixed[0]["evidence"]["tiers"] == ["LOW", "MEDIUM"] and mixed[0]["servers"] == ["mid", "ok"]
    assert "CRITICAL" not in mixed[0]["statement"]


def test_other_listing_of_a_withheld_server_is_withheld(env):
    client, add = env
    add(_reg("p", name="x402 pay"), _reg("alias"), _identity("p", "p"), _identity("alias", "p"))
    got, _ = _post(client, "alias")
    assert got["alias"]["risk_tier"] is None and got["alias"]["tier_withheld"] is True


def test_withheld_listing_of_a_shown_server_stays_withheld(env):
    client, add = env
    add(_reg("p", name="x402 pay"), _reg("canon", tier="LOW"), _identity("p", "canon"), _identity("canon", "canon"))
    got, _ = _post(client, "p", "canon")
    assert got["p"]["risk_tier"] is None and got["canon"]["risk_tier"] == "LOW"


def test_a_duplicate_answers_with_its_main_listings_rating(env):
    """A duplicate's page shows the main listing's rating; this route must not answer with the
    duplicate's own stored value (UNRATED beside a Critical main listing, 2026-12-31)."""
    client, add = env
    add(_reg("main", tier="CRITICAL"), _reg("dup", tier="UNRATED"), _reg("solo", tier="UNRATED"),
        _identity("dup", "main"), _identity("gone-main-dup", "absent"), _reg("gone-main-dup", tier="LOW"))
    got, _ = _post(client, "dup", "main", "solo", "gone-main-dup")
    assert got["dup"]["risk_tier"] == "CRITICAL" and got["dup"]["rating_from"] == "main"
    assert got["dup"]["name"] == "dup"                       # the listing itself is still the posted one
    assert got["main"]["risk_tier"] == "CRITICAL" and got["main"]["rating_from"] is None
    assert got["solo"]["risk_tier"] == "UNRATED" and got["solo"]["rating_from"] is None
    # a main listing that no longer exists: the listing answers as itself
    assert got["gone-main-dup"]["risk_tier"] == "LOW" and got["gone-main-dup"]["rating_from"] is None
