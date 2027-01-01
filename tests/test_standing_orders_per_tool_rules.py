"""POST /api/standing-orders/evaluate: rules that name tools are applied to those tools."""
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
def evaluate(monkeypatch):
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    M.Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    ids = itertools.count(1)
    with Session() as s:
        s.add_all([
            M.McpToolListSnapshot(
                id=next(ids), server_id="a.example.com", read_date="2026-12-20", tool_name="search",
                description="Search the index", param_names=["query", "limit"],
                annotations={"readOnlyHint": True}, source="mcpsec_t"),
            M.McpToolListSnapshot(
                id=next(ids), server_id="a.example.com", read_date="2026-12-20", tool_name="fetch",
                description="Fetch a page", param_names=["url"],
                annotations={"readOnlyHint": False}, source="mcpsec_t"),
            M.McpHandshakeReading(
                id=next(ids), server_id="a.example.com", read_date="2026-12-20", init_status=200,
                tools_status=200, capabilities={}, tool_count=2, source="mcpx_t"),
        ])
        s.commit()

    def session():
        with Session() as s:
            yield s

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = session
    client = TestClient(app)
    return lambda rules: client.post(
        "/api/standing-orders/evaluate", params={"server_id": "a.example.com"}, json=rules)


def _server(r):
    assert r.status_code == 200, r.text
    return r.json()["servers"][0]


@pytest.mark.parametrize("rule", ["required_param_names", "required_parameters"])
def test_param_rules_are_checked_on_the_named_tool(evaluate, rule):
    assert _server(evaluate({rule: {"search": ["query"]}}))["status"] == "PASS"
    failing = _server(evaluate({rule: {"search": ["query", "cursor"]}}))
    assert failing["status"] == "FAIL"
    assert failing["passed"] is False


def test_param_rule_on_an_absent_tool_still_fails_naming_that_tool(evaluate):
    s = _server(evaluate({"required_param_names": {"nope": ["x"]}}))
    assert s["status"] == "FAIL"
    assert any(c.get("tool_name") == "nope" for c in s["checks"])


def test_param_rule_checks_every_tool_in_the_mapping(evaluate):
    s = _server(evaluate({"required_param_names": {"search": ["query"], "fetch": ["query"]}}))
    assert s["status"] == "FAIL"
    assert sorted(c["status"] for c in s["checks"] if c.get("rule") == "required_param_names") == ["FAIL", "PASS"]


@pytest.mark.parametrize("rule", ["required_annotations", "required_hints"])
def test_annotation_rules_are_checked_on_the_named_tool(evaluate, rule):
    assert _server(evaluate({rule: {"search": {"readOnlyHint": True}}}))["status"] == "PASS"
    assert _server(evaluate({rule: {"fetch": {"readOnlyHint": True}}}))["status"] == "FAIL"


def test_description_rules_answer_instead_of_400(evaluate):
    assert _server(evaluate({"required_description_contains": {"search": "index"}}))["status"] == "PASS"
    assert _server(evaluate({"required_description_contains": {"search": "zzz"}}))["status"] == "FAIL"
    assert _server(evaluate({"forbidden_description_contains": {"search": "delete"}}))["status"] == "PASS"
    assert _server(evaluate({"forbidden_description_contains": {"search": "index"}}))["status"] == "FAIL"


def test_description_rule_values_must_still_be_strings(evaluate):
    r = evaluate({"required_description_contains": {"search": 5}})
    assert r.status_code == 400
    assert evaluate({"required_description_contains": "index"}).status_code == 400


@pytest.mark.parametrize("value,status", [
    ([200], "PASS"), (["200"], "PASS"), (200, "PASS"), ([404, 500], "FAIL"), ([200, "404"], "PASS")])
def test_init_statuses_accept_whole_numbers(evaluate, value, status):
    assert _server(evaluate({"allowed_init_statuses": value}))["status"] == status


@pytest.mark.parametrize("value", [["ok"], [True], [2.5], [None], "200"])
def test_init_statuses_that_are_not_codes_are_still_refused(evaluate, value):
    assert evaluate({"allowed_init_statuses": value}).status_code == 400
