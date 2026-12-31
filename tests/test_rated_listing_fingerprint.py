"""Track rated_listing_fingerprint: the fingerprint of the text the scorer read is stored at scoring
and the page shows THAT one. The rescore tool and the app must agree on the value."""
import importlib.util
import pathlib
import sys
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import public_pages as P
from app import rating_explain as X
from app.models import Base, McpLlmAxisScore, McpServerRegistry

ROOT = pathlib.Path(__file__).resolve().parents[1]
WHEN = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
ARGS = ("demo/server", "github", "https://github.com/demo/server", "Reads your files.")


def _lf():
    spec = importlib.util.spec_from_file_location("listing_fingerprint", ROOT / "tools/rescore/listing_fingerprint.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_rescore_fingerprint_is_the_pages_fingerprint():
    lf = _lf()
    for a in (ARGS, (None, None, None, None), ("ünï", "npm", "https://x/y", "é" * 50)):
        assert lf.listing_sha(*a) == X.listing_fingerprint(*a)


def test_map_round_trips_and_a_missing_or_corrupt_map_is_empty(tmp_path):
    lf = _lf()
    assert lf.read_map(tmp_path) == {}                        # run exported before this existed
    assert lf.write_map(tmp_path, {"s1": ARGS, "s2": (None,) * 4}) == 2
    m = lf.read_map(tmp_path)
    assert m["s1"] == X.listing_fingerprint(*ARGS) and m["s2"] == X.listing_fingerprint("", "", "", "")
    (tmp_path / lf.MAP_NAME).write_bytes(b"not gzip")
    assert lf.read_map(tmp_path) == {}                        # never raises, never guesses


def test_export_and_import_are_wired_to_the_map_and_guard_the_column():
    ph = (ROOT / "tools/rescore/weekly_rescore_lib/phases.py").read_text(encoding="utf-8")
    cp = (ROOT / "tools/rescore/weekly_rescore_lib/complete.py").read_text(encoding="utf-8")
    assert "_lf.write_map(run.dir, detail)" in ph and "listing fingerprints SKIPPED" in ph
    assert "_lf.read_map(run.dir)" in cp and "_lsha.get(sid)" in cp
    assert "column_name='listing_sha256'" in cp and "if _has_lsha:" in cp
    assert "[r[:14] for r in rows]" in cp                      # pre-migration insert drops the extra value


def test_migration_0024_follows_0023_and_only_adds_the_column():
    src = (ROOT / "migrations/versions/0024_axis_listing_sha.py").read_text(encoding="utf-8")
    assert 'down_revision = "0023_twin_source_insert_grant"' in src
    assert "add_column" in src and "nullable=True" in src and "drop_table" not in src
    assert "server_default" not in src and "op.execute" not in src       # no default, no backfill


def _view(**kw):
    v = {"server_id": "abc123", "name": ARGS[0], "url": ARGS[2], "source": ARGS[1], "description": ARGS[3],
         "status": "scored", "tier": "MEDIUM", "evidence": 0.7, "axes": {"overall_risk": "MEDIUM"},
         "scored_at": WHEN, "model_version": "v5", "trusted_cap": False, "held_back": False,
         "listing_sha256": X.listing_fingerprint(*ARGS)}
    v.update(kw)
    return v


def test_page_shows_the_stored_fingerprint_as_the_one_rated():
    old = X.listing_fingerprint("demo/server", "github", ARGS[2], "Older description.")
    line = X.rated_line(_view(listing_sha256_scored=old))
    assert f"when rated: sha256 {old}" in line and "They differ" in line
    assert "do not yet store" not in line
    same = X.rated_line(_view(listing_sha256_scored=X.listing_fingerprint(*ARGS)))
    assert "the same listing" in same and "They differ" not in same


def test_page_without_a_stored_fingerprint_still_says_it_is_today_only():
    line = X.rated_line(_view())
    assert "do not yet store the fingerprint at scoring time" in line and "when rated" not in line
    b = X.bundle(_view(), P.AXIS_TITLES, {}, "https://x.test", "n")
    assert b["listing_sha256_when_rated"] is None


def test_bundle_carries_the_stored_fingerprint_only_when_the_rating_is_shown():
    sha = X.listing_fingerprint(*ARGS)
    assert X.bundle(_view(listing_sha256_scored=sha), P.AXIS_TITLES, {}, "https://x.test", "n"
                    )["listing_sha256_when_rated"] == sha
    hidden = X.bundle(_view(listing_sha256_scored=sha, held_back=True), P.AXIS_TITLES, {}, "https://x.test", "n")
    assert hidden["listing_sha256_when_rated"] is None


@pytest.fixture()
def session(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng, autoflush=False, autocommit=False)()
    s.add(McpServerRegistry(server_id="srv1", name=ARGS[0], registry_source=ARGS[1], url=ARGS[2],
                            description="Now a different description."))
    s.add(McpServerRegistry(server_id="srv2", name="other", registry_source="github",
                            url="https://github.com/demo/other", description="Same."))
    n = 0
    for sid, sha in (("srv1", X.listing_fingerprint(*ARGS)), ("srv2", None)):
        for axis in ("auth_strength", "overall_risk"):
            n += 1
            s.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=axis, label="MEDIUM", p_top=0.8,
                                  model_version="v5_test", scored_at=WHEN.replace(tzinfo=None),
                                  listing_sha256=sha))
    s.commit()
    import verdict_breakdown_api
    monkeypatch.setattr(verdict_breakdown_api, "_latest_model_version", lambda db, sid: "v5_test")
    return s


def test_load_public_view_reads_the_stored_fingerprint(session):
    v1 = P.load_public_view(session, "srv1")
    assert v1["listing_sha256_scored"] == X.listing_fingerprint(*ARGS)
    assert v1["listing_sha256_scored"] != v1["listing_sha256"]        # listing changed since rated
    assert "They differ" in X.rated_line(v1)
    v2 = P.load_public_view(session, "srv2")
    assert v2["listing_sha256_scored"] is None                        # scored before 0024: not recorded
    assert "do not yet store" in X.rated_line(v2)
