"""A dispute's proposed axis values are labels from that axis's published list."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import dispute_detail_api
import score_dispute_api
from app.db import get_session
from app.models import Base, McpScoreDispute, McpServerRegistry
from scoring_axis_criteria_api import AXIS_LABELS
from verdict_breakdown_api import Principal, get_principal


@pytest.fixture
def ctx():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as s:
        s.add(McpServerRegistry(server_id="srv", name="srv", url="https://srv.example.com"))
        s.commit()
    app = FastAPI()
    app.include_router(score_dispute_api.router)
    app.include_router(dispute_detail_api.router)

    def _session():
        with factory() as s:
            yield s
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_principal] = lambda: Principal(user_id="u", role="public")
    return TestClient(app), factory


def _post(client, axes):
    body = {"server_id": "srv", "proposed_overall_risk": "LOW", "reason_category": "other",
            "explanation": "the listing describes a read-only tool"}
    if axes is not None:
        body["proposed_axes"] = axes
    return client.post("/api/disputes", json=body)


@pytest.mark.parametrize("axes", [
    {"auth_strength": "some other text " + "A" * 5000},
    {"auth_strength": "BROAD"},                                  # a label of another axis
    {"auth_strength": "STRONG", "network_egress": "not a label"},
    {"auth_strength": ["STRONG"]},
    {"auth_strength": ""},
    {"not_an_axis": "STRONG"},
])
def test_value_outside_the_axis_list_is_refused_and_not_stored(ctx, axes):
    client, factory = ctx
    r = _post(client, axes)
    assert r.status_code == 400, (r.status_code, r.text[:200])
    with factory() as s:
        assert s.query(McpScoreDispute).count() == 0


def test_every_published_label_is_accepted_and_read_back(ctx):
    client, _ = ctx
    for axis in score_dispute_api.AXES:
        for label in AXIS_LABELS[axis]:
            r = _post(client, {axis: label})
            assert r.status_code == 200, (axis, label, r.text)
            got = client.get(f"/disputes/{r.json()['id']}/axes")
            assert got.status_code == 200 and label in got.text


def test_axes_stay_optional(ctx):
    client, _ = ctx
    assert _post(client, None).status_code == 200
    assert _post(client, {}).status_code == 200
