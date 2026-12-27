"""Ask MCPLookup cites what each server's public page shows (r11-235).

ask_corpus_indexer built every corpus doc from the LISTING's own registry row (tier, verdict)
and the axis labels at the single global newest model (latest_global_model_version), and
POST /api/ask cited the listing row's own risk_tier. On prod 2026-12-26 (read-only,
origin/main 57e6c7e0, D:/zo/runs/r11_235/measure.py, 60+60 sampled corpus docs vs
app.public_pages.load_public_view(canonical_of)):
  alias listings: 42/60 tier contradict the page (10 HIGH/CRITICAL cited lower), 52/60 axes;
  plain servers:  0/60 tier, 29/60 axes (another model's labels, or none).

Pole A (fix): an alias cites its canonical's tier and axes; a server cites the axes of its OWN
served model, not the global newest; a hidden held-back pool listing cites no tier and no axes
(and a hidden pool alias of a non-pool canonical is not answered with the canonical's tier);
a hybrid-released pool alias keeps the canonical answer. Pole B (origin/main): RED.
"""
from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import AskCorpusDoc, Base, McpLlmAxisScore, McpServerRegistry, ServerIdentity

import ask_answer_api
import ask_corpus_indexer as idx

CANON, ALIAS, POOL_ALIAS, REL_ALIAS = "canon_gh", "alias_glama", "pool_npm", "rel_npm"
OLDMV, OTHER, NEWMV = "v5_old", "other_gh", "v3.4_new"
HYB = "v6c_x402_hybrid"
PAY = "MCP server for monospay - AI agent payments."
PLAIN = "Weather lookup server for forecasts."


@pytest.fixture
def db(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    monkeypatch.delenv("ASK_LLM", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    for sid, desc, tier in ((CANON, PLAIN, "CRITICAL"), (ALIAS, PLAIN, "LOW"),
                            (POOL_ALIAS, PAY, "HIGH"), (REL_ALIAS, PAY, "MEDIUM"),
                            (OTHER, PLAIN, "HIGH")):
        s.add(McpServerRegistry(server_id=sid, name="weather " + sid, description=desc,
                                registry_source="x", url="https://example.com/" + sid,
                                risk_tier=tier, verdict=tier, scan_count=1))
    n = 0
    def row(sid, ax, lab, mv, day):
        nonlocal n
        n += 1
        s.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=ax, model_version=mv, label=lab,
                              label_index=1, p_top=0.7, escalated=False,
                              scored_at=datetime(2026, 12, day)))
    # CANON is served at v5_old (its newest rows). The GLOBAL newest model is v3.4_new
    # (only OTHER has it), so the old indexer read CANON's axes at v3.4_new -> none.
    row(CANON, "overall_risk", "CRITICAL", OLDMV, 20)
    row(CANON, "auth_strength", "WEAK", OLDMV, 20)
    row(OTHER, "overall_risk", "HIGH", NEWMV, 24)
    row(OTHER, "auth_strength", "STRONG", NEWMV, 24)
    # OTHER also has an older v5 row with a different label: must NOT be read.
    row(OTHER, "auth_strength", "WEAK", OLDMV, 10)
    # The alias listing carries its own stale rows at the global model.
    row(ALIAS, "auth_strength", "STRONG", NEWMV, 1)
    row(REL_ALIAS, "overall_risk", "MEDIUM", HYB, 21)
    for sid, canon in ((CANON, CANON), (ALIAS, CANON), (POOL_ALIAS, CANON),
                       (REL_ALIAS, CANON), (OTHER, OTHER)):
        s.add(ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                             identity_class="merged", canonical_server_id=canon, rule="test"))
    s.commit()
    idx.reindex(s, chunk_size=2)
    yield s
    s.close()


def snip(db, sid):
    return db.get(AskCorpusDoc, sid).snippet


def test_alias_cites_canonical_tier_and_axes(db):
    sn = snip(db, ALIAS)
    assert "tier=CRITICAL" in sn and "tier=LOW" not in sn, sn
    assert "auth_strength=WEAK" in sn and "auth_strength=STRONG" not in sn, sn


def test_server_axes_at_its_own_served_model(db):
    assert "auth_strength=WEAK" in snip(db, CANON), snip(db, CANON)
    so = snip(db, OTHER)
    assert "auth_strength=STRONG" in so and "auth_strength=WEAK" not in so, so


def test_hidden_pool_alias_withheld(db):
    sn = snip(db, POOL_ALIAS)
    assert "tier=HIGH" not in sn and "tier=CRITICAL" not in sn, sn
    assert f"tier={idx.WITHHELD}" in sn and "auth_strength" not in sn, sn


def test_released_pool_alias_keeps_canonical(db):
    assert "tier=CRITICAL" in snip(db, REL_ALIAS), snip(db, REL_ALIAS)


def test_ask_citation_tier_matches_page(db):
    tiers = {c.server_id: c.risk_tier
             for c in ask_answer_api.ask(db, "weather alias_glama", k=5).citations}
    assert tiers.get(ALIAS) == "CRITICAL", tiers
    tiers = {c.server_id: c.risk_tier
             for c in ask_answer_api.ask(db, "weather pool_npm", k=5).citations}
    assert POOL_ALIAS in tiers and tiers[POOL_ALIAS] is None, tiers
    assert ask_answer_api._cited_tier(db, ALIAS) == "CRITICAL"
    assert ask_answer_api._cited_tier(db, POOL_ALIAS) is None
    assert ask_answer_api._cited_tier(db, OTHER) == "HIGH"


def test_reindex_idempotent(db):
    st = idx.reindex(db, chunk_size=3)
    assert st["written"] == 0 and st["unchanged"] == 5, st
