"""r11-176: unauth GET /api/cve/{advisory_id} returned 500 for every real advisory.

vuln_advisories.affected_ranges and .aliases are JSON arrays on all 221,885 prod
rows (osv 215,124 + ghsa 6,761, jsonb_typeof = 'array'), but AdvisoryDetail typed
both as Optional[dict], so response validation raised on every hit. The module's
own self-test seeded dicts, so it never saw the prod shape.

Pole B (main's cve_detail_api.py): the prod-shaped rows -> 500.
Pole A (this branch): 200, the arrays round-trip unchanged, a legacy dict row and
NULL columns still serialize, and a missing id stays 404 (not 500, not 200).
"""
from __future__ import annotations

import pathlib
import sys
from datetime import datetime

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
from app.models import Base, VulnAdvisory, VulnLink  # noqa: E402

PROD_RANGES = [
    {"type": "SEMVER", "events": [{"introduced": "0"}, {"last_affected": "0.6.2"}]},
    {"type": "SEMVER", "events": [{"introduced": "2025.1.14"}, {"fixed": "2025.7.1"}]},
]


@pytest.fixture()
def client():
    import cve_detail_api

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    # Shape copied from prod GHSA-q66q-fx2p-7w4m (24 links) and MAL-2025-75478.
    s.add(VulnAdvisory(id="GHSA-q66q-fx2p-7w4m", feed="ghsa", severity="HIGH", source_url="https://github.com/advisories/x",
                       ecosystem="npm", package="pkg-a", affected_ranges=PROD_RANGES,
                       aliases=["CVE-2025-53109"], published_at=datetime(2025, 7, 1)))
    s.add(VulnAdvisory(id="MAL-2025-75478", feed="osv", severity="UNKNOWN", source_url="https://osv.dev/x",
                       affected_ranges=[{"type": "SEMVER", "events": [{"introduced": "0"}]}],
                       aliases=[]))
    s.add(VulnAdvisory(id="LEGACY-DICT-1", feed="nvd", source_url="https://nvd.nist.gov/x", affected_ranges={"ranges": []},
                       aliases={"aliases": ["X-1"]}))
    s.add(VulnAdvisory(id="NULLS-1", feed="osv", source_url="https://osv.dev/y", affected_ranges=None, aliases=None))
    s.add(VulnLink(advisory_id="GHSA-q66q-fx2p-7w4m", server_id="srv-1",
                   match_basis="package_exact", match_value="pkg-a", match_confidence=1.0))
    s.commit()
    s.close()

    app = FastAPI()
    app.include_router(cve_detail_api.router)

    def _sess():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _sess
    return TestClient(app, raise_server_exceptions=False)


def test_prod_shaped_ghsa_advisory_serves_arrays(client):
    r = client.get("/api/cve/GHSA-q66q-fx2p-7w4m")
    assert r.status_code == 200, r.text
    a = r.json()["advisory"]
    assert a["affected_ranges"] == PROD_RANGES
    assert a["aliases"] == ["CVE-2025-53109"]
    assert [l["server_id"] for l in r.json()["links"]] == ["srv-1"]


def test_prod_shaped_osv_advisory_with_empty_aliases(client):
    r = client.get("/api/cve/MAL-2025-75478")
    assert r.status_code == 200, r.text
    assert r.json()["advisory"]["aliases"] == []
    assert r.json()["links"] == []


def test_legacy_dict_and_null_columns_still_serialize(client):
    r = client.get("/api/cve/LEGACY-DICT-1")
    assert r.status_code == 200, r.text
    assert r.json()["advisory"]["aliases"] == {"aliases": ["X-1"]}
    r = client.get("/api/cve/NULLS-1")
    assert r.status_code == 200, r.text
    assert r.json()["advisory"]["affected_ranges"] is None


def test_missing_advisory_is_404(client):
    r = client.get("/api/cve/NOPE-0")
    assert r.status_code == 404
