"""otx_threat_refs.refresh must RE-CONFIRM refs it sees again (r11-119).

fetched_at is read as "last time OTX returned this pulse for this indicator"
by threat_intel_summary_api (as-of) and threat_intel_indicator_rollup_report
(30-day staleness). The writer stamped it only on INSERT, so a fresh,
successful run left every known ref looking months stale. Hermetic: sqlite
in-memory, injected fetch seam, no network.
"""
import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

os.environ.setdefault("DATABASE_URL", "sqlite://")

from app.db import Base                                   # noqa: E402
from app.models import (McpServerRegistry, ThreatIntelRef,  # noqa: E402
                        VulnAdvisory, VulnLink)
import otx_threat_refs                                    # noqa: E402

OLD = datetime(2026, 7, 4, 0, 28)


@pytest.fixture()
def db():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    os.environ["ZO_VULN_OTX_ENABLED"] = "1"
    s.add(McpServerRegistry(server_id="s1", url="https://github.com/o/r"))
    s.add(VulnAdvisory(id="GHSA-1", feed="osv", ecosystem="npm", package="p",
                       aliases=["CVE-2026-1"],
                       source_url="https://osv.dev/vulnerability/GHSA-1"))
    s.add(VulnLink(advisory_id="GHSA-1", server_id="s1", match_basis="repo_exact",
                   match_value="repo:github.com/o/r", match_confidence=1.0))
    for pid in ("p1", "p_gone"):
        s.add(ThreatIntelRef(indicator_type="cve", indicator_value="CVE-2026-1",
                             pulse_id=pid, pulse_name=pid, is_aggregator=False,
                             source="otx", source_url=otx_threat_refs.OTX_PULSE_URL + pid,
                             fetched_at=OLD))
    s.commit()
    yield s
    s.close()
    os.environ.pop("ZO_VULN_OTX_ENABLED", None)


def _general(pids):
    return {"pulse_info": {"count": len(pids),
                           "pulses": [{"id": p, "name": p, "indicator_count": 3}
                                      for p in pids]}}


def _refs(db):
    db.expire_all()
    return {r.pulse_id: r for r in db.execute(select(ThreatIntelRef)).scalars()}


def _naive(dt):
    return dt.replace(tzinfo=None) if dt.tzinfo else dt


def test_successful_refetch_reconfirms_known_ref(db):
    before = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=5)
    stats = otx_threat_refs.refresh(
        db, lambda t, v: _general(["p1"]) if t == "cve" else _general([]),
        do_domains=False)
    refs = _refs(db)
    assert stats["refs_created"] == 0
    assert stats["refs_reconfirmed"] == 1
    assert _naive(refs["p1"].fetched_at) >= before          # moved to this run


def test_ref_otx_no_longer_lists_keeps_old_stamp(db):
    otx_threat_refs.refresh(db, lambda t, v: _general(["p1"]), do_domains=False)
    assert _naive(_refs(db)["p_gone"].fetched_at) == OLD     # ages honestly


def test_failed_fetch_confirms_nothing(db):
    stats = otx_threat_refs.refresh(db, lambda t, v: None, do_domains=False)
    refs = _refs(db)
    assert stats["errors"] == 1 and stats["refs_reconfirmed"] == 0
    assert _naive(refs["p1"].fetched_at) == OLD
    assert _naive(refs["p_gone"].fetched_at) == OLD


def test_new_and_duplicate_pulses_counted_once(db):
    stats = otx_threat_refs.refresh(
        db, lambda t, v: _general(["p1", "p1", "p_new", "p_new"]), do_domains=False)
    refs = _refs(db)
    assert stats["refs_created"] == 1 and stats["refs_reconfirmed"] == 1
    assert len([r for r in refs.values() if r.pulse_id == "p_new"]) == 1


def test_summary_as_of_moves_after_reconfirm(db):
    from sqlalchemy import func
    otx_threat_refs.refresh(db, lambda t, v: _general(["p1"]), do_domains=False)
    db.expire_all()
    newest = db.execute(select(func.max(ThreatIntelRef.fetched_at))).scalar()
    assert _naive(newest) > OLD


def test_api_refresh_without_key_refuses_not_500(db, monkeypatch):
    from fastapi import HTTPException
    monkeypatch.delenv("OTX_API_KEY", raising=False)
    monkeypatch.setattr(otx_threat_refs.RealOtxFetcher, "_vault",
                        staticmethod(lambda: None))
    with pytest.raises(HTTPException) as ei:
        otx_threat_refs.api_refresh(limit=1, force=False, db=db, principal=None)
    assert ei.value.status_code == 503
    assert _naive(_refs(db)["p1"].fetched_at) == OLD
