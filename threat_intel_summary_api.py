"""threat_intel_summary_api.py -- Aggregated threat intelligence per server.

Reads from three threat tables:
  - threat_intel_refs: pulse count + sources (matched by indicator_value vs registry URL/name)
  - vuln_links JOIN vuln_advisories: advisories by severity
  - vuln_links: direct linkage count

Output: {server_id, threat_refs, vuln_advisories, overall_threat_level, fetched_at,
         served_at, feeds}

r11-118 (2026-12-24): `fetched_at` used to be datetime.now() -- the moment the response
was built -- so every call claimed the evidence was fetched just now. On prod the OTX
references were last fetched 2026-07-04, and a 0-ref / 0-advisory answer read as a fresh
"none". `fetched_at` is now the as-of time of the evidence: the OLDER of the two feeds'
newest fetch (the summary is no fresher than its stalest input), and null when either
feed has never been fetched (control a: no evidence time is unknown, never "now").
`served_at` carries the response time; `feeds` gives each feed's newest fetch. The
threat level is computed exactly as before.
"""
from __future__ import annotations

import threading
import time
import weakref
from datetime import datetime, timezone
from typing import Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.identity import identity_ids
from app.models import McpServerRegistry, ThreatIntelRef, VulnLink, VulnAdvisory

router = APIRouter(prefix="/servers", tags=["threat-intel"])


class ThreatRefs(BaseModel):
    total_refs: int
    pulses: int
    sources: list[str]


class VulnAdvisoriesSummary(BaseModel):
    total: int
    by_severity: Dict[Literal["CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"], int]
    osv_count: int


class FeedAsOf(BaseModel):
    last_fetched_at: Optional[str] = None


class Feeds(BaseModel):
    threat_intel_refs: FeedAsOf
    vuln_advisories: FeedAsOf


class ThreatIntelSummary(BaseModel):
    server_id: str
    threat_refs: ThreatRefs
    vuln_advisories: VulnAdvisoriesSummary
    overall_threat_level: Literal["none", "low", "medium", "high", "critical"]
    fetched_at: Optional[str] = None
    served_at: str
    feeds: Feeds


THREAT_LEVEL_ORDER = ("none", "low", "medium", "high", "critical")

# The feeds' newest fetch moves only when an ingestor runs, so one MAX per table every
# few minutes is enough on an unauthenticated route (shared-cpu prod, r11-74).
_FEED_TTL_SECONDS = 300.0
_FEED_CACHE: dict = {"bind": None, "at": None, "value": None}
_FEED_LOCK = threading.Lock()      # guards _FEED_CACHE reads/writes (never held over a query)
_REFRESH_LOCK = threading.Lock()   # single-flight: one MAX pair at a time, not one per caller


