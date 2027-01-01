"""GET /api/incident/{id}: readings between the compared dates, and advisories of every listing of the server."""
import itertools

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import (Base, McpHandshakeReading, McpServerRegistry, McpToolListSnapshot, ServerIdentity,
                        VulnAdvisory, VulnLink)
from services.active.incident_snapshot_api.router import router

_ids = itertools.count(1)
NONE_BETWEEN = ("The tool list was compared with the most recent earlier recorded snapshot; "
                "no intervening observation is available.")


@pytest.fixture
def api(monkeypatch):
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = lambda: db
    client = TestClient(app)

    def get(sid, at, *rows):
        db.add_all(rows)
        db.commit()
        r = client.get(f"/api/incident/{sid}", params={"at": at})
        assert r.status_code == 200, r.text
        return r.json()

    yield get
    db.close()
    engine.dispose()


def snaps():
    return [McpToolListSnapshot(id=next(_ids), server_id="s", read_date=d, tool_name=t, source="mcpsec_x")
            for d in ("2026-12-01", "2026-12-10") for t in ("a", "b")]


def shake(day, status=200, count=None):
    return McpHandshakeReading(id=next(_ids), server_id="s", read_date=day, init_status=200,
                               tools_status=status, tool_count=count)


def test_an_empty_reading_between_the_dates_is_named(api):
    c = api("s", "2026-12-10", *snaps(), shake("2026-12-01", count=2), shake("2026-12-05", count=0),
            shake("2026-12-10", count=2))["changes"]
    assert "no intervening observation" not in c["finding"], c
    assert "zero tools on 2026-12-05" in c["finding"], c
    assert [(o["read_date"], o["tools_status"], o["tool_count"]) for o in c["intervening_observations"]] == [
        ("2026-12-05", 200, 0)]
    assert c["status"] == "COMPARED" and c["unchanged_count"] == 2


def test_an_unread_tool_list_between_the_dates_is_not_called_empty(api):
    c = api("s", "2026-12-10", *snaps(), shake("2026-12-05", status=401))["changes"]
    assert "no intervening observation" not in c["finding"] and "zero tools" not in c["finding"], c
    assert [o["read_date"] for o in c["intervening_observations"]] == ["2026-12-05"]


def test_without_a_reading_between_the_dates_the_sentence_stays(api):
    c = api("s", "2026-12-10", *snaps(), shake("2026-12-01", count=2), shake("2026-12-10", count=2),
            shake("2026-12-12", count=0))["changes"]
    assert c["finding"] == NONE_BETWEEN and c["intervening_observations"] == [], c


def reg(sid, description="file tools"):
    return McpServerRegistry(server_id=sid, name=sid, description=description, url=f"https://{sid}.example.com/mcp")


def alias(sid, canon):
    return ServerIdentity(server_id=sid, canonical_server_id=canon, identity_class="merged",
                          identity_key=canon, base_key=canon, rule="test")


def link(sid, confidence=1.0):
    return VulnLink(id=next(_ids), advisory_id="ADV-1", server_id=sid, match_basis="package_exact",
                    match_confidence=confidence, match_value="pkg-" + sid)


def listings(description="file tools"):
    return [reg("canon"), reg("dup", description), reg("solo"), alias("canon", "canon"), alias("dup", "canon"),
            VulnAdvisory(id="ADV-1", feed="osv", source_url="https://example.invalid/a/1", severity="CRITICAL")]


def reports(api, sid, *rows):
    return api(sid, "2026-01-02", *rows)["public_reports"]


def test_every_listing_of_a_server_shows_the_linked_advisory(api):
    first = reports(api, "canon", *listings(), link("dup"))
    for p in (first, reports(api, "dup")):
        assert p["status"] == "RECORDED", p
        assert [(i["advisory_id"], i["linked_server_id"]) for i in p["items"]] == [("ADV-1", "dup")], p
    assert reports(api, "solo")["items"] == []


def test_an_advisory_linked_to_two_listings_is_shown_once(api):
    p = reports(api, "canon", *listings(), link("canon", 0.5), link("dup"))
    (item,) = p["items"]
    assert (item["linked_server_id"], item["match_value"]) == ("dup", "pkg-dup"), item
    assert item["also_linked_server_ids"] == ["canon"]


def test_identity_resolution_off_reads_the_listing_only(api, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    assert reports(api, "canon", *listings(), link("dup"))["items"] == []
    assert len(reports(api, "dup")["items"]) == 1


def test_a_held_back_alias_answers_as_itself(api):
    assert reports(api, "dup", *listings("agentic payments"), link("canon"))["items"] == []
    assert len(reports(api, "canon")["items"]) == 1
