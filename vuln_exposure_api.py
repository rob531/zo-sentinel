"""vuln_exposure_api.py -- GET /api/servers/{id}/vulns (provenance-first).

THE LINE (council 2026-07-02): no vuln claim without a verifiable source_url +
timestamp + confidence, and the whole surface degrades to INSUFFICIENT when the
kill-switch (policy vuln.enabled) is off. Every returned advisory carries its
provenance fields verbatim from vuln_advisories/vuln_links -- the API cannot
emit a claim it can't source.
"""
from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory, VulnLink
from verdict_breakdown_api import Principal, get_principal

router = APIRouter(prefix="/api", tags=["vuln"])

_SEV_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "UNKNOWN": 4}


def kill_switch_on() -> bool:
    try:
        from zo_sentinel import policy
        return policy.flag("vuln.enabled")
    except Exception:
        return False   # fail-closed: unknown state => surface is OFF


def fixed_in(affected_ranges) -> List[str]:
    """The releases the advisory itself names as fixed, as written, at most five. An advisory is
    about a package or repository, not about its newest release: these let a reader tell."""
    out: List[str] = []
    for rng in affected_ranges if isinstance(affected_ranges, list) else []:
        if not isinstance(rng, dict) or rng.get("type") == "GIT":
            continue
        for event in rng.get("events") or []:
            value = event.get("fixed") if isinstance(event, dict) else None
            if isinstance(value, str) and 0 < len(value) <= 40 and value not in out:
                out.append(value)
    return out[:5]


def one_per_vulnerability(rows: list) -> list:
    """Feeds repeat each other (a PYSEC record beside the GHSA it copies). Keep one row for records
    that name each other or share an alias, the GHSA one first, else the lowest id."""
    def names(adv):
        al = adv.aliases if isinstance(adv.aliases, list) else []
        return {adv.id, *[a for a in al if isinstance(a, str)]}
    kept: list = []
    for row in sorted(rows, key=lambda r: (not str(r[2].id).startswith("GHSA"), str(r[2].id))):
        if not any(names(row[2]) & names(k[2]) for k in kept):
            kept.append(row)
    return kept


def about(match_basis, package) -> str:
    """One plain line when the advisory names a package other than the repository's namesake."""
    if match_basis == "repo_other_package" and package:
        return f"Concerns the package {package}, which is kept in this repository."
    return ""


SCOPE_NOTE = ("These advisories are about this package or repository as a whole. An advisory may "
              "concern earlier releases only: compare the fixed release, where one is named, with the one you use.")


def server_vulns(db: Session, server_id: str) -> dict:
    """{status, vulns:[{id, severity, summary, source_url, published_at,
    fetched_at, match_basis, match_confidence}]}. status='disabled' when the
    kill-switch is off (=> the caller renders INSUFFICIENT, never a guess)."""
    if not kill_switch_on():
        return {"status": "disabled", "server_id": server_id, "vulns": []}
    # vuln_links is written per LISTING, so one server's advisories can sit on any
    # of its listings (r11-222: 67 aliases held links their canonical lacked, 164
    # aliases lacked their canonical's). Read the whole identity group; one entry
    # per advisory, the strongest match wins (ties: the canonical's link).
    from app.identity import identity_ids
    ids = identity_ids(db, server_id)
    rank = {s: i for i, s in enumerate(ids)}
    rows = db.execute(
        select(VulnLink, VulnAdvisory)
        .join(VulnAdvisory, VulnAdvisory.id == VulnLink.advisory_id)
        .where(VulnLink.server_id.in_(ids))).all()
    best: dict = {}
    for link, adv in rows:
        key = (-(link.match_confidence or 0.0), rank.get(link.server_id, len(ids)), link.id or 0)
        if adv.id not in best or key < best[adv.id][0]:
            best[adv.id] = (key, link, adv)
    vulns: List[dict] = []
    for _, link, adv in one_per_vulnerability(list(best.values())):
        vulns.append({
            "id": adv.id, "feed": adv.feed, "severity": adv.severity or "UNKNOWN",
            "summary": adv.summary, "source_url": adv.source_url,
            "published_at": adv.published_at.isoformat() if adv.published_at else None,
            "fetched_at": adv.fetched_at.isoformat() if adv.fetched_at else None,
            "match_basis": link.match_basis, "match_value": link.match_value,
            "match_confidence": link.match_confidence,
            "fixed_in": fixed_in(adv.affected_ranges),
            "package": adv.package, "ecosystem": adv.ecosystem,
            "about": about(link.match_basis, adv.package),
        })
    vulns.sort(key=lambda v: (_SEV_ORDER.get(v["severity"], 4), v["id"]))
    out = {"status": "ok", "server_id": server_id, "count": len(vulns),
           "vulns": vulns, "scope_note": SCOPE_NOTE}
    if ids[0] != server_id:
        out["canonical_server_id"] = ids[0]
    return out


