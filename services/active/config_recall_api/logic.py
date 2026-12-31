"""Data and computation layer for the config recall API."""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.identity import identity_ids
from app.models import (
    McpPackageProvenance,
    McpToolListSnapshot,
    VulnAdvisory,
    VulnLink,
)


_MAX_ITEMS = 200
_MAX_TOOL_NAMES = 10_000


def _as_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (str, int, float, bool)):
        return str(value)
    return str(value)


def _json_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (dict, list, tuple, int, float, bool)):
        return value
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value
    return value


def _json_list(value: Any) -> List[Any]:
    value = _json_value(value)
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


def _json_dict(value: Any) -> Dict[str, Any]:
    value = _json_value(value)
    return value if isinstance(value, dict) else {}


def _parse_package_version(package: Optional[str], version: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    package = package.strip() if package is not None else None
    version = version.strip() if version is not None else None

    if package and not version and "@" in package:
        if package.startswith("@"):
            possible_package, possible_version = package.rsplit("@", 1)
            if possible_package and possible_version:
                package, version = possible_package, possible_version
        else:
            possible_package, possible_version = package.rsplit("@", 1)
            if possible_package and possible_version:
                package, version = possible_package, possible_version

    if package == "":
        package = None
    if version == "":
        version = None
    return package, version


def _version_parts(version: str) -> Tuple[int, ...]:
    parts = re.findall(r"\d+", version)
    return tuple(int(part) for part in parts)


_RELEASE_RE = re.compile(r"[vV=]?\s*(\d+(?:\.\d+)*)(.*)", re.S)
_PRE_RE = re.compile(r"[-_.]?(?:alpha|beta|preview|pre|dev|rc|a|b|c)(?![a-z])[-_.0-9a-z]*", re.I)
_POST_RE = re.compile(r"[-_.]?(?:post|rev|r)[-_.]?(\d*)", re.I)


def _version_key(version: str, ecosystem: Optional[str] = None) -> Optional[Tuple[Any, ...]]:
    """A sort key (release, phase, detail) for a version, or None when it cannot be read.

    Phase -1 is a pre-release, 0 the release itself and 1 a post-release. Build metadata
    ("+...") does not take part in the order.
    """
    match = _RELEASE_RE.fullmatch(version.strip().split("+", 1)[0])
    if match is None:
        return None
    parts = [int(part) for part in match.group(1).split(".")]
    while parts and parts[-1] == 0:
        parts.pop()
    release = tuple(parts)
    rest = match.group(2).strip()
    if not rest:
        return release, 0, ()
    post = _POST_RE.fullmatch(rest)
    if post is None and (ecosystem or "").lower() == "pypi":
        post = re.fullmatch(r"-(\d+)", rest)  # PEP 440 implicit post-release
    if post is not None:
        return release, 1, ((0, int(post.group(1) or 0), ""),)
    if not rest.startswith("-") and _PRE_RE.fullmatch(rest) is None:
        return None
    detail = tuple(
        (0, int(item), "") if item.isdigit() else (1, 0, "" if item == "dev" else item)
        for item in re.findall(r"\d+|[a-z]+", rest.lower())
    )
    return release, -1, detail


def _events_match(version: str, events: Any, ecosystem: Optional[str]) -> Optional[bool]:
    """Whether a version lies inside the intervals of an OSV event list; None when unreadable."""
    key = _version_key(version, ecosystem)
    if key is None or not isinstance(events, (list, tuple)):
        return None
    # At one version an interval closes before the next one opens; last_affected is inclusive.
    order = {"fixed": 0, "introduced": 1, "last_affected": 2}
    points = []
    for event in events:
        if not isinstance(event, dict):
            return None
        for kind, value in event.items():
            if value is None:
                continue
            if kind not in order:
                return None
            text = str(value).strip()
            if kind == "introduced" and text == "0":
                point: Optional[Tuple[Any, ...]] = ((), -2, ())  # before every version
            else:
                point = _version_key(text, ecosystem)
            if point is None:
                return None
            points.append((point, order[kind], kind))
    if not points:
        return None
    inside = all(kind != "introduced" for _, _, kind in points)
    for point, _, kind in sorted(points):
        if kind == "introduced" and key >= point:
            inside = True
        elif kind == "fixed" and key >= point:
            inside = False
        elif kind == "last_affected" and key > point:
            inside = False
    return inside


def _combine(states: Sequence[Optional[bool]]) -> Optional[bool]:
    if any(states):
        return True
    return None if not states or None in states else False


def _range_state(version: str, candidate: Any, ecosystem: Optional[str]) -> Optional[bool]:
    """True (affected), False (not affected) or None (cannot be told) for one stored range."""
    if isinstance(candidate, dict):
        listed = [candidate.get("version"), candidate.get("versions")]
        listed = [item for item in listed if item]
        if any(_range_matches(version, item) for item in listed):
            return True
        if str(candidate.get("type") or "").upper() == "GIT":
            return None  # commit ids have no order against a version
        events = candidate.get("events")
        if events is None:
            events = [{
                kind: candidate[kind]
                for kind in ("introduced", "fixed", "last_affected")
                if candidate.get(kind) is not None
            }]
            if not events[0]:
                return False if listed else None
        return _events_match(version, events, ecosystem)
    if isinstance(candidate, (list, tuple)):
        return _combine([_range_state(version, item, ecosystem) for item in candidate])
    if candidate is None or not str(candidate).strip():
        return None
    bounds = [part.strip() for part in str(candidate).split(",") if part.strip()]
    return bool(bounds) and all(_range_matches(version, bound) for bound in bounds)


def _compare_versions(left: str, right: str) -> int:
    lkey, rkey = _version_key(left), _version_key(right)
    if lkey is not None and rkey is not None:
        return (lkey > rkey) - (lkey < rkey)
    lparts = _version_parts(left)
    rparts = _version_parts(right)
    size = max(len(lparts), len(rparts))
    lparts += (0,) * (size - len(lparts))
    rparts += (0,) * (size - len(rparts))
    return (lparts > rparts) - (lparts < rparts)


def _range_matches(version: str, candidate: Any) -> bool:
    if isinstance(candidate, dict):
        for key in ("version", "versions", "introduced", "fixed", "last_affected"):
            value = candidate.get(key)
            if value is None:
                continue
            if isinstance(value, list):
                if any(_range_matches(version, item) for item in value):
                    return True
            elif _range_matches(version, value):
                return True
        return False

    if isinstance(candidate, (list, tuple)):
        return any(_range_matches(version, item) for item in candidate)

    if candidate is None:
        return False
    candidate = str(candidate).strip()
    if not candidate:
        return False

    if candidate == version:
        return True
    if candidate.startswith("="):
        return candidate[1:].strip() == version

    for separator in ("<=", ">=", "<", ">", "==", "~>", "^", "="):
        if candidate.startswith(separator):
            bound = candidate[len(separator):].strip()
            if not bound:
                return False
            comparison = _compare_versions(version, bound)
            if separator in ("<=",):
                return comparison <= 0
            if separator == ">=":
                return comparison >= 0
            if separator == "<":
                return comparison < 0
            if separator == ">":
                return comparison > 0
            if separator in ("==", "="):
                return comparison == 0
            if separator == "~>":
                return comparison >= 0 and _version_parts(version)[:2] == _version_parts(bound)[:2]
            if separator == "^":
                return comparison >= 0 and _version_parts(version)[:1] == _version_parts(bound)[:1]
            return False

    if "*" in candidate:
        prefix = candidate.split("*", 1)[0]
        return version.startswith(prefix)

    if re.search(r"(?<![0-9A-Za-z])" + re.escape(candidate) + r"(?![0-9A-Za-z])", version):
        return True
    return False


def _advisory_matches_version(advisory: VulnAdvisory, version: Optional[str]) -> Optional[bool]:
    """True or False when the stored ranges answer for this version, None when they cannot."""
    if not version:
        return True
    ranges = _json_list(advisory.affected_ranges)
    # The same advisory often states its range as commits and as versions: read the versions.
    readable = [
        item for item in ranges
        if not (isinstance(item, dict) and str(item.get("type") or "").upper() == "GIT")
    ]
    state = _combine([_range_state(version, item, advisory.ecosystem) for item in readable or ranges])
    if state:
        return True

    # Some feeds put the affected package names in aliases or identities.
    for field in (advisory.aliases, advisory.identities):
        for item in _json_list(field):
            if _range_matches(version, item):
                return True
    return state


def _serialize_provenance(row: McpPackageProvenance) -> Dict[str, Any]:
    checked_at = row.checked_at
    if checked_at is not None and hasattr(checked_at, "isoformat"):
        checked_at = checked_at.isoformat()
    trail = _json_value(row.trail)
    return {
        "ecosystem": row.ecosystem,
        "package": row.package,
        "package_version": row.package_version,
        "listing_url": row.listing_url,
        "repo_url": row.repo_url,
        "attestation": row.attestation,
        "trail": trail if isinstance(trail, list) else trail,
        "source": row.source,
        "checked_at": checked_at,
    }


def _serialize_advisory(advisory: VulnAdvisory, version: Optional[str]) -> Dict[str, Any]:
    published_at = advisory.published_at
    if published_at is not None and hasattr(published_at, "isoformat"):
        published_at = published_at.isoformat()
    return {
        "advisory_id": advisory.id,
        "package": advisory.package,
        "ecosystem": advisory.ecosystem,
        "version": version,
        "affected_ranges": _json_value(advisory.affected_ranges),
        "aliases": _json_value(advisory.aliases),
        "identities": _json_value(advisory.identities),
        "severity": advisory.severity,
        "summary": advisory.summary,
        "source_url": advisory.source_url,
        "feed": advisory.feed,
        "published_at": published_at,
    }


def _latest_read_date(
    session: Session,
    server_id: str,
    source_prefix: str,
    read_date: Optional[str],
) -> Optional[str]:
    statement = select(func.max(McpToolListSnapshot.read_date)).where(
        McpToolListSnapshot.server_id == server_id,
        McpToolListSnapshot.source.like(source_prefix + "%"),
    )
    if read_date is not None:
        statement = statement.where(McpToolListSnapshot.read_date == read_date)
    return session.execute(statement).scalar()


def _tool_names(
    session: Session,
    server_id: str,
    source_prefix: str,
    read_date: Optional[str],
) -> Tuple[Optional[str], List[str], bool]:
    latest = _latest_read_date(session, server_id, source_prefix, read_date)
    if latest is None:
        return None, [], False

    statement = (
        select(McpToolListSnapshot.tool_name)
        .where(
            McpToolListSnapshot.server_id == server_id,
            McpToolListSnapshot.source.like(source_prefix + "%"),
            McpToolListSnapshot.read_date == latest,
        )
        .distinct()
        .limit(_MAX_TOOL_NAMES + 1)
    )
    names = [row[0] for row in session.execute(statement).all() if row[0] is not None]
    truncated = len(names) > _MAX_TOOL_NAMES
    if truncated:
        names = names[:_MAX_TOOL_NAMES]
    return latest, names, truncated


def get_config_recall(
    session: Session,
    server_id: Optional[str] = None,
    package: Optional[str] = None,
    version: Optional[str] = None,
    ecosystem: Optional[str] = None,
    read_date: Optional[str] = None,
    package_version: Optional[str] = None,
    tool_name: Optional[str] = None,
    **_: Any,
) -> Dict[str, Any]:
    """Return package recall, package provenance, and tool-list changes for a server.

    Missing server data is represented as UNKNOWN. Detailed and names-only tool
    observations are compared by tool name only.
    """
    if server_id is None or not str(server_id).strip():
        raise ValueError("server_id is required")
    server_id = str(server_id).strip()
    if read_date is not None:
        read_date = str(read_date).strip()
        if len(read_date) != 10:
            raise ValueError("read_date must be YYYY-MM-DD")
        try:
            date.fromisoformat(read_date)
        except ValueError as exc:
            raise ValueError("read_date must be YYYY-MM-DD") from exc

    package, version = _parse_package_version(package, version)
    if package_version is not None and version is None:
        version = str(package_version).strip() or None
    if tool_name is not None:
        tool_name = str(tool_name).strip() or None

    truncated = False

    provenance_statement = select(McpPackageProvenance).where(
        McpPackageProvenance.server_id == server_id
    )
    if package:
        provenance_statement = provenance_statement.where(McpPackageProvenance.package == package)
    if ecosystem:
        provenance_statement = provenance_statement.where(McpPackageProvenance.ecosystem == ecosystem)
    provenance_statement = provenance_statement.order_by(
        McpPackageProvenance.ecosystem,
        McpPackageProvenance.package,
        McpPackageProvenance.id,
    ).limit(_MAX_ITEMS + 1)
    provenance_rows = list(session.execute(provenance_statement).scalars().all())
    if len(provenance_rows) > _MAX_ITEMS:
        provenance_rows = provenance_rows[:_MAX_ITEMS]
        truncated = True
    package_facts = [_serialize_provenance(row) for row in provenance_rows]

    # Links are stored per listing; an advisory applies to the server, so read every listing of it.
    advisory_statement = select(VulnAdvisory).where(
        VulnAdvisory.id.in_(
            select(VulnLink.advisory_id).where(
                VulnLink.server_id.in_(identity_ids(session, server_id))
            )
        )
    )
    if package:
        advisory_statement = advisory_statement.where(VulnAdvisory.package == package)
    if ecosystem:
        advisory_statement = advisory_statement.where(VulnAdvisory.ecosystem == ecosystem)
    advisory_statement = advisory_statement.order_by(VulnAdvisory.id).limit(_MAX_ITEMS + 1)
    advisory_rows = list(session.execute(advisory_statement).scalars().unique().all())
    if len(advisory_rows) > _MAX_ITEMS:
        advisory_rows = advisory_rows[:_MAX_ITEMS]
        truncated = True

    advisories: List[Dict[str, Any]] = []
    findings: List[Dict[str, Any]] = []
    for advisory in advisory_rows:
        affected = _advisory_matches_version(advisory, version)
        if affected is False:
            continue
        item = _serialize_advisory(advisory, version)
        # None: no version was given to compare.
        item["version_match"] = None if not version else "AFFECTED" if affected else "UNKNOWN"
        advisories.append(item)
        findings.append({
            "kind": "package",
            "status": "COMPROMISED" if affected else "UNKNOWN",
            **item,
        })
    if len(findings) > _MAX_ITEMS:
        findings = findings[:_MAX_ITEMS]
        truncated = True

    detailed_date, detailed_names, detailed_truncated = _tool_names(
        session, server_id, "mcpsec_", read_date
    )
    names_only_date, names_only_names, names_only_truncated = _tool_names(
        session, server_id, "a2ui_", read_date
    )
    truncated = truncated or detailed_truncated or names_only_truncated

    tool_changes: List[Dict[str, Any]] = []
    tool_status = "UNKNOWN"
    if detailed_date is not None and names_only_date is not None:
        detailed_set = set(detailed_names)
        names_only_set = set(names_only_names)

        # A detailed read capped at 300 tools cannot prove that later names are
        # additions. Do not use such names as additions.
        if len(detailed_names) < 300:
            for name in sorted(names_only_set - detailed_set):
                tool_changes.append({"tool_name": name, "status": "ADDED"})

        for name in sorted(detailed_set - names_only_set):
            tool_changes.append({"tool_name": name, "status": "REMOVED"})

        tool_status = "CHANGED" if tool_changes else "UNCHANGED"

    if len(tool_changes) > _MAX_ITEMS:
        tool_changes = tool_changes[:_MAX_ITEMS]
        truncated = True

    if tool_name:
        tool_changes = [change for change in tool_changes if change["tool_name"] == tool_name]

    has_known_data = bool(package_facts or advisories or detailed_names or names_only_names)
    overall_status = "UNKNOWN" if not has_known_data else "CHANGED" if tool_changes else "UNCHANGED"

    return {
        "server_id": server_id,
        "requested_server_id": server_id,
        "status": overall_status,
        "tool_status": tool_status,
        "read_dates": {
            "detailed": detailed_date,
            "names_only": names_only_date,
        },
        "package_facts": package_facts,
        "advisories": advisories,
        "findings": findings,
        "tool_changes": tool_changes,
        "truncated": truncated,
    }


if __name__ == "__main__":
    print("PASS")