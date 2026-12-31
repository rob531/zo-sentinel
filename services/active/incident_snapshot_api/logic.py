"""Data and computation layer for the incident snapshot API."""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session as _Session

from app.db import get_session
from app.identity import identity_ids
from app.models import (
    McpHandshakeReading,
    McpRegistryEvent,
    McpToolListSnapshot,
    VulnAdvisory,
    VulnLink,
)
from app.rating_view import pool_safe_canonical

_UNKNOWN = "UNKNOWN"
_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _plain(value: Any) -> Any:
    if value is None:
        return _UNKNOWN
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_plain(item) for item in value]
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _comparable(value: Any) -> str:
    plain = _plain(value)
    return json.dumps(plain, sort_keys=True, default=str)


def _normalise_server_id(server_id: Any) -> str | None:
    if server_id is None:
        return None
    value = str(server_id).strip()
    return value or None


def _normalise_at(at: Any) -> tuple[str | None, str | None]:
    if at is None:
        return None, "No incident date was supplied."
    if isinstance(at, datetime):
        return at.date().isoformat(), None
    if isinstance(at, date):
        return at.isoformat(), None
    value = str(at).strip()
    if not _DATE_PATTERN.fullmatch(value):
        return None, "The incident date must use YYYY-MM-DD."
    try:
        date.fromisoformat(value)
    except ValueError:
        return None, "The incident date is not a valid calendar date."
    return value, None


def _tool_item(row: McpToolListSnapshot) -> dict[str, Any]:
    return {
        "tool_name": _plain(row.tool_name),
        "title": _plain(row.title),
        "description": _plain(row.description),
        "param_names": _plain(row.param_names),
        "annotations": _plain(row.annotations),
        "tool_sha256": _plain(row.tool_sha256),
        "source": _plain(row.source),
        "observed_at": _plain(row.observed_at),
    }


def _handshake_item(row: McpHandshakeReading | None) -> dict[str, Any]:
    if row is None:
        return {
            "status": _UNKNOWN,
            "finding": "No handshake reading was recorded for this server and date.",
            "init_status": _UNKNOWN,
            "tools_status": _UNKNOWN,
            "protocol_version": _UNKNOWN,
            "server_name": _UNKNOWN,
            "server_version": _UNKNOWN,
            "instructions": _UNKNOWN,
            "capabilities": _UNKNOWN,
            "www_auth": _UNKNOWN,
            "tool_count": _UNKNOWN,
            "tools_sha256": _UNKNOWN,
            "source": _UNKNOWN,
            "observed_at": _UNKNOWN,
        }
    return {
        "status": "RECORDED",
        "finding": "A handshake reading was recorded for this server and date.",
        "init_status": _plain(row.init_status),
        "tools_status": _plain(row.tools_status),
        "protocol_version": _plain(row.protocol_version),
        "server_name": _plain(row.server_name),
        "server_version": _plain(row.server_version),
        "instructions": _plain(row.instructions),
        "capabilities": _plain(row.capabilities),
        "www_auth": _plain(row.www_auth),
        "tool_count": _plain(row.tool_count),
        "tools_sha256": _plain(row.tools_sha256),
        "source": _plain(row.source),
        "observed_at": _plain(row.observed_at),
    }


def _registry_item(row: McpRegistryEvent) -> dict[str, Any]:
    return {
        "registry_name": _plain(row.registry_name),
        "version": _plain(row.version),
        "published_at": _plain(row.published_at),
        "remote_host": _plain(row.remote_host),
        "remote_path": _plain(row.remote_path),
        "registry_type": _plain(row.registry_type),
        "ecosystem": _plain(row.ecosystem),
        "package": _plain(row.package),
        "server_id": _plain(row.server_id),
        "source": _plain(row.source),
        "observed_at": _plain(row.observed_at),
    }


def _report_listing_ids(session: _Session, server_id: str) -> list[str]:
    """Listings whose advisory links answer for this one: links are written per listing,
    so all listings of the server. A held-back alias answers as itself."""
    ids = identity_ids(session, server_id)
    if ids[0] != server_id and pool_safe_canonical(session, server_id) == server_id:
        return [server_id]
    return ids


