"""The gate's brand caution is shown, in the gate's own words, on the page and in the tool answer."""
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import trust_gating_override as T
from app import mcp_endpoint as M
from app import public_pages as P
from app.models import Base, McpLlmAxisScore, McpServerRegistry

FLAGGED = "https://github.com/g00gle/search-mcp"
LABELS = {"overall_risk": "MEDIUM", "auth_strength": "STRONG", "capability_breadth": "NARROW",
          "data_sensitivity": "LOW", "network_egress": "NONE", "maintainer_trust": "UNKNOWN_AUTHOR",
          "exploit_surface": "SMALL"}


@pytest.fixture
def ask(monkeypatch):
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    make = sessionmaker(bind=engine)
    monkeypatch.setattr(P, "_session", make)
    monkeypatch.setattr(P, "LIMITER", P._RateLimiter())
    app = FastAPI()
    app.include_router(P.router)
    client = TestClient(app)

    def _ask(url, name="search"):
        with make() as db:
            db.add(McpServerRegistry(server_id="s1", name=name, registry_source="github", url=url,
                                     description="Reads and writes project notes for a team.", risk_tier="MEDIUM"))
            for n, (axis, label) in enumerate(LABELS.items(), 1):
                db.add(McpLlmAxisScore(id=n, server_id="s1", axis_name=axis, label=label, p_top=0.8,
                                       model_version="v5", scored_at=datetime.now(timezone.utc)))
            db.commit()
        page = client.get("/s/s1")
        assert page.status_code == 200
        r = M.call_tool("get_assessment", {"server_id": "s1"})
        return page.text, r["content"][0]["text"], r["structuredContent"]
    return _ask


def test_flagged_listing_shows_the_gates_words_and_keeps_its_tier(ask):
    gate = T.trust_gate(FLAGGED, "search", LABELS)
    words = gate["display_label"]
    assert gate["masquerade_flag"] and "impersonation" in words
    page, text, data = ask(FLAGGED)
    assert P._esc(words) in page
    assert words in text.split("\n")
    assert data["brand_caution"] == words
    assert data["status"] == "assessed" and data["tier"] == gate["published_overall_risk"] == "MEDIUM"


@pytest.mark.parametrize("url", ["https://github.com/ex/search-mcp", "https://github.com/google/search-mcp"])
def test_ordinary_and_recognised_publishers_show_no_caution(ask, url):
    page, text, data = ask(url)
    assert "impersonation" not in page.lower() and "impersonation" not in text.lower()
    assert "brand_caution" not in data and data["tier"] == "MEDIUM"


def test_listing_under_recalibration_stays_as_it_was(ask):
    page, text, data = ask(FLAGGED, name="x402 search")
    assert data["status"] == "under_recalibration" and data["tier"] is None and "brand_caution" not in data
    assert "impersonation" not in page.lower() and "impersonation" not in text.lower()


def test_a_published_report_speaks_instead(ask, monkeypatch):
    monkeypatch.setitem(T.REPORTED_REPOS, "g00gle/search-mcp", T.STEPSECURITY_MIOU)
    page, _, data = ask(FLAGGED)
    assert data["tier"] == "CRITICAL" and data["report"]["source"] == "StepSecurity"
    assert "brand_caution" not in data and "impersonation" not in page.lower()
