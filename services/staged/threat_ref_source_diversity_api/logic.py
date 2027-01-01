"""Read-only computation of threat-reference source diversity."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Iterable

from sqlalchemy import MetaData, Table, inspect, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, ThreatIntelRef


_SERVER_KEYS = ("server_id", "serverId")
_NAME_KEYS = ("server_name", "name", "serverName")
_RISK_KEYS = ("risk_tier", "riskTier")
_REF_LIST_KEYS = ("refs", "references", "threat_refs")


def _text(value: Any) -> str | None:
    if value is None:
        return None
    value = str(value)
    return value if value else None


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _server_id(value: Any) -> str | None:
    if isinstance(value, dict):
        for key in _SERVER_KEYS:
            if key in value:
                return _text(value[key])
        return None
    return _text(value)


def _ref_server_ids(ref: dict[str, Any]) -> list[str]:
    ids: list[str] = []
    for key in (
        "server_id",
        "serverId",
        "associated_server_id",
        "associatedServerId",
    ):
        value = ref.get(key)
        if value is not None:
            sid = _text(value)
            if sid and sid not in ids:
                ids.append(sid)

    for key in ("server_ids", "serverIds", "associated_server_ids", "associatedServerIds"):
        value = ref.get(key)
        if isinstance(value, (list, tuple, set)):
            for item in value:
                sid = _text(item)
                if sid and sid not in ids:
                    ids.append(sid)

    nested = ref.get("server")
    if isinstance(nested, dict):
        sid = _server_id(nested)
        if sid and sid not in ids:
            ids.append(sid)
    return ids


def _metadata(ref: dict[str, Any]) -> tuple[str | None, str | None]:
    name = None
    tier = None
    for key in _NAME_KEYS:
        if ref.get(key) is not None:
            name = _text(ref[key])
            break
    for key in _RISK_KEYS:
        if ref.get(key) is not None:
            tier = _text(ref[key])
            break
    nested = ref.get("server")
    if isinstance(nested, dict):
        if name is None:
            for key in _NAME_KEYS:
                if nested.get(key) is not None:
                    name = _text(nested[key])
                    break
        if tier is None:
            for key in _RISK_KEYS:
                if nested.get(key) is not None:
                    tier = _text(nested[key])
                    break
    return name, tier


def _source(ref: dict[str, Any]) -> str | None:
    value = ref.get("source")
    return _text(value)


def _aggregator(ref: dict[str, Any]) -> bool:
    value = ref.get("is_aggregator")
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y"}
    return bool(value)


def _pulse(ref: dict[str, Any]) -> str | None:
    value = ref.get("pulse_id")
    if value is None:
        value = ref.get("pulse_name")
    return _text(value)


def _fetched_at(ref: dict[str, Any]) -> Any:
    return ref.get("fetched_at")


def _reference_rows(
    refs: Iterable[dict[str, Any]],
) -> Iterable[tuple[dict[str, Any], dict[str, Any]]]:
    """Yield (reference, owner) pairs, accepting both flat and grouped inputs."""
    for item in refs:
        if not isinstance(item, dict):
            continue
        nested_values = None
        for key in _REF_LIST_KEYS:
            candidate = item.get(key)
            if isinstance(candidate, (list, tuple)):
                nested_values = candidate
                break
        if nested_values is not None:
            for nested in nested_values:
                if isinstance(nested, dict):
                    merged = dict(nested)
                    for key in ("server_id", "serverId", "server", "name", "server_name", "risk_tier", "riskTier"):
                        if key not in merged and key in item:
                            merged[key] = item[key]
                    yield merged, item
        else:
            yield item, {}


def _band(distinct_sources: int, ref_count: int) -> str:
    if ref_count == 0 or distinct_sources == 0:
        return "none"
    if distinct_sources == 1:
        return "single_source"
    return "multi_source"


def compute_source_diversity(
    refs: list[dict[str, Any]],
    assoc_server_ids: set[str],
    source: str | None = None,
) -> dict[str, Any]:
    """Compute per-server reference breadth from already-loaded references."""
    server_ids: set[str] = {sid for sid in assoc_server_ids if sid is not None}
    names: dict[str, str | None] = {}
    tiers: dict[str, str | None] = {}
    first_seen: dict[str, Any] = {}
    counts: dict[str, int] = {}
    sources: dict[str, set[str]] = {}
    pulses: dict[str, set[str]] = {}
    aggregators: dict[str, int] = {}
    last_fetched: dict[str, Any] = {}
    seen_refs: dict[str, set[str]] = {}

    for ref, owner in _reference_rows(refs):
        owner_ids = _ref_server_ids(owner)
        ref_ids = _ref_server_ids(ref)
        ids = ref_ids or owner_ids
        if not ids:
            continue

        name, tier = _metadata(ref)
        if name is None:
            name, tier = _metadata(owner)
        ref_source = _source(ref)
        if source is not None and ref_source != source:
            continue

        ref_key = _text(ref.get("id"))
        if ref_key is None:
            ref_key = "|".join(
                str(ref.get(key, ""))
                for key in ("indicator_type", "indicator_value", "pulse_id", "source")
            )

        for sid in ids:
            server_ids.add(sid)
            if name is not None:
                names[sid] = name
            if tier is not None:
                tiers[sid] = tier
            seen = seen_refs.setdefault(sid, set())
            if ref_key in seen:
                continue
            seen.add(ref_key)
            counts[sid] = counts.get(sid, 0) + 1
            if ref_source:
                sources.setdefault(sid, set()).add(ref_source)
            pulse = _pulse(ref)
            if pulse:
                pulses.setdefault(sid, set()).add(pulse)
            if _aggregator(ref):
                aggregators[sid] = aggregators.get(sid, 0) + 1
            fetched = _fetched_at(ref)
            if fetched is not None:
                current = last_fetched.get(sid)
                if current is None or str(fetched) > str(current):
                    last_fetched[sid] = fetched
                current_first = first_seen.get(sid)
                if current_first is None or str(fetched) < str(current_first):
                    first_seen[sid] = fetched

    servers: list[dict[str, Any]] = []
    for sid in sorted(server_ids):
        ref_count = counts.get(sid, 0)
        distinct_sources = len(sources.get(sid, set()))
        aggregator_count = aggregators.get(sid, 0)
        score = round(distinct_sources / (1 + aggregator_count), 3)
        servers.append(
            {
                "server_id": sid,
                "name": names.get(sid),
                "risk_tier": tiers.get(sid),
                "ref_count": ref_count,
                "distinct_sources": distinct_sources,
                "distinct_pulses": len(pulses.get(sid, set())),
                "aggregator_ref_count": aggregator_count,
                "first_seen": _iso(first_seen.get(sid)),
                "last_fetched": _iso(last_fetched.get(sid)),
                "diversity_score": score,
                "diversity_band": _band(distinct_sources, ref_count),
            }
        )

    bands = {"none": 0, "single_source": 0, "multi_source": 0}
    for server in servers:
        bands[server["diversity_band"]] += 1
    return {"total_servers": len(servers), "bands": bands, "servers": servers}


def _association_table(db: Session) -> Table | None:
    try:
        metadata = MetaData()
        return Table(
            "mcp_threat_associations",
            metadata,
            autoload_with=db.get_bind(),
        )
    except (SQLAlchemyError, OSError):
        return None


def _association_rows(db: Session) -> list[dict[str, Any]]:
    table = _association_table(db)
    if table is None:
        return []
    try:
        return [dict(row) for row in db.execute(select(table)).mappings().all()]
    except SQLAlchemyError:
        return []


def _association_ref_id(row: dict[str, Any]) -> str | None:
    for key in (
        "threat_ref_id",
        "threat_intel_ref_id",
        "intel_ref_id",
        "ref_id",
        "reference_id",
    ):
        if key in row:
            return _text(row[key])
    return None


def _association_ref_value(row: dict[str, Any]) -> tuple[str | None, str | None]:
    indicator_type = _text(row.get("indicator_type"))
    indicator_value = _text(row.get("indicator_value"))
    return indicator_type, indicator_value


def _load_refs(db: Session, source: str | None) -> list[dict[str, Any]]:
    stmt = select(ThreatIntelRef)
    if source is not None:
        stmt = stmt.where(ThreatIntelRef.source == source)
    rows = db.execute(stmt).scalars().all()
    return [
        {
            "id": row.id,
            "indicator_type": row.indicator_type,
            "indicator_value": row.indicator_value,
            "pulse_id": row.pulse_id,
            "pulse_name": row.pulse_name,
            "is_aggregator": row.is_aggregator,
            "source": row.source,
            "source_url": row.source_url,
            "fetched_at": row.fetched_at,
        }
        for row in rows
    ]


def _server_rows(db: Session) -> list[McpServerRegistry]:
    return list(
        db.execute(
            select(McpServerRegistry).order_by(McpServerRegistry.server_id)
        ).scalars().all()
    )


def get_source_diversity(db: Session, source: str | None = None) -> dict[str, Any]:
    """Load the real registry, references, and associations and compute diversity."""
    servers = _server_rows(db)
    refs = _load_refs(db, source)
    association_rows = _association_rows(db)

    ref_ids = {_text(ref.get("id")) for ref in refs}
    server_ids: set[str] = set()
    ref_to_servers: dict[str, set[str]] = {}
    value_to_servers: dict[tuple[str | None, str | None], set[str]] = {}

    for row in association_rows:
        sid = _text(row.get("server_id"))
        if sid:
            server_ids.add(sid)
        ref_id = _association_ref_id(row)
        if ref_id and sid and (ref_ids is None or ref_id in ref_ids):
            ref_to_servers.setdefault(ref_id, set()).add(sid)
        indicator_type, indicator_value = _association_ref_value(row)
        if sid and (indicator_type is not None or indicator_value is not None):
            value_to_servers.setdefault((indicator_type, indicator_value), set()).add(sid)

    enriched: list[dict[str, Any]] = []
    for ref in refs:
        ref_id = _text(ref.get("id"))
        linked = set(ref_to_servers.get(ref_id or "", set()))
        linked.update(
            value_to_servers.get(
                (_text(ref.get("indicator_type")), _text(ref.get("indicator_value"))),
                set(),
            )
        )
        item = dict(ref)
        item["server_ids"] = sorted(linked)
        enriched.append(item)

    for server in servers:
        sid = _text(server.server_id)
        if not sid:
            continue
        enriched.append(
            {
                "_server_placeholder": True,
                "server_id": sid,
                "name": server.name,
                "risk_tier": server.risk_tier,
                "first_seen": server.first_seen,
            }
        )

    # Placeholder rows carry registry metadata but are not threat references.
    filtered: list[dict[str, Any]] = []
    for item in enriched:
        if item.get("_server_placeholder"):
            continue
        filtered.append(item)

    result = compute_source_diversity(filtered, server_ids | {s for s in server_ids}, source=None)
    # Apply registry metadata and registry first_seen to rows without references.
    by_id = {_text(s.server_id): s for s in servers}
    for row in result["servers"]:
        server = by_id.get(row["server_id"])
        if server is None:
            continue
        if row.get("name") is None:
            row["name"] = server.name
        if row.get("risk_tier") is None:
            row["risk_tier"] = server.risk_tier
        if row.get("first_seen") is None and server.first_seen is not None:
            row["first_seen"] = _iso(server.first_seen)
    return result


load_source_diversity = get_source_diversity
fetch_source_diversity = get_source_diversity


__all__ = [
    "compute_source_diversity",
    "fetch_source_diversity",
    "get_source_diversity",
    "load_source_diversity",
]