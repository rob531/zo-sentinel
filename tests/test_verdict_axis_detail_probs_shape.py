"""GET /verdict/{server_id}/detail must not 500 on the stored probs shape (r11-139).

Prod writes mcp_llm_axis_scores.probs as a JSON array (one probability per label
index; 171,801/171,801 rows in a 2% sample on 2026-12-24). AxisDetail typed probs as
a dict, so pydantic rejected every scored server and the public route returned 500
for all of them. Pole B (old code): the list case raises. Pole A (fix): list and dict
are served as stored; any other shape is served as None, never a 500.
"""
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry
import verdict_axis_detail_api as m

AXES = m.AXES


def _client(probs_by_server):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    i = 0
    for sid, probs in probs_by_server.items():
        s.add(McpServerRegistry(server_id=sid, name="srv " + sid, url="https://example.invalid/" + sid))
        for ax in AXES:
            i += 1
            s.add(McpLlmAxisScore(id=i, server_id=sid, axis_name=ax, label="LOW", label_index=0,
                                  p_top=0.8, probs=probs, model_version="v3.4_test"))
    s.commit()
    s.close()
    app = FastAPI()
    app.include_router(m.router)

    def _sess():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _sess
    return TestClient(app, raise_server_exceptions=False)


def test_list_probs_served_not_500():
    c = _client({"lst": [0.0078, 0.2207, 0.3203, 0.4512]})
    r = c.get("/verdict/lst/detail")
    assert r.status_code == 200, r.text
    axes = r.json()["axes"]
    assert axes, r.json()
    for ax, d in axes.items():
        assert d["probs"] == [0.0078, 0.2207, 0.3203, 0.4512], (ax, d)


def test_dict_probs_still_served():
    c = _client({"dct": {"LOW": 0.9, "HIGH": 0.1}})
    r = c.get("/verdict/dct/detail")
    assert r.status_code == 200, r.text
    assert all(d["probs"] == {"LOW": 0.9, "HIGH": 0.1} for d in r.json()["axes"].values())


def test_unreadable_probs_is_none_not_500():
    c = _client({"bad": ["x", "y"], "num": 0.5, "big": [10 ** 400, 0.1], "nest": [[0.1, 0.2]]})
    for sid in ("bad", "num", "big", "nest"):
        r = c.get(f"/verdict/{sid}/detail")
        assert r.status_code == 200, (sid, r.text)
        assert all(d["probs"] is None for d in r.json()["axes"].values()), (sid, r.json())


def test_null_probs_and_unknown_server():
    c = _client({"nul": None})
    r = c.get("/verdict/nul/detail")
    assert r.status_code == 200, r.text
    assert all(d["probs"] is None for d in r.json()["axes"].values())
    assert c.get("/verdict/nope/detail").status_code == 404
