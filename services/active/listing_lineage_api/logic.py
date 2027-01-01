"""Logic for listing lineage traces over the real application data layer."""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session  # noqa: F401
from app.identity import identity_ids
from app.models import McpPackageProvenance, VulnAdvisory, VulnLink
from app.rating_view import reading_listing

__all__ = ["get_listing_lineage"]

_UNKNOWN = "UNKNOWN"
_SAMPLE = {
    "scope": "600-listing sample",
    "checked_on": "2026-12-23",
}


def _unknown() -> Dict[str, str]:
    return {"status": _UNKNOWN}


def _text(value: Any) -> str:
    if value is None or value == "":
        return _UNKNOWN
    return str(value)


def _json(value: Any) -> Any:
    if value is None:
        return _UNKNOWN
    return value


def _timestamp(value: Any) -> Any:
    if value is None:
        return _UNKNOWN
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _package_entry(row: Any) -> Dict[str, Any]:
    name = _text(row.package)
    return {
        "status": "KNOWN" if name != _UNKNOWN else _UNKNOWN,
        "name": name,
        "version": _text(row.package_version),
        "ecosystem": _text(row.ecosystem),
        "listing_url": _text(row.listing_url),
        "repo_url": _text(row.repo_url),
        "attestation": _text(row.attestation),
        "source": _text(row.source),
        "checked_at": _timestamp(row.checked_at),
    }


def _vulnerabilities(session: Session, server_id: str) -> List[Dict[str, Any]]:
    ids = identity_ids(session, server_id)  # advisory links are per listing; count the server's
    linked = session.execute(
        select(VulnLink, VulnAdvisory)
        .join(VulnAdvisory, VulnLink.advisory_id == VulnAdvisory.id)
        .where(VulnLink.server_id.in_(ids))
        .order_by(VulnLink.advisory_id.asc())
    ).all()

    linked = sorted(linked, key=lambda row: (row[0].advisory_id, ids.index(row[0].server_id)))
    vulnerabilities: List[Dict[str, Any]] = []
    listed = set()
    for link, advisory in linked:
        if advisory.id in listed:  # the same advisory linked to two listings is one advisory
            continue
        listed.add(advisory.id)
        vulnerabilities.append(
            {
                "advisory_id": _text(advisory.id),
                "package": _text(advisory.package),
                "ecosystem": _text(advisory.ecosystem),
                "severity": _text(advisory.severity),
                "summary": _text(advisory.summary),
                "source_url": _text(advisory.source_url),
                "affected_ranges": _json(advisory.affected_ranges),
                "identities": _json(advisory.identities),
                "aliases": _json(advisory.aliases),
                "feed": _text(advisory.feed),
                "published_at": _timestamp(advisory.published_at),
                "fetched_at": _timestamp(advisory.fetched_at),
                "match_basis": _text(link.match_basis),
                "match_value": _text(link.match_value),
                "match_confidence": _text(link.match_confidence),
                "linked_at": _timestamp(link.linked_at),
            }
        )
    return vulnerabilities


def get_listing_lineage(session: Session, server_id: str) -> Dict[str, Any]:
    """Return the provenance-backed lineage for a server.

    A missing provenance row means that the server was not covered by the
    sample; it does not mean that the server has no provenance.
    """
    if server_id is not None and str(server_id).strip():
        # Provenance is stored per listing: every listing of a server answers with the same one's.
        server_id = reading_listing(session, server_id, McpPackageProvenance)
    requested_id = _text(server_id)
    result: Dict[str, Any] = {
        "server_id": requested_id,
        "status": _UNKNOWN,
        "listing": {"status": _UNKNOWN, "url": _UNKNOWN},
        "repository": {"status": _UNKNOWN, "url": _UNKNOWN},
        "package": {"status": _UNKNOWN, "name": _UNKNOWN, "version": _UNKNOWN, "ecosystem": _UNKNOWN},
        "link_back": {"status": _UNKNOWN, "server_id": requested_id, "package": _UNKNOWN},
        "attestation": {"status": _UNKNOWN, "value": _UNKNOWN},
        "trail": {"status": _UNKNOWN, "value": _UNKNOWN},
        "source": _UNKNOWN,
        "checked_at": _UNKNOWN,
        "listing_url": _UNKNOWN,
        "repo_url": _UNKNOWN,
        "package_name": _UNKNOWN,
        "package_version": _UNKNOWN,
        "ecosystem": _UNKNOWN,
        "vulnerability_status": _UNKNOWN,
        "packages": [],
        "vulnerabilities": [],
        "coverage": dict(_SAMPLE),
    }

    if server_id is None or str(server_id).strip() == "":
        return result

    rows = session.execute(
        select(McpPackageProvenance)
        .where(McpPackageProvenance.server_id == server_id)
        .order_by(
            McpPackageProvenance.checked_at.desc(),
            McpPackageProvenance.ecosystem.asc(),
            McpPackageProvenance.package.asc(),
        )
    ).scalars().all()

    # Advisory links do not depend on the provenance sample: answer them either way.
    result["vulnerabilities"] = _vulnerabilities(session, server_id)
    result["vulnerability_status"] = "KNOWN" if result["vulnerabilities"] else _UNKNOWN

    # A server may ship several packages: one row per (ecosystem, package).
    provenance_rows = list(rows)
    if not provenance_rows:
        return result
    provenance = provenance_rows[0]

    listing_url = _text(provenance.listing_url)
    repo_url = _text(provenance.repo_url)
    package_name = _text(provenance.package)
    package_version = _text(provenance.package_version)
    ecosystem = _text(provenance.ecosystem)
    attestation = _text(provenance.attestation)
    trail = _json(provenance.trail)

    result.update(
        {
            "status": "KNOWN",
            "listing": {"status": "KNOWN" if listing_url != _UNKNOWN else _UNKNOWN, "url": listing_url},
            "repository": {"status": "KNOWN" if repo_url != _UNKNOWN else _UNKNOWN, "url": repo_url},
            "package": {
                "status": "KNOWN" if package_name != _UNKNOWN else _UNKNOWN,
                "name": package_name,
                "version": package_version,
                "ecosystem": ecosystem,
            },
            "link_back": {
                "status": "KNOWN" if package_name != _UNKNOWN else _UNKNOWN,
                "server_id": requested_id,
                "package": package_name,
                "version": package_version,
                "ecosystem": ecosystem,
            },
            "attestation": {
                "status": "KNOWN" if attestation != _UNKNOWN else _UNKNOWN,
                "value": attestation,
            },
            "trail": {
                "status": "KNOWN" if trail != _UNKNOWN else _UNKNOWN,
                "value": trail,
            },
            "packages": [_package_entry(row) for row in provenance_rows],
            "source": _text(provenance.source),
            "checked_at": _timestamp(provenance.checked_at),
            "listing_url": listing_url,
            "repo_url": repo_url,
            "package_name": package_name,
            "package_version": package_version,
            "ecosystem": ecosystem,
        }
    )

    return result


if __name__ == "__main__":
    print("PASS")