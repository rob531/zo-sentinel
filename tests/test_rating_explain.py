"""Server pages explain each axis, name what was rated and offer the evidence; the dispute log is public."""
import hashlib
import json
import re
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import public_pages as P
from app import rating_explain as X
from app.models import Base, McpLlmAxisScore, McpScoreDispute, McpServerRegistry

WHEN = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
SHA = X.listing_fingerprint("demo/server", "github", "https://github.com/demo/server", "Reads your files.")


def _view(**kw):
    v = {"server_id": "abc123", "name": "demo/server", "url": "https://github.com/demo/server",
         "source": "github", "description": "Reads your files.", "status": "scored",
         "tier": "MEDIUM", "evidence": 0.71,
         "axes": {"overall_risk": "MEDIUM", "maintainer_trust": "UNKNOWN_AUTHOR",
                  "auth_strength": "UNKNOWN", "network_egress": "NONE"},
         "scored_at": WHEN, "model_version": "v5", "trusted_cap": False, "held_back": False,
         "listing_sha256": SHA}
    v.update(kw)
    return v


def test_every_axis_row_says_when_it_was_read_and_how_to_fix_it():
    h = P.render_page(_view())
    rows = len(re.findall(r'<td class="v"', h))
    assert rows == 4
    assert len(re.findall(r"Observed on 2026-12-03", h)) >= rows
    assert len(re.findall(r"How to fix:", h)) == rows
    assert "nothing needed for this label" in h          # network_egress NONE
    assert "not security advice" in h


def test_an_axis_we_observed_ourselves_keeps_its_own_date_only():
    own = "Observed on 2026-12-20: the endpoint answered with no sign-in (passive check, no login attempted)"
    h = P.render_page(_view(axes={"auth_strength": "WEAK"}, axis_evidence={"auth_strength": own}))
    assert h.count("Observed on 2026-12-20") == 1 and "Observed on 2026-12-03" not in h


def test_every_axis_label_the_method_publishes_has_a_fix():
    from scoring_axis_criteria_api import AXIS_LABELS
    for axis, labels in AXIS_LABELS.items():
        for label in labels:
            assert X.fix_for(axis, label), (axis, label)
    assert X.fix_for("not_an_axis", "LOW") is None
    assert X.fix_for("auth_strength", "STRONG") == X.NOTHING_NEEDED
    assert X.fix_for("auth_strength", None) == X.fix_for("auth_strength", "UNKNOWN")


def test_fix_text_keeps_to_the_public_page_word_rules():
    text = " ".join(t for by in X._FIXES.values() for t in by.values()).lower() + X.FIX_NOTE.lower()
    for w in ("known_threat", "untrusted", "malicious", "unsafe", "certified", "guaranteed"):
        assert w not in text


def test_fingerprint_is_reproducible_and_moves_with_the_listing():
    raw = json.dumps({"description": "Reads your files.", "name": "demo/server", "source": "github",
                      "url": "https://github.com/demo/server"}, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False)
    assert SHA == hashlib.sha256(raw.encode()).hexdigest()
    assert X.listing_fingerprint("demo/server", "github", "https://github.com/demo/server", "Reads files.") != SHA
    assert X.listing_fingerprint(None, None, None, None) == X.listing_fingerprint("", "", "", "")


def test_page_names_what_was_rated_without_claiming_the_fingerprint_was_scored():
    h = P.render_page(_view())
    assert f"sha256 {SHA}" in h and "as read on 2026-12-03" in h
    assert "Listing fingerprint today" in h and "do not yet store the fingerprint at scoring time" in h
    assert 'href="/evidence/abc123"' in h


def test_pages_with_no_rating_shown_carry_no_fix_fingerprint_or_download():
    for v in (_view(held_back=True), _view(status="unassessed", tier=None, axes={})):
        h = P.render_page(v)
        assert "How to fix" not in h and "sha256" not in h and "/evidence/" not in h


def test_bundle_shows_no_more_than_the_page():
    b = X.bundle(_view(), P.AXIS_TITLES, {"overall_risk": 0.71}, "https://x.test", P.DISCLAIMER)
    assert b["tier"] == "MEDIUM" and b["listing_sha256"] == SHA and b["method"]["model_version"] == "v5"
    assert [a["axis"] for a in b["axes"]] == ["overall_risk", "auth_strength", "network_egress", "maintainer_trust"]
    assert b["axes"][0]["model_certainty"] == 0.71 and b["axes"][0]["observed"].startswith("Observed on 2026-12-03")
    assert all(a["how_to_fix"] for a in b["axes"]) and b["notice"] == P.DISCLAIMER
    held = X.bundle(_view(held_back=True, tier="HIGH"), P.AXIS_TITLES, {}, "https://x.test", P.DISCLAIMER)
    assert held["status"] == "under_recalibration" and held["tier"] is None and held["axes"] == []
    assert held["method"]["model_version"] is None and held["scored_at"] is None
    unrated = X.bundle(_view(status="unrated", tier=None, axes={"auth_strength": "UNKNOWN"}),
                       P.AXIS_TITLES, {}, "https://x.test", P.DISCLAIMER)
    assert unrated["tier"] is None and [a["axis"] for a in unrated["axes"]] == ["auth_strength"]


