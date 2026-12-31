"""rating_change_log_api: serves score_change_events as a per-day hash chain;
altering one entry breaks the chain."""
from __future__ import annotations

import copy
import os
import sys
import unittest
from datetime import datetime

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.db import get_session  # noqa: E402
from services.active.rating_change_log_api.logic import verify_entries  # noqa: E402
from services.active.rating_change_log_api.router import router  # noqa: E402

DDL = """CREATE TABLE score_change_events (
 id INTEGER PRIMARY KEY AUTOINCREMENT, server_id VARCHAR(128) NOT NULL,
 axis_name VARCHAR(64) NOT NULL, model_version VARCHAR(64) NOT NULL, run_id VARCHAR(64),
 prev_label VARCHAR(64), prev_label_index INTEGER, prev_p_top FLOAT, prev_scored_at DATETIME,
 new_label VARCHAR(64), new_label_index INTEGER, new_p_top FLOAT, event_ts DATETIME)"""


class RatingChangeLogTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
        with engine.begin() as c:
            c.execute(text(DDL))
            rows = [
                ("a", "safety", "LOW", "HIGH", datetime(2026, 12, 30, 1)),
                ("b", "safety", "MEDIUM", "LOW", datetime(2026, 12, 30, 2)),
                ("a", "auth", "LOW", "MEDIUM", datetime(2026, 12, 30, 3)),
                ("c", "safety", "LOW", "HIGH", datetime(2026, 12, 31, 1)),
            ]
            for s, ax, p, n, ts in rows:
                c.execute(text(
                    "INSERT INTO score_change_events (server_id, axis_name, model_version, run_id,"
                    " prev_label, new_label, prev_p_top, new_p_top, event_ts) VALUES "
                    "(:s,:ax,'v1','SECRET-RUN',:p,:n,0.123,0.987,:ts)"),
                    {"s": s, "ax": ax, "p": p, "n": n, "ts": ts})
        self.Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        app = FastAPI()
        app.include_router(router, prefix="/api")

        def _s():
            s = self.Session()
            try:
                yield s
            finally:
                s.close()
        app.dependency_overrides[get_session] = _s
        self.client = TestClient(app)

    def day(self, d="2026-12-30", **q):
        r = self.client.get(f"/api/rating-changes/log/{d}", params=q)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_chain_verifies_and_is_stable(self):
        body = self.day()
        self.assertEqual(body["status"], "FOUND")
        self.assertEqual(body["record_count"], 3)
        res = verify_entries(body["genesis_seed"], body["entries"])
        self.assertTrue(res["ok"])
        self.assertEqual(res["head"], body["chain_head"])
        self.assertEqual(self.day()["chain_head"], body["chain_head"])

    def test_altering_one_entry_breaks_the_chain(self):
        body = self.day()
        seed = body["genesis_seed"]
        for i in range(3):
            bad = copy.deepcopy(body["entries"])
            bad[i]["new_label"] = "ALTERED"  # rewrite history
            res = verify_entries(seed, bad)
            self.assertFalse(res["ok"])
            self.assertEqual(res["broken_at"], i + 1)
        dropped = copy.deepcopy(body["entries"])
        del dropped[1]  # deleting an entry also breaks it
        self.assertFalse(verify_entries(seed, dropped)["ok"])

    def test_db_alteration_changes_head(self):
        before = self.day()["chain_head"]
        s = self.Session()
        s.execute(text("UPDATE score_change_events SET new_label='ALTERED' WHERE id=2"))
        s.commit()
        s.close()
        self.assertNotEqual(self.day()["chain_head"], before)

    def test_private_fields_not_published(self):
        raw = self.client.get("/api/rating-changes/log/2026-12-30").text
        for secret in ("SECRET-RUN", "run_id", "p_top", "0.987", "scored_at"):
            self.assertNotIn(secret, raw)

    def test_empty_day_is_unknown_not_clean(self):
        body = self.day("2026-01-01")
        self.assertEqual(body["status"], "UNKNOWN")
        self.assertIsNone(body["record_count"])

    def test_paging_and_server_scope(self):
        p1 = self.day(limit=2)
        self.assertEqual(p1["returned"], 2)
        p2 = self.day(after_position=p1["next_after_position"])
        self.assertEqual([e["position"] for e in p1["entries"] + p2["entries"]], [1, 2, 3])
        self.assertIsNone(p2["next_after_position"])
        self.assertEqual(p2["chain_head"], p1["chain_head"])
        scoped = self.day(server_id="a")
        self.assertEqual(scoped["record_count"], 2)
        self.assertNotEqual(scoped["chain_head"], p1["chain_head"])
        self.assertTrue(verify_entries(scoped["genesis_seed"], scoped["entries"])["ok"])

    def test_bad_day_and_index(self):
        self.assertEqual(self.client.get("/api/rating-changes/log/nope").status_code, 422)
        idx = self.client.get("/api/rating-changes/log").json()
        self.assertEqual(idx["latest_date"], "2026-12-31")


if __name__ == "__main__":
    unittest.main()
