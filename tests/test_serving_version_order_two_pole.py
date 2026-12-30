"""Two-pole test: a fixed model-version order decides which version is served (rating judge ruling,
zo-fleet-tools PR 1560, 2026-12-30).

The incident: the served version is the allowlisted one with the NEWEST scored_at, so the weekly v3.0
rescore, which stamps its rows with the import time, moved 7,050 listings back from their v3.4 / v5
rating to the v3.0 one on 2026-12-29.

Pole A (order ON): listing "back" holds an old v5 row and a FRESH v3.0 row and is still served v5, on
the site's reference read, on the batched read and in the registry planner's SQL.
Pole B (order OFF, the default): the same listing is served v3.0, the behaviour before this change, and
the planner's SQL is byte for byte what it was.
The weekly job's own guard: a listing that holds a newer version's score is dropped from its cohort.
"""
import importlib.util
import os
from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import risk_tier_by_source_report_api as RT
import serving_version_order as SVO
import verdict_breakdown_api as V
from app.db import Base
from app import models as Mo

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    "rescore_tier_backfill_order", os.path.join(_ROOT, "tools", "rescore", "apply_risk_tier_backfill.py"))
B = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(B)

V30, V34, V5 = "v3.0_40974559", "v3.4_4971edc314ed", "v5_lifecycle_20261024"
ORDER = f"{V5}, {V34}, {V30}"
# (server_id, model_version, day of December 2026)
SCORES = [("back", V5, 1), ("back", V30, 29),          # old v5, fresh v3.0 stamp: the incident
          ("only30", V30, 29),                         # holds nothing better: v3.0 either way
          ("fwd", V30, 1), ("fwd", V34, 20),           # newest is also the best: unchanged either way
          ("odd", "v9_unlisted", 29), ("odd", V34, 2)]  # a version the order does not name ranks last


@pytest.fixture()
def db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng)
    with S() as s:
        for i, (sid, mv, day) in enumerate(SCORES, 1):
            s.add(Mo.McpLlmAxisScore(id=i, server_id=sid, axis_name="overall_risk", label="HIGH",
                                     model_version=mv, scored_at=datetime(2026, 12, day)))
        s.commit()
        yield s


IDS = ["back", "only30", "fwd", "odd", "none"]


def test_pole_b_order_off_is_the_old_newest_pick(db, monkeypatch):
    monkeypatch.delenv("SERVING_MODEL_VERSION_ORDER", raising=False)
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    want = {"back": V30, "only30": V30, "fwd": V34, "odd": "v9_unlisted", "none": None}
    assert {i: V._latest_model_version(db, i) for i in IDS} == want
    assert RT.served_versions(db, IDS) == want


def test_pole_a_order_on_a_fresh_stamp_cannot_move_a_listing_back(db, monkeypatch):
    monkeypatch.setenv("SERVING_MODEL_VERSION_ORDER", ORDER)
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    want = {"back": V5, "only30": V30, "fwd": V34, "odd": V34, "none": None}
    assert {i: V._latest_model_version(db, i) for i in IDS} == want
    assert RT.served_versions(db, IDS) == want            # the batched read agrees with the reference


def test_order_composes_with_the_allowlist(db, monkeypatch):
    monkeypatch.setenv("SERVING_MODEL_VERSION_ORDER", ORDER)
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", f"{V30} {V34}")     # v5 may not be served
    assert V._latest_model_version(db, "back") == V30
    assert RT.served_versions(db, ["back"]) == {"back": V30}