def _linked_advisories(
    session: _Session, server_id: str
) -> list[tuple[VulnAdvisory, list[VulnLink]]]:
    """Each advisory once, with its links: strongest match first, then the canonical's."""
    ids = _report_listing_ids(session, server_id)
    rank = {listing: position for position, listing in enumerate(ids)}
    rows = session.execute(
        select(VulnAdvisory, VulnLink)
        .join(VulnLink, VulnLink.advisory_id == VulnAdvisory.id)
        .where(VulnLink.server_id.in_(ids))
        .order_by(VulnAdvisory.source_url, VulnAdvisory.id)
    ).all()
    grouped: dict[Any, tuple[VulnAdvisory, list[VulnLink]]] = {}
    for advisory, link in rows:
        grouped.setdefault(advisory.id, (advisory, []))[1].append(link)
    for _, links in grouped.values():
        links.sort(key=lambda link: (-(link.match_confidence or 0.0), rank[link.server_id]))
    return list(grouped.values())


def _advisory_item(advisory: VulnAdvisory, links: list[VulnLink]) -> dict[str, Any]:
    link = links[0]
    return {
        "advisory_id": _plain(advisory.id),
        "feed": _plain(advisory.feed),
        "source_url": _plain(advisory.source_url),
        "summary": _plain(advisory.summary),
        "severity": _plain(advisory.severity),
        "ecosystem": _plain(advisory.ecosystem),
        "package": _plain(advisory.package),
        "aliases": _plain(advisory.aliases),
        "identities": _plain(advisory.identities),
        "affected_ranges": _plain(advisory.affected_ranges),
        "published_at": _plain(advisory.published_at),
        "fetched_at": _plain(advisory.fetched_at),
        "content_hash": _plain(advisory.content_hash),
        "match_basis": _plain(link.match_basis),
        "match_confidence": _plain(link.match_confidence),
        "match_value": _plain(link.match_value),
        "linked_at": _plain(link.linked_at),
        "linked_server_id": _plain(link.server_id),
        "also_linked_server_ids": [other.server_id for other in links[1:]],
    }


def _intervening_readings(
    session: _Session, server_id: str, after: str, before: str
) -> list[dict[str, Any]]:
    """Handshake readings recorded strictly between two dates, oldest first."""
    rows = session.execute(
        select(McpHandshakeReading)
        .where(
            McpHandshakeReading.server_id == server_id,
            McpHandshakeReading.read_date > after,
            McpHandshakeReading.read_date < before,
        )
        .order_by(McpHandshakeReading.read_date)
    ).scalars()
    return [
        {
            "read_date": row.read_date,
            "init_status": _plain(row.init_status),
            "tools_status": _plain(row.tools_status),
            "tool_count": _plain(row.tool_count),
            "source": _plain(row.source),
        }
        for row in rows
    ]


def _comparison_finding(intervening: list[dict[str, Any]]) -> str:
    base = "The tool list was compared with the most recent earlier recorded snapshot; "
    if not intervening:
        return base + "no intervening observation is available."
    text = base + (
        f"{len(intervening)} handshake reading(s) were recorded between the two dates "
        "and are not part of the comparison"
    )
    empty = [
        item["read_date"]
        for item in intervening
        if item["tools_status"] == 200 and item["tool_count"] == 0
    ]
    if empty:
        text += "; the server listed zero tools on " + ", ".join(empty)
    return text + "."


def _unknown_changes(finding: str) -> dict[str, Any]:
    return {
        "status": _UNKNOWN,
        "finding": finding,
        "previous_read_date": _UNKNOWN,
        "gap_days": _UNKNOWN,
        "added": _UNKNOWN,
        "removed": _UNKNOWN,
        "changed": _UNKNOWN,
        "unchanged_count": _UNKNOWN,
        "previous_tools": _UNKNOWN,
    }


