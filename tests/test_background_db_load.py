"""Background work must not hold the database's CPU (2026-12-22: the burst credit ran out).

Each test fails on the code as it was that day.
"""
import time
from datetime import datetime

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import public_pages as P
from app.models import AskCorpusDoc, Base


def _snapshots():
    import perspective_query_api
    import registry_freshness_api
    import registry_source_freshness_report_api
    import scoring_freshness_surface
    import server_axis_score_distribution_api
    return [perspective_query_api._PERSPECTIVE_AGG, scoring_freshness_surface._snapshot,
            registry_freshness_api._snapshot, registry_source_freshness_report_api._snapshot,
            server_axis_score_distribution_api._snapshot]


def test_heavy_snapshots_are_not_rebuilt_every_half_hour():
    for s in _snapshots():
        assert s.refresh_interval_seconds >= 6 * 3600, s.surface
        # one late refresh must not make the page call itself stale
        assert s.ttl_seconds > 2 * s.refresh_interval_seconds, s.surface


def test_failed_snapshot_backs_off_and_recovers():
    s = _snapshots()[0]
    waits, failures = [], 0
    for _ in range(8):
        w, failures = s._next_wait(False, True, failures)
        waits.append(w)
    assert waits[0] == 60 and waits == sorted(waits) and waits[-1] == 1800
    assert s._next_wait(True, False, failures) == (s.refresh_interval_seconds, 0)


class _Timeout(Exception):
    class orig:
        sqlstate = "57014"


class _SlowDb:
    bind = None

    def __init__(self):
        self.scans = 0

    def begin_nested(self):
        import contextlib
        return contextlib.nullcontext()

    def execute(self, stmt, params=None):
        if "mcp_server_registry" in str(stmt):
            self.scans += 1
            raise _Timeout("canceling statement due to statement timeout")


def test_sitemap_timeout_does_not_start_a_second_scan():
    db = _SlowDb()
    with pytest.raises(_Timeout):
        P.sitemap_shards(db)
    assert db.scans == 1


def test_failed_sitemap_build_waits_before_the_next(monkeypatch):
    import contextlib
    db = _SlowDb()
    monkeypatch.setattr(P, "_session", lambda: contextlib.nullcontext(db))
    monkeypatch.setattr(P, "_SITEMAP", {"at": 0.0, "shards": None, "busy": False})

    def visit():
        P.sitemap_shard("a")
        for _ in range(200):
            if not P._SITEMAP["busy"]:
                return
            time.sleep(0.01)
    visit()
    first = db.scans
    for _ in range(5):
        visit()
    assert first >= 1 and db.scans == first
    P._SITEMAP["retry_at"] = time.monotonic() - 1  # the wait is over
    visit()
    assert db.scans == first + 1


def test_corpus_health_never_loads_the_table(monkeypatch):
    from services.active.ask_corpus_health import router as H
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    with sessionmaker(bind=eng)() as s:
        s.add_all(AskCorpusDoc(server_id=f"s{i}", snippet="x", terms={"name": ["alpha", f"t{i}"]},
                               content_hash=("same0000" if i < 3 else f"{i:08d}") + "ff",
                               indexed_at=datetime(2026, 12, 1)) for i in range(1200))
        s.commit()
        sql = []
        event.listen(eng, "before_cursor_execute", lambda c, cur, q, *a: sql.append(q))
        monkeypatch.setattr(H, "_CACHE", {"at": 0.0, "value": None})
        out = H.get_health(s)
        ran = len(sql)
        assert H.get_health(s) is out and len(sql) == ran  # second call: no database work
    assert out.size == 1200 and out.last_indexed_at.startswith("2026-12-01")
    assert out.hash_distribution["same0000"] == 3 and len(out.hash_distribution) <= 100
    assert out.term_distribution["alpha"] == 500 and len(out.term_distribution) <= 100
    for q in sql:
        assert "LIMIT" in q or "count(*)" in q.split("FROM")[0], q