def _iso(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return v.astimezone(timezone.utc).isoformat()
    return None  # an unparseable driver value is unknown, not a time


def _cached(bind) -> Optional[Dict[str, Optional[str]]]:
    with _FEED_LOCK:
        ref = _FEED_CACHE["bind"]
        if (ref is not None and ref() is bind and _FEED_CACHE["value"] is not None
                and time.monotonic() - _FEED_CACHE["at"] < _FEED_TTL_SECONDS):
            return dict(_FEED_CACHE["value"])
    return None


def _feed_as_of(db: Session) -> Dict[str, Optional[str]]:
    # Keyed on the engine itself (a weakref, not id(): a freed engine's id can be reused),
    # so one database's feed times never answer for another.
    bind = db.get_bind()
    hit = _cached(bind)
    if hit is not None:
        return hit
    with _REFRESH_LOCK:
        hit = _cached(bind)  # another caller refreshed while we waited
        if hit is not None:
            return hit
        value = {
            "threat_intel_refs": _iso(db.execute(select(func.max(ThreatIntelRef.fetched_at))).scalar()),
            "vuln_advisories": _iso(db.execute(select(func.max(VulnAdvisory.fetched_at))).scalar()),
        }
        with _FEED_LOCK:
            # Stamped when the read finished; refreshes are serialized, so an older read
            # can never land after a newer one.
            _FEED_CACHE.update(bind=weakref.ref(bind), at=time.monotonic(), value=value)
        return dict(value)


def _evidence_as_of(feeds: Dict[str, Optional[str]]) -> Optional[str]:
    vals = list(feeds.values())
    if not vals or any(v is None for v in vals):
        return None
    return min(vals, key=lambda s: datetime.fromisoformat(s))


def _compute_overall_threat(sev_counts: dict, total_refs: int) -> str:
    """Derive overall threat level from advisory severity counts + pulse refs."""
    if total_refs == 0 and sev_counts.get("CRITICAL", 0) == 0 and sev_counts.get("HIGH", 0) == 0 \
            and sev_counts.get("MEDIUM", 0) == 0 and sev_counts.get("LOW", 0) == 0 \
            and sev_counts.get("UNKNOWN", 0) == 0:
        return "none"
    if sev_counts.get("CRITICAL", 0) > 0:
        return "critical"
    if sev_counts.get("HIGH", 0) > 0:
        return "high"
    if sev_counts.get("MEDIUM", 0) > 0:
        return "medium"
    if sev_counts.get("LOW", 0) > 0:
        return "low"
    if total_refs > 0:
        return "low"
    return "none"


@router.get("/{server_id}/threat-intel-summary", response_model=ThreatIntelSummary)
def threat_intel_summary(server_id: str, db: Session = Depends(get_session)) -> ThreatIntelSummary:
    """Aggregated threat intelligence for a server across all three threat tables.

    Links and names are per listing, so every listing of the server is read (identity_ids)."""
    reg = db.get(McpServerRegistry, server_id)
    if reg is None:
        raise HTTPException(status_code=404, detail=f"Server {server_id!r} not found")
    ids = identity_ids(db, server_id)
    listings = [reg] if len(ids) == 1 else db.execute(
        select(McpServerRegistry).where(McpServerRegistry.server_id.in_(ids))).scalars().all()

    # ---- threat_intel_refs: match by indicator_value against registry URL + name ----
    indicators: list[str] = []
    for listing in listings:
        if listing.url:
            indicators.append(listing.url)
            domain = listing.url.split("://", 1)[-1].rstrip("/")
            if domain:
                indicators.append(domain)
                parts = domain.split("/")
                if parts:
                    indicators.append(parts[0])
        if listing.name:
            indicators.append(listing.name)

    # Build query: always filter on indicator_value.in_() — empty list returns no rows
    threat_refs_query = db.execute(
        select(ThreatIntelRef).where(ThreatIntelRef.indicator_value.in_(indicators))
    ).scalars().all() if indicators else []

    total_refs = len(threat_refs_query)
    pulse_ids = set(r.pulse_id for r in threat_refs_query if r.pulse_id)
    pulses = len(pulse_ids)
    sources = sorted(set(r.source for r in threat_refs_query if r.source))

    # ---- vuln_links + vuln_advisories: count over every listing ----
    # (advisory_id, server_id) is unique, so distinct advisory ids count one listing's links as they
    # are and an advisory linked to two listings of the server once.
    advisory_ids = db.execute(
        select(VulnLink.advisory_id).where(VulnLink.server_id.in_(ids)).distinct()
    ).scalars().all()
    sev_counts: Dict[str, int] = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0, "UNKNOWN": 0}
    osv_count = 0
    total_vulns = len(advisory_ids)

    if advisory_ids:
        advisories = db.execute(
            select(VulnAdvisory).where(VulnAdvisory.id.in_(advisory_ids))
        ).scalars().all()
        for adv in advisories:
            sev = (adv.severity or "UNKNOWN").upper()
            sev_counts[sev] = sev_counts.get(sev, 0) + 1
            if adv.feed == "osv":
                osv_count += 1

    overall_threat_level = _compute_overall_threat(sev_counts, total_refs)
    feeds = _feed_as_of(db)

    return ThreatIntelSummary(
        server_id=server_id,
        threat_refs=ThreatRefs(total_refs=total_refs, pulses=pulses, sources=sources),
        vuln_advisories=VulnAdvisoriesSummary(
            total=total_vulns,
            by_severity=sev_counts,
            osv_count=osv_count,
        ),
        overall_threat_level=overall_threat_level,
        fetched_at=_evidence_as_of(feeds),
        served_at=datetime.now(timezone.utc).isoformat(),
        feeds=Feeds(
            threat_intel_refs=FeedAsOf(last_fetched_at=feeds["threat_intel_refs"]),
            vuln_advisories=FeedAsOf(last_fetched_at=feeds["vuln_advisories"]),
        ),
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()

    # Seed registry entry
    s.add(McpServerRegistry(
        server_id="test-server",
        name="Test MCP Server",
        url="https://github.com/example/test-mcp"
    ))

    # Seed threat intel refs (matched by URL)
    s.add(ThreatIntelRef(
        indicator_type="domain",
        indicator_value="https://github.com/example/test-mcp",
        pulse_id="pulse-001",
        pulse_name="Test Pulse 1",
        source="otx",
        source_url="https://otx.alienvault.com/pulse/pulse-001"
    ))
    s.add(ThreatIntelRef(
        indicator_type="domain",
        indicator_value="github.com",
        pulse_id="pulse-002",
        pulse_name="Aggregator Pulse",
        is_aggregator=True,
        source="otx",
        source_url="https://otx.alienvault.com/pulse/pulse-002"
    ))

    # Seed vuln advisories
    s.add(VulnAdvisory(
        id="CVE-2024-0001",
        feed="osv",
        summary="Critical test vuln",
        severity="CRITICAL",
        ecosystem="pip",
        package="test-package",
        source_url="https://osv.dev/vulnerability/CVE-2024-0001"
    ))
    s.add(VulnAdvisory(
        id="GHSA-2024-0002",
        feed="ghsa",
        summary="High test vuln",
        severity="HIGH",
        ecosystem="npm",
        package="@example/test-lib",
        source_url="https://github.com/advisories/GHSA-2024-0002"
    ))

    # Seed vuln links
    s.add(VulnLink(
        advisory_id="CVE-2024-0001",
        server_id="test-server",
        match_basis="repo_exact",
        match_value="github.com/example/test-mcp",
        match_confidence=1.0
    ))
    s.add(VulnLink(
        advisory_id="GHSA-2024-0002",
        server_id="test-server",
        match_basis="package_exact",
        match_value="@example/test-lib",
        match_confidence=1.0
    ))

    # Seed a server with no threat data (use a domain with no matching ThreatIntelRef)
    s.add(McpServerRegistry(
        server_id="clean-server",
        name="Clean Server",
        url="https://gitlab.com/clean/server"
    ))

    s.commit()
    s.close()

    app = FastAPI()
    app.include_router(router)

    def _override_session():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _override_session
    c = TestClient(app)

    # Happy path: server with threat intel
    r = c.get("/servers/test-server/threat-intel-summary")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["server_id"] == "test-server"
    assert "threat_refs" in j
    assert j["threat_refs"]["total_refs"] == 2
    assert j["threat_refs"]["pulses"] == 2
    assert "otx" in j["threat_refs"]["sources"]
    assert "vuln_advisories" in j
    assert j["vuln_advisories"]["total"] == 2
    assert "CRITICAL" in j["vuln_advisories"]["by_severity"]
    assert "HIGH" in j["vuln_advisories"]["by_severity"]
    assert j["vuln_advisories"]["osv_count"] == 1
    assert j["overall_threat_level"] in THREAT_LEVEL_ORDER
    assert j["overall_threat_level"] == "critical"  # has CRITICAL advisory
    assert "fetched_at" in j

    # Edge case: server with no threat data
    r2 = c.get("/servers/clean-server/threat-intel-summary")
    assert r2.status_code == 200, r2.text
    j2 = r2.json()
    # Debug
    print(f"DEBUG clean-server response: {j2}")
    print("DEBUG sev_counts: total_refs=0, CRITICAL=0, HIGH=0, MEDIUM=0, LOW=0, UNKNOWN=0")
    assert j2["overall_threat_level"] in ("none",), f"got {j2['overall_threat_level']!r}"
    assert j2["threat_refs"]["total_refs"] == 0
    assert j2["vuln_advisories"]["total"] == 0

    # 404 case: unknown server
    r3 = c.get("/servers/nonexistent-server/threat-intel-summary")
    assert r3.status_code == 404, r3.text

    print("PASS")
