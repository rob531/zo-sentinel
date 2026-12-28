"""risk=CRITICAL prefilter keeps its EXISTS a per-row probe under the report-named OR (r11-340).

r11-272 (#19815) widened the CRITICAL prefilter to `EXISTS(label=CRITICAL) OR server_id IN (reported)`.
Under that OR Postgres cannot pull the EXISTS up into a semi-join and turns it into a HASHED subplan
over every overall_risk=CRITICAL row before the PK-ordered LIMIT can stop. On prod (2026-12-28) that
was 57,349 rows / 52,583 pages per page-1 browse; on a cold cache the q-less risk=CRITICAL browse ran
7.5-8.3s and 503'd against the 8s read budget (AD02 wire check BROKEN at 05:55Z and 06:20Z).
OFFSET 0 fences the sub-select (Postgres never flattens an EXISTS that carries an OFFSET): the same
rows, 3,045 pages.

Pole A (fix): the compiled Postgres SQL of the CRITICAL prefilter carries `OFFSET 0` inside the EXISTS
of the OR, the single-label tiers keep their unfenced EXISTS, and the browse returns the same rows.
Pole B (origin/main 54f0cfb3): no OFFSET in the EXISTS -> RED.
"""
from datetime import datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import Base, McpLlmAxisScore, McpServerRegistry

import trust_gating_override as T
import verdict_breakdown_api as V


def _pg(cond) -> str:
    st = select(McpServerRegistry.server_id).where(cond)
    return str(st.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).upper()


def test_critical_or_branch_fences_exists(monkeypatch):
    monkeypatch.setattr(T, "reported_server_ids", lambda: frozenset({"rep1", "rep2"}))
    sql = _pg(V._published_tier_prefilter("CRITICAL"))
    assert "EXISTS" in sql and " OR " in sql and "IN ('REP1', 'REP2')" in sql
    ex = sql[sql.index("EXISTS"):sql.index(" OR ")]
    assert "OFFSET 0" in ex, "the EXISTS under the reported-id OR must be fenced by OFFSET 0"


def test_no_reported_ids_keeps_unfenced_semijoin(monkeypatch):
    monkeypatch.setattr(T, "reported_server_ids", lambda: frozenset())
    sql = _pg(V._published_tier_prefilter("CRITICAL"))
    assert "EXISTS" in sql and "OFFSET" not in sql and " OR " not in sql


@pytest.mark.parametrize("tier", ["HIGH", "MEDIUM", "LOW"])
def test_single_label_tiers_unchanged(monkeypatch, tier):
    monkeypatch.setattr(T, "reported_server_ids", lambda: frozenset({"rep1"}))
    sql = _pg(V._published_tier_prefilter(tier))
    assert "EXISTS" in sql and "OFFSET" not in sql


def test_fenced_prefilter_selects_the_same_rows(monkeypatch):
    """The fence changes the plan, never the answer: the CRITICAL superset is identical on sqlite."""
    monkeypatch.setattr(T, "reported_server_ids", lambda: frozenset({"rep1"}))
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    rows = [("crit1", "CRITICAL"), ("rep1", "LOW"), ("high1", "HIGH"), ("crit2", "CRITICAL"), ("none1", None)]
    for n, (sid, label) in enumerate(rows, 1):
        db.add(McpServerRegistry(server_id=sid, name=f"server {sid}", registry_source="x",
                                 url=f"https://example.com/{sid}", scan_count=1))
        if label:
            db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name="overall_risk", label=label, label_index=1,
                                   p_top=0.9, model_version="v3.4_test", scored_at=datetime(2026, 12, 1)))
    db.commit()
    got = db.execute(select(McpServerRegistry.server_id).where(V._published_tier_prefilter("CRITICAL"))
                     .order_by(McpServerRegistry.server_id)).scalars().all()
    assert got == ["crit1", "crit2", "rep1"]
