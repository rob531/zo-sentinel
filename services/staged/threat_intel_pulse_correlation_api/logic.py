"""Logic layer for threat-intel pulse correlation.

Reads the real application tables through the application SQLAlchemy session
and computes pulse-level indicator and registry-server correlations.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional, Set

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, ThreatIntelRef


def _as_text(value: Any) -> str:
    """Convert a registry or indicator value to comparison text."""
    if value is None:
        return ""
    return str(value).strip().lower()


def _timestamp_text(value: Any) -> Optional[str]:
    """Return a stable string representation of a pulse timestamp."""
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _timestamp_key(value: Any) -> str:
    """Return a sortable timestamp key."""
    text = _timestamp_text(value)
    return text or ""


def get_pulse_correlation(db: Session) -> Dict[str, Any]:
    """Correlate threat-intel pulses with scored MCP registry servers.

    A registry server matches a pulse when its URL or name occurs in one of
    the pulse's indicator values. The response includes every pulse present
    in ``threat_intel_refs``, including pulses with no registry matches.
    """
    indicator_rows = db.execute(select(ThreatIntelRef)).scalars().all()
    registry_rows = db.execute(select(McpServerRegistry)).scalars().all()

    pulses: Dict[str, Dict[str, Any]] = {}
    matched_server_ids: Dict[str, Set[str]] = {}
    tier_by_server: Dict[str, Dict[str, str]] = {}

    for server in registry_rows:
        server_id = str(server.server_id)
        tier_by_server[server_id] = {
            "url": _as_text(server.url),
            "name": _as_text(server.name),
        }

    for row in indicator_rows:
        pulse_id = str(row.pulse_id)
        pulse = pulses.setdefault(
            pulse_id,
            {
                "pulse_id": pulse_id,
                "pulse_name": row.pulse_name or "",
                "indicators": 0,
                "indicator_types": 0,
                "aggregators": 0,
                "matched_servers": 0,
                "tier_mix": {"low": 0, "medium": 0, "high": 0},
                "latest_pulse_created": None,
            },
        )

        pulse["indicators"] += 1
        if row.indicator_type:
            pulse["_indicator_types"] = pulse.get("_indicator_types", set())
            pulse["_indicator_types"].add(str(row.indicator_type))
        if bool(row.is_aggregator):
            pulse["aggregators"] += 1

        pulse_created = _timestamp_text(row.pulse_created)
        if pulse_created is not None:
            current_latest = pulse.get("latest_pulse_created")
            if current_latest is None or _timestamp_key(row.pulse_created) > _timestamp_key(current_latest):
                pulse["latest_pulse_created"] = pulse_created

        indicator_value = _as_text(row.indicator_value)
        if not indicator_value:
            continue

        for server_id, fields in tier_by_server.items():
            if (
                fields["url"]
                and fields["url"] in indicator_value
            ) or (
                fields["name"]
                and fields["name"] in indicator_value
            ):
                matched_server_ids.setdefault(pulse_id, set()).add(server_id)

    for pulse_id, pulse in pulses.items():
        pulse["indicator_types"] = len(pulse.pop("_indicator_types", set()))
        matched = matched_server_ids.get(pulse_id, set())
        pulse["matched_servers"] = len(matched)

        for server_id in matched:
            server = next(
                (item for item in registry_rows if str(item.server_id) == server_id),
                None,
            )
            if server is None:
                continue
            tier = str(server.risk_tier or "").strip().lower()
            if tier in pulse["tier_mix"]:
                pulse["tier_mix"][tier] += 1

    output_pulses: List[Dict[str, Any]] = []
    for pulse in pulses.values():
        output_pulses.append(
            {
                "pulse_id": pulse["pulse_id"],
                "pulse_name": pulse["pulse_name"],
                "indicators": pulse["indicators"],
                "indicator_types": pulse["indicator_types"],
                "aggregators": pulse["aggregators"],
                "matched_servers": pulse["matched_servers"],
                "tier_mix": pulse["tier_mix"],
                "latest_pulse_created": pulse["latest_pulse_created"],
            }
        )

    output_pulses.sort(key=lambda item: item["pulse_id"])
    return {
        "pulses": output_pulses,
        "totals": {
            "pulses": len(output_pulses),
            "indicators": sum(pulse["indicators"] for pulse in output_pulses),
        },
    }


# A small router is included so the logic module can be mounted directly by
# applications that expose the service from this file.
router = APIRouter(prefix="/api")


@router.get("/threat-intel/pulse-correlation")
def pulse_correlation_endpoint(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return get_pulse_correlation(db)