def test_planner_sql_is_unchanged_when_off_and_ranks_first_when_on(monkeypatch, tmp_path):
    monkeypatch.delenv("SERVING_MODEL_VERSION_ORDER", raising=False)
    monkeypatch.setattr(B, "ORDER_FILE", tmp_path / "missing.txt")
    assert B._version_order() is None and B._rank_sql() == ("", [])
    off = B._SELECT.format(where="TRUE", mv_filter="", rank="")
    assert "ORDER BY s.server_id, s.scored_at DESC NULLS LAST, s.model_version DESC)" in off
    f = tmp_path / "o.txt"
    f.write_text(f"# best first\n{V5}\n{V34}  # note\n\n{V30}\n", encoding="utf-8")
    monkeypatch.setattr(B, "ORDER_FILE", f)
    assert B._version_order() == [V5, V34, V30]
    frag, params = B._rank_sql()
    on = B._SELECT.format(where="TRUE", mv_filter="", rank=frag)
    assert ("ORDER BY s.server_id, CASE s.model_version WHEN %s THEN 0 WHEN %s THEN 1 WHEN %s THEN 2 "
            "ELSE 3 END, s.scored_at DESC NULLS LAST") in on
    assert params == [V5, V34, V30]
    monkeypatch.setenv("SERVING_MODEL_VERSION_ORDER", V30)                 # env wins over the file
    assert B._version_order() == [V30]


def test_checked_in_order_file_ships_off():
    # Switching the order on changes what is served; that is the rating judge's call after a clean dry run.
    assert B.ORDER_FILE.is_file()
    lines = [ln.split("#", 1)[0].strip() for ln in B.ORDER_FILE.read_text(encoding="utf-8").splitlines()]
    assert SVO.parse_order(" ".join(lines)) is None


def test_weekly_job_drops_listings_that_hold_a_newer_version():
    src = open(os.path.join(_ROOT, "tools", "rescore", "weekly_rescore_lib", "preflight.py"), encoding="utf-8").read()
    ns = {"MODEL_VERSION": V30, "os": os}
    start = src.index("VERSIONS_NEWEST_FIRST = ")
    end = src.index("# Per-cohort trust audit")
    exec(src[start:end], ns)                                               # the guard's own code, as shipped
    assert ns["newer_versions"](V30) == ["v6c_x402_hybrid", V5, V34]
    assert ns["newer_versions"](V34) == ["v6c_x402_hybrid", V5]
    assert ns["newer_versions"]("v6c_x402_hybrid") == [] and ns["newer_versions"]("v9_unlisted") == []

    class Cur:
        def __init__(self, held): self.held, self.rows = held, []
        def execute(self, sql, params): self.rows = [(s,) for s in self.held.get(params[0], [])]
        def fetchall(self): return self.rows
        def close(self): pass

    class Conn:
        held = {V5: ["a"], V34: ["b"], V30: ["c"]}
        def cursor(self): return Cur(self.held)

    holders = ns["holders_of_newer"](Conn(), V30)
    assert holders == {"a", "b"}                                           # "c" holds only this job's version
    kept, dropped = ns["drop_newer_holders"]([("a", 1), ("b", 2), ("c", 3), ("d", 4)], holders)
    assert [r[0] for r in kept] == ["c", "d"] and dropped == 2
    phases = open(os.path.join(_ROOT, "tools", "rescore", "weekly_rescore_lib", "phases.py"), encoding="utf-8").read()
    guard, cap = phases.index("holders_of_newer(conn)"), phases.index("snap_refresh_to_cohort(")
    assert guard < cap                                                     # dropped BEFORE the cohort is cut
    assert phases.count("drop_newer_holders(") == 2                        # both halves


def test_weekly_guard_off_switch(monkeypatch):
    src = open(os.path.join(_ROOT, "tools", "rescore", "weekly_rescore_lib", "preflight.py"), encoding="utf-8").read()
    ns = {"MODEL_VERSION": V30, "os": os}
    exec(src[src.index("VERSIONS_NEWEST_FIRST = "):src.index("# Per-cohort trust audit")], ns)
    monkeypatch.delenv("RESCORE_SKIP_NEWER", raising=False)
    assert ns["skip_newer_on"]() is True                                   # ON unless switched off
    monkeypatch.setenv("RESCORE_SKIP_NEWER", "0")
    assert ns["skip_newer_on"]() is False


def test_order_module_ships_in_the_image():
    df = open(os.path.join(_ROOT, "Dockerfile"), encoding="utf-8").read()
    assert "COPY serving_version_order.py /srv/" in df
