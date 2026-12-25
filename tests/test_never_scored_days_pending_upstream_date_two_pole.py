"""r11-179: unauth GET /servers/never-scored served days_pending from an upstream date.

mcp_server_registry.first_seen is copied from the source on ingest (a GitHub repo's
created_at, an MCP-registry publish date). The registry's first product-side
observation is 2026-06-24 (min(last_seen) on prod), yet 3,694 never-scored rows carried
an earlier first_seen (mcp_registry 3,688, github 6). The route sorts oldest first, so
those rows filled pages 1..37 with days_pending 184..3085 (ShaftHQ/SHAFT_ENGINE: repo
created 2018-07-15 -> "3085 days pending" for a product that did not exist then).

Pole B (main's never_scored_backlog_api.py): a 2018 first_seen -> days_pending > 3000.
Pole A (this branch): that row -> null (unknown), first_seen still passes through;
a post-epoch row keeps its exact day count; a scored
server stays out of the backlog; the oldest-first order is unchanged.
"""
from __future__ import annotations

import pathlib
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.db import get_session  # noqa: E402
from app.models import Base, McpLlmAxisScore, McpServerRegistry  # noqa: E402

RECENT_DAYS = 40


@pytest.fixture()
def client():
    import never_scored_backlog_api

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    # Shapes copied from prod (2026-12-25).
    s.add(McpServerRegistry(server_id="e8b92426fc14b516", name="ShaftHQ/SHAFT_ENGINE", registry_source="github",
                            url="https://github.com/ShaftHQ/SHAFT_ENGINE", first_seen=datetime(2018, 7, 15, 7, 2, 2)))
    s.add(McpServerRegistry(server_id="91416fda3e78a182c1aeedda46ab5be5", name="io.github.ycjcl868/mcp-server-fear-greed",
                            registry_source="mcp_registry", url="https://example.org/fg",
                            first_seen=datetime(2025, 9, 9, 4, 8, 35)))
    s.add(McpServerRegistry(server_id="recent-1", name="recent", registry_source="npm", url="https://example.org/r",
                            first_seen=now - timedelta(days=RECENT_DAYS, hours=1)))
    s.add(McpServerRegistry(server_id="scored-1", name="scored", registry_source="github", url="https://example.org/s",
                            first_seen=datetime(2017, 1, 1)))
    s.add(McpLlmAxisScore(id=1, server_id="scored-1", axis_name="overall_risk", label="LOW", model_version="v3.4",
                          scored_at=now))
    s.commit()
    s.close()

    app = FastAPI()
    app.include_router(never_scored_backlog_api.router)
    app.dependency_overrides[get_session] = lambda: TS()
    return TestClient(app)


def _rows(client):
    r = client.get("/servers/never-scored?limit=10")
    assert r.status_code == 200
    return {x["server_id"]: x for x in r.json()["servers"]}, [x["server_id"] for x in r.json()["servers"]]


def test_upstream_dated_row_is_unknown_not_years_pending(client):
    rows, _ = _rows(client)
    shaft = rows["e8b92426fc14b516"]
    assert shaft["days_pending"] is None, shaft
    assert shaft["first_seen"].startswith("2018-07-15")


def test_registry_publish_date_before_epoch_is_unknown(client):
    rows, _ = _rows(client)
    assert rows["91416fda3e78a182c1aeedda46ab5be5"]["days_pending"] is None


def test_post_epoch_row_keeps_exact_count_scored_stays_out(client):
    rows, _ = _rows(client)
    assert rows["recent-1"]["days_pending"] == RECENT_DAYS
    assert "scored-1" not in rows


def test_order_unchanged_oldest_first(client):
    _, order = _rows(client)
    assert order == ["e8b92426fc14b516", "91416fda3e78a182c1aeedda46ab5be5", "recent-1"]