def test_bundle_does_not_put_the_model_certainty_on_a_label_we_filled_in():
    own = {"auth_strength": "Observed on 2026-12-20: the endpoint answered with no sign-in"}
    b = X.bundle(_view(axis_evidence=own), P.AXIS_TITLES, {"auth_strength": 0.9}, "https://x.test", "n")
    row = next(a for a in b["axes"] if a["axis"] == "auth_strength")
    assert row["model_certainty"] is None and row["observed"] == own["auth_strength"]


# ---------------------------------------------------------------- routes, on an in-memory database
@pytest.fixture()
def db(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = S()
    s.add(McpServerRegistry(server_id="srv1", name="demo/server", registry_source="github",
                            url="https://github.com/demo/server", description="Reads your files."))
    s.add(McpServerRegistry(server_id="pay1", name="x402-weather", registry_source="github",
                            url="https://github.com/demo/pay", description="pay per call"))
    n = 0
    for sid in ("srv1", "pay1"):
        for axis, label in (("overall_risk", "HIGH"), ("auth_strength", "WEAK")):
            n += 1
            s.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=axis, label=label, p_top=0.8,
                                  model_version="v5_test", scored_at=WHEN.replace(tzinfo=None)))
    s.add(McpScoreDispute(id=1, server_id="srv1", submitted_by="user_secret_1", proposed_overall_risk="LOW",
                          reason_category="axis_error", explanation="Wrong.", status="pending"))
    s.add(McpScoreDispute(id=2, server_id="srv1", submitted_by="user_secret_2", proposed_overall_risk="LOW",
                          reason_category="missing_context", explanation="Context.", status="rejected",
                          admin_note="PRIVATE reviewer note", public_reason="The listing still says so.",
                          resolved_at=datetime(2026, 12, 10, 9, 0)))
    s.add(McpScoreDispute(id=3, server_id="srv1", submitted_by="user_secret_3", proposed_overall_risk="LOW",
                          reason_category="axis_error", explanation="Fixed.", status="approved",
                          admin_note="PRIVATE two", resolved_at=datetime(2026, 12, 12, 9, 0)))
    s.commit()
    s.close()
    monkeypatch.setattr(P, "_session", S)
    monkeypatch.setattr(P, "LIMITER", P._RateLimiter())
    return S


def _served_version(monkeypatch):
    import verdict_breakdown_api
    monkeypatch.setattr(verdict_breakdown_api, "_latest_model_version", lambda db, sid: "v5_test")


def test_evidence_route_serves_the_bundle_and_hides_what_the_page_hides(db, monkeypatch):
    _served_version(monkeypatch)
    app = FastAPI()
    app.include_router(P.router)
    c = TestClient(app)
    r = c.get("/evidence/srv1")
    assert r.status_code == 200 and r.headers["x-robots-tag"] == "noindex"
    j = r.json()
    assert j["listing_sha256"] == SHA and j["tier"] == "HIGH" and j["listing"]["description"] == "Reads your files."
    assert {a["axis"] for a in j["axes"]} == {"overall_risk", "auth_strength"}
    page = c.get("/s/srv1").text
    assert f"sha256 {SHA}" in page and "How to fix:" in page
    held = c.get("/evidence/pay1").json()
    assert held["status"] == "under_recalibration" and held["tier"] is None and held["axes"] == []
    assert "WEAK" not in json.dumps(held) and "HIGH" not in json.dumps(held)
    assert c.get("/evidence/nope").status_code == 404
    assert c.get("/evidence/bad id<script>").status_code == 404


def test_dispute_log_is_public_and_carries_no_private_field(db):
    import dispute_detail_api as D
    from app.db import get_session

    def _override():
        s = db()
        try:
            yield s
        finally:
            s.close()
    app = FastAPI()
    app.include_router(D.router)
    app.dependency_overrides[get_session] = _override
    c = TestClient(app)
    r = c.get("/disputes/log")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["decided"] == 2 and j["open"] == 1
    assert [d["id"] for d in j["disputes"]] == [3, 2]                 # newest decision first, open ones left out
    assert j["disputes"][1]["public_reason"] == "The listing still says so."
    assert j["disputes"][0]["public_reason"] is None
    for body in (r.text, c.get("/disputes/2").text):
        assert "PRIVATE" not in body and "user_secret" not in body and "admin_note" not in body
    assert c.get("/disputes/2").json()["public_reason"] == "The listing still says so."
    assert c.get("/disputes/1").json()["status"] == "pending"         # /{id} still answers
    assert c.get("/disputes/log?limit=1&offset=1").json()["disputes"][0]["id"] == 2
    assert c.get("/disputes/log?limit=0").status_code == 422
    assert c.get("/disputes/log?limit=9999").status_code == 422