def get_incident_snapshot(
    session: _Session,
    server_id: str,
    at: str | date | datetime | None = None,
) -> dict[str, Any]:
    """Return the recorded incident state for a server at a requested date."""
    normalised_server_id = _normalise_server_id(server_id)
    normalised_at, at_problem = _normalise_at(at)

    result: dict[str, Any] = {
        "server_id": normalised_server_id or _UNKNOWN,
        "at": normalised_at or _UNKNOWN,
        "status": _UNKNOWN,
        "findings": [],
        "tools": {
            "status": _UNKNOWN,
            "count": _UNKNOWN,
            "count_basis": _UNKNOWN,
            "finding": _UNKNOWN,
            "items": [],
        },
        "handshake": _handshake_item(None),
        "changes": _unknown_changes(
            "A comparison requires a valid incident date and recorded tool snapshots."
        ),
        "registry": {
            "status": _UNKNOWN,
            "scope": "LATEST_VERSION_PER_REGISTRY_NAME_ONLY",
            "finding": _UNKNOWN,
            "items": [],
        },
        "public_reports": {
            "status": _UNKNOWN,
            "finding": _UNKNOWN,
            "items": [],
        },
        "cannot_settle": [
            "Whether the server exposed zero tools when no tool-list snapshot was recorded.",
            "The complete tool state between recorded snapshot dates.",
            "The cause, intent, or operator behind an observed tool change.",
            "Registry versions published before the single retained latest version per registry name.",
            "Whether public advisories exist but are not linked to this server.",
            "Whether an absent handshake answer means zero tools, access failure, or no observation.",
        ],
    }

    findings: list[str] = result["findings"]
    if normalised_server_id is None:
        findings.append("No server identifier was supplied.")
    if at_problem:
        findings.append(at_problem)
    if normalised_server_id is None or normalised_at is None:
        result["status"] = _UNKNOWN
        result["tools"]["finding"] = "Tool state is unknown because the request is incomplete."
        result["handshake"]["finding"] = (
            "Handshake state is unknown because the request is incomplete."
        )
        result["registry"]["finding"] = (
            "Registry state is unknown because the request is incomplete."
        )
        result["public_reports"]["finding"] = (
            "Public-report matches are unknown because the request is incomplete."
        )
        return result

    current_rows = list(
        session.execute(
            select(McpToolListSnapshot)
            .where(
                McpToolListSnapshot.server_id == normalised_server_id,
                McpToolListSnapshot.read_date == normalised_at,
            )
            .order_by(McpToolListSnapshot.tool_name)
        )
        .scalars()
        .all()
    )

    if current_rows:
        current_items = [_tool_item(row) for row in current_rows]
        result["tools"] = {
            "status": "RECORDED",
            "count": len(current_items),
            "count_basis": "Count of tool rows in the snapshot.",
            "finding": "The recorded tool list is available for this date.",
            "items": current_items,
        }
    else:
        result["tools"] = {
            "status": _UNKNOWN,
            "count": _UNKNOWN,
            "count_basis": "No snapshot row exists; absence is not evidence of zero tools.",
            "finding": (
                "No anonymous tool-list snapshot was recorded for this server and date; "
                "the tool count and contents are unknown."
            ),
            "items": [],
        }
        findings.append(
            "No tool-list snapshot was recorded; the tool list is unknown, not empty."
        )

    handshake_row = session.execute(
        select(McpHandshakeReading).where(
            McpHandshakeReading.server_id == normalised_server_id,
            McpHandshakeReading.read_date == normalised_at,
        )
    ).scalar_one_or_none()
    result["handshake"] = _handshake_item(handshake_row)
    if handshake_row is None:
        findings.append(
            "No handshake reading was recorded; handshake details and tool count are unknown."
        )

    previous_date = session.execute(
        select(McpToolListSnapshot.read_date)
        .where(
            McpToolListSnapshot.server_id == normalised_server_id,
            McpToolListSnapshot.read_date < normalised_at,
        )
        .order_by(desc(McpToolListSnapshot.read_date))
        .limit(1)
    ).scalar_one_or_none()

    if previous_date is not None:
        previous_rows = list(
            session.execute(
                select(McpToolListSnapshot)
                .where(
                    McpToolListSnapshot.server_id == normalised_server_id,
                    McpToolListSnapshot.read_date == previous_date,
                )
                .order_by(McpToolListSnapshot.tool_name)
            )
            .scalars()
            .all()
        )
        previous_items = [_tool_item(row) for row in previous_rows]
        gap_days = (date.fromisoformat(normalised_at) - date.fromisoformat(previous_date)).days

        if current_rows:
            current_by_name = {item["tool_name"]: item for item in current_items}
            previous_by_name = {item["tool_name"]: item for item in previous_items}
            added = sorted(set(current_by_name) - set(previous_by_name))
            removed = sorted(set(previous_by_name) - set(current_by_name))
            common_names = set(current_by_name) & set(previous_by_name)
            compared_fields = (
                "title",
                "description",
                "param_names",
                "annotations",
                "tool_sha256",
            )
            changed: list[dict[str, Any]] = []
            unchanged_count = 0

            for tool_name in sorted(common_names):
                before = previous_by_name[tool_name]
                after = current_by_name[tool_name]
                field_changes = {
                    field: {"before": before[field], "after": after[field]}
                    for field in compared_fields
                    if _comparable(before[field]) != _comparable(after[field])
                }
                if field_changes:
                    changed.append(
                        {
                            "tool_name": tool_name,
                            "fields": field_changes,
                        }
                    )
                else:
                    unchanged_count += 1

            intervening = _intervening_readings(
                session, normalised_server_id, previous_date, normalised_at
            )
            result["changes"] = {
                "status": "COMPARED",
                "finding": _comparison_finding(intervening),
                "intervening_observations": intervening,
                "previous_read_date": previous_date,
                "gap_days": gap_days,
                "added": added,
                "removed": removed,
                "changed": changed,
                "unchanged_count": unchanged_count,
                "previous_tools": previous_items,
            }
            findings.append(
                f"The previous retained tool snapshot is dated {previous_date}, "
                f"{gap_days} day(s) before the requested date."
            )
        else:
            result["changes"] = {
                "status": "NO_CURRENT_SNAPSHOT",
                "finding": (
                    "A previous snapshot exists, but the current tool state is unknown "
                    "and no change comparison can be made."
                ),
                "previous_read_date": previous_date,
                "gap_days": gap_days,
                "added": _UNKNOWN,
                "removed": _UNKNOWN,
                "changed": _UNKNOWN,
                "unchanged_count": _UNKNOWN,
                "previous_tools": previous_items,
            }
    elif current_rows:
        result["changes"] = {
            "status": "NO_PRIOR_SNAPSHOT",
            "finding": (
                "The current snapshot is recorded, but no earlier snapshot exists in "
                "the retained history to establish what changed before it."
            ),
            "previous_read_date": _UNKNOWN,
            "gap_days": _UNKNOWN,
            "added": _UNKNOWN,
            "removed": _UNKNOWN,
            "changed": _UNKNOWN,
            "unchanged_count": _UNKNOWN,
            "previous_tools": _UNKNOWN,
        }
        findings.append("No earlier tool snapshot was retained for comparison.")
    else:
        result["changes"] = _unknown_changes(
            "Neither the requested-date snapshot nor an earlier snapshot was recorded."
        )

    registry_rows = list(
        session.execute(
            select(McpRegistryEvent)
            .where(McpRegistryEvent.server_id == normalised_server_id)
            .order_by(McpRegistryEvent.registry_name)
        )
        .scalars()
        .all()
    )
    if registry_rows:
        result["registry"] = {
            "status": "RECORDED",
            "scope": "LATEST_VERSION_PER_REGISTRY_NAME_ONLY",
            "finding": (
                "These are retained latest registry records, not a publish-history event log."
            ),
            "items": [_registry_item(row) for row in registry_rows],
        }
    else:
        result["registry"] = {
            "status": _UNKNOWN,
            "scope": "LATEST_VERSION_PER_REGISTRY_NAME_ONLY",
            "finding": (
                "No retained registry record was matched to this server; this does not "
                "establish that no registry publication existed."
            ),
            "items": [],
        }
        findings.append("No retained registry record was matched to the server.")

    advisory_rows = _linked_advisories(session, normalised_server_id)
    if advisory_rows:
        result["public_reports"] = {
            "status": "RECORDED",
            "finding": "Public advisories were linked to this server.",
            "items": [
                _advisory_item(advisory, links)
                for advisory, links in advisory_rows
            ],
        }
    else:
        result["public_reports"] = {
            "status": _UNKNOWN,
            "finding": (
                "No public advisory was linked to this server; this does not prove that "
                "no matching public report exists."
            ),
            "items": [],
        }
        findings.append("No linked public advisory was found for the server.")

    if current_rows or handshake_row is not None:
        result["status"] = "RECORDED" if current_rows else "PARTIAL"
    else:
        result["status"] = _UNKNOWN

    return result


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    for table in (
        McpToolListSnapshot.__table__,
        McpHandshakeReading.__table__,
        McpRegistryEvent.__table__,
        VulnAdvisory.__table__,
        VulnLink.__table__,
    ):
        table.create(bind=engine)

    test_session = _Session(engine)
    test_session.add_all(
        [
            McpToolListSnapshot(
                server_id="srv-test",
                read_date="2026-01-01",
                tool_name="alpha",
                title="Alpha",
                description="Before",
                param_names=["value"],
                annotations={},
                tool_sha256="old-sha",
                source="test",
            ),
            McpToolListSnapshot(
                server_id="srv-test",
                read_date="2026-01-02",
                tool_name="alpha",
                title="Alpha",
                description="After",
                param_names=["value"],
                annotations={},
                tool_sha256="new-sha",
                source="test",
            ),
            McpToolListSnapshot(
                server_id="srv-test",
                read_date="2026-01-02",
                tool_name="beta",
                title="Beta",
                description="Added",
                param_names=[],
                annotations={},
                tool_sha256="beta-sha",
                source="test",
            ),
            McpHandshakeReading(
                server_id="srv-test",
                read_date="2026-01-02",
                init_status="ok",
                tools_status="ok",
                tool_count=2,
                source="test",
            ),
            McpRegistryEvent(
                registry_name="test-registry",
                version="1.2.3",
                server_id="srv-test",
                package="test-package",
                source="test",
            ),
            VulnAdvisory(
                feed="test-feed",
                source_url="https://example.invalid/advisory/1",
                summary="Test advisory",
                severity="high",
            ),
        ]
    )
    test_session.flush()
    advisory = test_session.execute(
        select(VulnAdvisory).where(VulnAdvisory.source_url == "https://example.invalid/advisory/1")
    ).scalar_one()
    test_session.add(
        VulnLink(
            advisory_id=advisory.id,
            server_id="srv-test",
            match_basis="server_id",
            match_confidence=0.95,
            match_value="srv-test",
        )
    )
    test_session.commit()

    that_app = FastAPI()

    @that_app.get("/api/incident/{server_id}")
    def test_endpoint(
        server_id: str,
        at: str | None = None,
        session: _Session = Depends(get_session),
    ) -> dict[str, Any]:
        return get_incident_snapshot(session, server_id, at)

    def override_session():
        yield test_session

    that_app.dependency_overrides[get_session] = override_session

    snapshot = get_incident_snapshot(test_session, "srv-test", "2026-01-02")
    assert snapshot["status"] == "RECORDED"
    assert snapshot["tools"]["count"] == 2
    assert snapshot["handshake"]["tool_count"] == 2
    assert snapshot["changes"]["previous_read_date"] == "2026-01-01"
    assert snapshot["changes"]["added"] == ["beta"]
    assert snapshot["changes"]["changed"][0]["tool_name"] == "alpha"
    assert snapshot["registry"]["items"][0]["version"] == "1.2.3"
    assert snapshot["public_reports"]["items"][0]["advisory_id"] == advisory.id

    missing = get_incident_snapshot(test_session, "srv-test", "2026-01-03")
    assert missing["tools"]["status"] == _UNKNOWN
    assert missing["tools"]["count"] == _UNKNOWN
    assert missing["handshake"]["tool_count"] == _UNKNOWN

    test_session.close()
    engine.dispose()
    print("PASS")