"""Data and computation layer for vulnerability-link provenance depth."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry, VulnAdvisory, VulnLink


_BUCKETS = ("none", "single", "multi_advisory", "multi_feed")


def _as_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            return None
    return None


def _row_value(row: Dict[str, Any], *names: str) -> Any:
    for name in names:
        if name in row:
            return row[name]
    return None


def _linked_advisory_ids(row: Dict[str, Any]) -> List[Any]:
    value = _row_value(row, "advisory_id", "advisory", "advisoryId")
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]


def compute_provenance_depth(
    rows: list[dict], advisories: list[dict]
) -> dict:
    """Compute provenance-depth metrics from server/link and advisory rows.

    Each row in ``rows`` represents a server and may contain its vulnerability
    links.  A row without link fields represents a server with no links.
    Advisory details are supplied separately by advisory id.
    """
    advisory_by_id: Dict[Any, Dict[str, Any]] = {}
    for advisory in advisories or []:
        advisory_id = _row_value(advisory, "id", "advisory_id")
        if advisory_id is not None:
            advisory_by_id[advisory_id] = advisory

    servers: Dict[Any, Dict[str, Any]] = {}
    links_by_server: Dict[Any, List[Dict[str, Any]]] = {}

    for row in rows or []:
        server_id = _row_value(row, "server_id", "serverId")
        if server_id is None:
            continue

        server = servers.setdefault(
            server_id,
            {
                "server_id": server_id,
                "name": _row_value(row, "name", "server_name"),
                "risk_tier": _row_value(row, "risk_tier", "riskTier"),
                "links": [],
            },
        )
        if server["name"] is None:
            server["name"] = _row_value(row, "name", "server_name")
        if server["risk_tier"] is None:
            server["risk_tier"] = _row_value(row, "risk_tier", "riskTier")

        row_links = row.get("links")
        if isinstance(row_links, (list, tuple)):
            links = list(row_links)
        else:
            links = []
            advisory_ids = _linked_advisory_ids(row)
            confidence = _as_float(
                _row_value(row, "match_confidence", "confidence")
            )
            linked_at = _row_value(row, "linked_at", "linkedAt")
            basis = _row_value(row, "match_basis", "basis")
            for advisory_id in advisory_ids:
                links.append(
                    {
                        "advisory_id": advisory_id,
                        "match_confidence": confidence,
                        "linked_at": linked_at,
                        "match_basis": basis,
                    }
                )

        for link in links:
            if not isinstance(link, dict):
                continue
            links_by_server.setdefault(server_id, []).append(link)

    now = datetime.now(timezone.utc)
    output: List[Dict[str, Any]] = []

    for server_id, server in servers.items():
        links = links_by_server.get(server_id, [])
        confidences: List[float] = []
        advisory_ids = set()
        feeds = set()
        max_age = 0.0

        for link in links:
            confidence = _as_float(
                _row_value(link, "match_confidence", "confidence")
            )
            if confidence is not None:
                confidences.append(confidence)

            advisory_ids.update(_linked_advisory_ids(link))
            for advisory_id in tuple(advisory_ids):
                advisory = advisory_by_id.get(advisory_id)
                if advisory is None:
                    continue
                feed = _row_value(advisory, "feed", "source")
                if feed is not None:
                    feeds.add(str(feed))

            linked_at = _as_datetime(
                _row_value(link, "linked_at", "linkedAt")
            )
            if linked_at is not None:
                if linked_at.tzinfo is None:
                    linked_at = linked_at.replace(tzinfo=timezone.utc)
                age = (now - linked_at.astimezone(timezone.utc)).total_seconds()
                max_age = max(max_age, max(0.0, age / 86400.0))

        link_count = len(links)
        advisory_count = len(advisory_ids)
        distinct_feeds = len(feeds)

        if link_count == 0:
            depth_bucket = "none"
        elif distinct_feeds > 1:
            depth_bucket = "multi_feed"
        elif advisory_count > 1:
            depth_bucket = "multi_advisory"
        else:
            depth_bucket = "single"

        output.append(
            {
                "server_id": server_id,
                "name": server["name"],
                "risk_tier": server["risk_tier"],
                "link_count": link_count,
                "max_confidence": max(confidences) if confidences else 0.0,
                "mean_confidence": (
                    sum(confidences) / len(confidences)
                    if confidences
                    else 0.0
                ),
                "advisory_count": advisory_count,
                "distinct_feeds": distinct_feeds,
                "max_link_age_days": max_age,
                "depth_bucket": depth_bucket,
            }
        )

    output.sort(key=lambda item: (-item["link_count"], str(item["server_id"])))
    buckets = {bucket: 0 for bucket in _BUCKETS}
    for item in output:
        buckets[item["depth_bucket"]] += 1

    return {
        "total_servers": len(output),
        "buckets": buckets,
        "servers": output,
    }


def fetch_provenance_depth(db: Session, min_links: int = 1) -> dict:
    """Load the real registry, vulnerability links, and advisories and compute."""
    registry_rows = db.execute(select(McpServerRegistry)).scalars().all()
    link_rows = db.execute(select(VulnLink)).scalars().all()
    advisory_rows = db.execute(select(VulnAdvisory)).scalars().all()

    links_by_server: Dict[Any, List[Dict[str, Any]]] = {}
    for link in link_rows:
        links_by_server.setdefault(link.server_id, []).append(
            {
                "advisory_id": link.advisory_id,
                "match_basis": link.match_basis,
                "match_confidence": link.match_confidence,
                "linked_at": link.linked_at,
            }
        )

    rows: List[Dict[str, Any]] = []
    for registry in registry_rows:
        rows.append(
            {
                "server_id": registry.server_id,
                "name": registry.name,
                "risk_tier": registry.risk_tier,
                "links": links_by_server.get(registry.server_id, []),
            }
        )

    for link in link_rows:
        if not any(row["server_id"] == link.server_id for row in rows):
            rows.append(
                {
                    "server_id": link.server_id,
                    "name": None,
                    "risk_tier": None,
                    "links": links_by_server.get(link.server_id, []),
                }
            )

    advisories = [
        {
            "id": advisory.id,
            "severity": advisory.severity,
            "feed": advisory.feed,
            "published_at": advisory.published_at,
        }
        for advisory in advisory_rows
    ]

    result = compute_provenance_depth(rows, advisories)
    if min_links is not None and min_links > 0:
        result["servers"] = [
            server
            for server in result["servers"]
            if server["link_count"] >= min_links
            or server["link_count"] == 0
        ]
        result["total_servers"] = len(result["servers"])
        result["buckets"] = {bucket: 0 for bucket in _BUCKETS}
        for server in result["servers"]:
            result["buckets"][server["depth_bucket"]] += 1
    return result


if __name__ == "__main__":
    _rows = [
        {
            "server_id": "multi",
            "name": "multi",
            "risk_tier": "high",
            "links": [
                {
                    "advisory_id": "a1",
                    "match_confidence": 0.8,
                    "linked_at": datetime.now(timezone.utc),
                },
                {
                    "advisory_id": "a2",
                    "match_confidence": 0.9,
                    "linked_at": datetime.now(timezone.utc),
                },
            ],
        },
        {
            "server_id": "single",
            "name": "single",
            "risk_tier": "medium",
            "links": [
                {
                    "advisory_id": "a1",
                    "match_confidence": 0.7,
                    "linked_at": datetime.now(timezone.utc),
                }
            ],
        },
        {
            "server_id": "empty",
            "name": "empty",
            "risk_tier": "low",
            "links": [],
        },
    ]
    _advisories = [
        {"id": "a1", "feed": "feed-one"},
        {"id": "a2", "feed": "feed-two"},
    ]
    _result = compute_provenance_depth(_rows, _advisories)
    assert _result["total_servers"] == 3
    assert _result["buckets"]["multi_feed"] == 1
    assert _result["buckets"]["none"] == 1
    assert _result["servers"][0]["distinct_feeds"] == 2
    print("PASS")