def test_migration_0020_follows_0019_and_only_adds_the_column():
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / "migrations/versions/0020_dispute_public_reason.py").read_text()
    assert 'down_revision = "0019_auth_observations"' in src
    assert "add_column" in src and "drop_table" not in src and "nullable=True" in src


# ---------------------------------------------------------------- listing changes (migration 0021)
def test_a_listing_seen_changed_after_scoring_marks_the_rating(db, monkeypatch):
    from datetime import timedelta
    from app.models import McpListingHistory
    _served_version(monkeypatch)
    app = FastAPI()
    app.include_router(P.router)
    c = TestClient(app)
    assert "The listing has changed since this was rated" not in c.get("/s/srv1").text
    s = db()
    # Seen BEFORE the score: not a change since rating. Same state as the registry row: not a change.
    s.add(McpListingHistory(server_id="srv1", listing_sha256="b" * 64, changed_fields="description",
                            observed_at=WHEN - timedelta(days=5)))
    s.commit()
    monkeypatch.setattr(P, "LIMITER", P._RateLimiter())
    assert "The listing has changed since this was rated" not in c.get("/s/srv1").text
    s.add(McpListingHistory(server_id="srv1", listing_sha256="c" * 64, changed_fields="url,description",
                            observed_at=WHEN + timedelta(days=9)))
    s.commit()
    page = c.get("/s/srv1").text
    assert "The listing has changed since this was rated: on 2026-12-12 we saw a different link and description" in page
    j = c.get("/evidence/srv1").json()
    assert j["listing_changed_since_rated"] == {"seen_on": "2026-12-12", "fields": ["url", "description"],
                                                "listing_sha256": "c" * 64}
    s.add(McpListingHistory(server_id="srv1", listing_sha256=SHA, changed_fields="description",
                            observed_at=WHEN + timedelta(days=12)))      # changed back to what we hold
    s.commit()
    s.close()
    assert "The listing has changed since this was rated" not in c.get("/s/srv1").text
    assert c.get("/evidence/pay1").json()["listing_changed_since_rated"] is None


def test_listing_change_reads_none_when_the_table_is_missing():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with sessionmaker(bind=eng)() as s:
        assert X.listing_change(s, "srv1", SHA, WHEN) is None


def _importer(names):
    import ast
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / "harvest" / "sprint_import.py").read_text(encoding="utf-8")
    keep = [n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name in names]
    ns = {"hashlib": hashlib, "json": json}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "sprint_import_part", "exec"), ns)
    return ns


def test_importer_fingerprint_is_the_pages_fingerprint():
    ns = _importer({"listing_sha"})
    for args in (("demo/server", "github", "https://github.com/demo/server", "Reads your files."),
                 (None, None, None, None), ("ünï", "npm", "https://x/y", "é" * 50)):
        assert ns["listing_sha"](*args) == X.listing_fingerprint(*args)


def test_importer_reports_only_real_changes():
    ns = _importer({"listing_sha", "changed_listings"})
    stored = {"a": ("n", "github", "https://u", "old words"), "b": ("n", "github", "https://u", "same"),
              "c": ("n", "npm", "https://u", "x"), "d": ("n", "github", "https://u", "kept")}
    got = ns["changed_listings"]([
        ("a", "n", "github", "https://u", "new words", "sprint_gh"),
        ("a", "n", "github", "https://u", "new words", "sprint_gh"),       # the same state twice
        ("b", "n", "github", "https://u", "same", "sprint_gh"),            # unchanged
        ("c", "n", "github", "https://u", "y", "sprint_gh"),               # another source's row
        ("d", "n", "github", "https://u2", "", "sprint_gh"),               # link moved, description not fetched
        ("e", "n", "github", "https://u", "new", "sprint_gh"),             # not in prod
    ], stored)
    assert [(r[0], r[6]) for r in got] == [("a", "description"), ("d", "url")]
    assert got[0][1] == X.listing_fingerprint("n", "github", "https://u", "new words")
    assert got[1][5] == "kept" and got[1][1] == X.listing_fingerprint("n", "github", "https://u2", "kept")


def test_migration_0021_follows_0020_and_only_creates_its_table():
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / "migrations/versions/0021_listing_history.py").read_text()
    assert 'down_revision = "0020_dispute_public_reason"' in src
    assert src.count("create_table") == 1 and "mcp_server_registry" not in src.split("def upgrade")[1]
