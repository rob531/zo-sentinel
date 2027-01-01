"""POST /api/standing-orders/evaluate applies every rule it is given or answers 400."""
import itertools

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models as M
from app.db import get_session
from services.active.standing_orders_eval_api.router import router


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


@pytest.fixture()
def evaluate(env):
    client, add = env
    add(M.McpToolListSnapshot(server_id="a", read_date="2026-12-20", tool_name="exec", source="mcpsec_t"))
    return lambda rules: client.post("/api/standing-orders/evaluate", params={"server_id": "a"}, json=rules)


@pytest.mark.parametrize("rules,named", [
    ({"forbiden_tools": ["exec"]}, "forbiden_tools"),
    ({"required_tools": ["exec"], "Forbidden_Tools": ["exec"]}, "Forbidden_Tools"),
    ({"rules": {"forbiden_tools": ["exec"]}}, "forbiden_tools"),
    ({"rules": {}, "forbidden_tools": ["exec"]}, "forbidden_tools"),
    ({"rule_set": {}, "forbidden_tools": ["exec"]}, "forbidden_tools"),
    ({"required_tools": ["exec"], "must_include_tools": ["other"]}, "must_include_tools"),
    ({"rules": None}, "rules"),
])
def test_a_rule_that_cannot_be_applied_is_refused(evaluate, rules, named):
    r = evaluate(rules)
    assert r.status_code == 400, r.text
    assert named in r.json()["detail"]


@pytest.mark.parametrize("wrap", [
    lambda r: r, lambda r: {"rules": r}, lambda r: {"rule_set": r}, lambda r: {"rule_set": {"rules": r}}])
def test_plain_and_wrapped_rules_are_applied(evaluate, wrap):
    assert evaluate(wrap({"forbidden_tools": ["exec"]})).json()["servers"][0]["status"] == "FAIL"
    assert evaluate(wrap({"required_tools": ["exec"]})).json()["servers"][0]["status"] == "PASS"


def test_null_spelling_does_not_hide_the_other(evaluate):
    s = evaluate({"forbidden_tools": None, "must_not_include_tools": ["exec"]}).json()["servers"][0]
    assert s["status"] == "FAIL"


@pytest.mark.parametrize("rules", [{}, {"rules": {}}, {"rule_set": {}}])
def test_no_rules_is_still_accepted(evaluate, rules):
    r = evaluate(rules)
    assert r.status_code == 200 and r.json()["servers"][0]["status"] == "UNCHANGED"