@router.get("/servers/{server_id}/vulns")
def get_server_vulns(server_id: str, db: Session = Depends(get_session),
                     principal: Principal = Depends(get_principal)) -> dict:
    return server_vulns(db, server_id)


if __name__ == "__main__":
    import os
    os.environ["ZO_VULN_ENABLED"] = "1"     # arm the kill-switch for the test
    os.environ.setdefault("DATABASE_URL", "sqlite://")
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db import Base
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    s.add_all([
        VulnAdvisory(id="GHSA-1", feed="ghsa", severity="CRITICAL",
                     summary="rce", source_url="https://github.com/advisories/GHSA-1"),
        VulnAdvisory(id="GHSA-2", feed="ghsa", severity="LOW",
                     summary="info leak", source_url="https://github.com/advisories/GHSA-2"),
        VulnLink(advisory_id="GHSA-1", server_id="s1", match_basis="repo_exact",
                 match_value="repo:github.com/o/r", match_confidence=1.0),
        VulnLink(advisory_id="GHSA-2", server_id="s1", match_basis="repo_exact",
                 match_value="repo:github.com/o/r", match_confidence=1.0),
    ])
    s.commit()
    r = server_vulns(s, "s1")
    assert r["status"] == "ok" and r["count"] == 2
    assert r["vulns"][0]["id"] == "GHSA-1"            # CRITICAL first
    assert r["scope_note"] == SCOPE_NOTE and r["vulns"][0]["fixed_in"] == []
    assert fixed_in([{"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "1.2.3"}]},
                     {"type": "GIT", "events": [{"fixed": "abc"}]},
                     {"type": "ECOSYSTEM", "events": [{"fixed": "1.2.3"}, {"fixed": "2.0.1"}]}]) == ["1.2.3", "2.0.1"]
    s.add_all([VulnAdvisory(id="PYSEC-9", feed="osv", severity="CRITICAL", aliases=["CVE-1", "GHSA-1"],
                            source_url="https://osv.dev/vulnerability/PYSEC-9"),
               VulnLink(advisory_id="PYSEC-9", server_id="s1", match_basis="package_exact",
                        match_value="pkg:pypi/x", match_confidence=1.0)])
    s.commit()
    assert [v["id"] for v in server_vulns(s, "s1")["vulns"]] == ["GHSA-1", "GHSA-2"]   # the copy is not counted twice
    assert about("repo_other_package", "n8n-nodes-base").startswith("Concerns the package n8n-nodes-base")
    assert about("repo_exact", "n8n") == "" and r["vulns"][0]["about"] == ""
    assert fixed_in(None) == [] and fixed_in("x") == []
    assert all(v["source_url"].startswith("https://") for v in r["vulns"])  # provenance
    # kill-switch off -> disabled, no claims
    os.environ["ZO_VULN_ENABLED"] = "0"
    assert server_vulns(s, "s1")["status"] == "disabled"
    print("PASS")
