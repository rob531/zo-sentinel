"""POST /api/recall/{id} compares a version with the stored introduced/fixed/last_affected events."""
import itertools

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models as M
from app.db import get_session
from services.active.config_recall_api.router import router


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


def _statuses(env, ranges, versions, ecosystem="npm"):
    client, add = env
    add(M.VulnAdvisory(id="ADV-1", feed="osv", severity="HIGH", source_url="https://x.example/1",
                       ecosystem=ecosystem, affected_ranges=ranges),
        M.VulnLink(advisory_id="ADV-1", server_id="a", match_basis="repo_exact", match_value="r",
                   match_confidence=1.0))
    out = {}
    for v in versions:
        r = client.post("/api/recall/a", json={"version": v})
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body["findings"]) == len(body["advisories"])
        out[v] = [f["status"] for f in body["findings"]]
    return out


HIT, CLEAR, UNKNOWN = ["COMPROMISED"], [], ["UNKNOWN"]


def _semver(*events):
    return [{"type": "SEMVER", "events": list(events)}]


def test_version_inside_the_range_is_reported(env):
    ranges = _semver({"introduced": "0"}, {"fixed": "4.0.0"})
    assert _statuses(env, ranges, ["1.0.0", "v3.9.9", "0.0.0-alpha", "4.0.0", "10.0.0"]) == {
        "1.0.0": HIT, "v3.9.9": HIT, "0.0.0-alpha": HIT, "4.0.0": CLEAR, "10.0.0": CLEAR}


def test_non_zero_introduced_and_last_affected(env):
    ranges = _semver({"introduced": "2.0.0"}, {"last_affected": "2.5.0"})
    assert _statuses(env, ranges, ["1.9.9", "2.0", "2.5.0", "2.5.1"]) == {
        "1.9.9": CLEAR, "2.0": HIT, "2.5.0": HIT, "2.5.1": CLEAR}


def test_several_intervals(env):
    ranges = _semver({"introduced": "0"}, {"fixed": "1.2.0"}, {"introduced": "2.0.0"}, {"fixed": "2.3.0"})
    assert _statuses(env, ranges, ["1.1.0", "1.5.0", "2.0.0", "2.3.0"]) == {
        "1.1.0": HIT, "1.5.0": CLEAR, "2.0.0": HIT, "2.3.0": CLEAR}


def test_pre_releases_sort_before_their_release(env):
    ranges = _semver({"introduced": "1.0.0-beta.2"}, {"fixed": "4.0.0"})
    assert _statuses(env, ranges, ["1.0.0-beta.1", "1.0.0-beta.10", "1.0.0", "4.0.0-rc.1", "4.0.0+b7"]) == {
        "1.0.0-beta.1": CLEAR, "1.0.0-beta.10": HIT, "1.0.0": HIT, "4.0.0-rc.1": HIT, "4.0.0+b7": CLEAR}


def test_python_style_versions(env):
    ranges = [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "2.0"}]}]
    assert _statuses(env, ranges, ["2.0rc1", "2.0.dev3", "2.0", "2.0.post1"], "PyPI") == {
        "2.0rc1": HIT, "2.0.dev3": HIT, "2.0": CLEAR, "2.0.post1": CLEAR}


def test_events_holding_both_keys(env):
    ranges = [{"type": "ECOSYSTEM", "events": [{"introduced": "1.0.0", "fixed": "1.4.0"}]},
              {"type": "ECOSYSTEM", "events": [{"introduced": "2.0.0", "fixed": None}]}]
    assert _statuses(env, ranges, ["1.2.0", "1.4.0", "2.1.0"]) == {
        "1.2.0": HIT, "1.4.0": CLEAR, "2.1.0": HIT}


@pytest.mark.parametrize("ranges", [
    None, [], [{"type": "SEMVER", "events": []}], [{"type": "SEMVER"}],
    [{"type": "GIT", "events": [{"introduced": "0"}, {"fixed": "6504d88d"}]}],
    [{"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "not-a-version"}]}],
])
def test_a_range_that_cannot_be_read_is_unknown(env, ranges):
    assert _statuses(env, ranges, ["1.0.0"]) == {"1.0.0": UNKNOWN}


def test_a_version_that_cannot_be_read_is_unknown(env):
    assert _statuses(env, _semver({"introduced": "0"}, {"fixed": "4.0.0"}), ["latest"]) == {"latest": UNKNOWN}


def test_commit_range_beside_a_version_range_is_ignored(env):
    ranges = _semver({"introduced": "0"}, {"fixed": "4.0.0"}) + [
        {"type": "GIT", "events": [{"introduced": "0"}, {"fixed": "6504d88d"}]}]
    assert _statuses(env, ranges, ["1.0.0", "4.0.0"]) == {"1.0.0": HIT, "4.0.0": CLEAR}


def test_text_ranges_and_plain_versions(env):
    assert _statuses(env, [">=1.0.0, <2.0.0", "3.1.0"], ["1.5.0", "2.0.0", "3.1.0", "0.9.0"]) == {
        "1.5.0": HIT, "2.0.0": CLEAR, "3.1.0": HIT, "0.9.0": CLEAR}


def test_no_version_lists_every_linked_advisory(env):
    assert _statuses(env, _semver({"introduced": "0"}, {"fixed": "4.0.0"}), [None]) == {None: HIT}
