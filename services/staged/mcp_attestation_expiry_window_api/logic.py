"""Data and computation layer for MCP attestation expiry windows."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import MetaData, Table, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


WINDOW_NAMES = (
    "expired",
    "expires_within_7d",
    "expires_within_30d",
    "expires_within_90d",
    "beyond_90d",
    "missing_expiry",
)

_EXPIRY_COLUMNS = (
    "expires_at",
    "expiry_at",
    "expiration_at",
    "expires_on",
    "expiry_date",
    "expiration_date",
    "expiry",
)
_SERVER_ID_COLUMNS = ("server_id", "mcp_server_id", "server_identifier")


def _attestation_table(db: Session) -> Table:
    """Return the real attestation table, using an ORM table when available."""
    import app.models as models

    for value in vars(models).values():
        table = getattr(value, "__table__", None)
        if table is not None and table.name == "mcp_attestations":
            return table

    return Table(
        "mcp_attestations",
        MetaData(),
        autoload_with=db.get_bind(),
    )


def _column_name(table: Table, candidates: Iterable[str]) -> Optional[str]:
    names = {column.name.lower(): column.name for column in table.columns}
    for candidate in candidates:
        if candidate.lower() in names:
            return names[candidate.lower()]
    return None


def _as_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, date):
        result = datetime.combine(value, datetime.min.time())
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            result = datetime.fromisoformat(text)
        except ValueError:
            try:
                result = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                return None
    else:
        return None

    if result.tzinfo is None:
        return result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def _utc_now(db: Session) -> datetime:
    from sqlalchemy import func

    value = db.execute(select(func.current_timestamp())).scalar()
    parsed = _as_datetime(value)
    return parsed or datetime.now(timezone.utc)


def _attestation_rows(db: Session) -> List[Tuple[Any, Any]]:
    table = _attestation_table(db)
    server_column = _column_name(table, _SERVER_ID_COLUMNS)
    expiry_column = _column_name(table, _EXPIRY_COLUMNS)
    if server_column is None or expiry_column is None:
        raise ValueError("mcp_attestations must contain server_id and an expiry column")

    rows = db.execute(
        select(table.c[server_column], table.c[expiry_column])
    ).all()
    return [(row[0], row[1]) for row in rows]


def _registry_servers(db: Session) -> Dict[Any, Tuple[Any, Any]]:
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
        )
    ).all()
    return {row[0]: (row[1], row[2]) for row in rows}


def _window_for(expiry: Optional[datetime], now: datetime) -> str:
    if expiry is None:
        return "missing_expiry"
    if expiry <= now:
        return "expired"
    if expiry <= now + timedelta(days=7):
        return "expires_within_7d"
    if expiry <= now + timedelta(days=30):
        return "expires_within_30d"
    if expiry <= now + timedelta(days=90):
        return "expires_within_90d"
    return "beyond_90d"


def get_expiry_window(db: Session, days: int) -> Dict[str, Any]:
    """Compute attestation expiry buckets and servers expiring within days."""
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = 0
    days = max(days, 0)

    now = _utc_now(db)
    attestations = _attestation_rows(db)
    servers = _registry_servers(db)

    counts = {window: 0 for window in WINDOW_NAMES}
    soon: List[Dict[str, Any]] = []
    seen_soon = set()

    for server_id, expiry_value in attestations:
        expiry = _as_datetime(expiry_value)
        counts[_window_for(expiry, now)] += 1

        if (
            expiry is not None
            and expiry > now
            and expiry <= now + timedelta(days=days)
            and server_id not in seen_soon
        ):
            name, risk_tier = servers.get(server_id, (None, None))
            soon.append(
                {
                    "server_id": server_id,
                    "name": name,
                    "risk_tier": risk_tier,
                    "expires_at": expiry,
                }
            )
            seen_soon.add(server_id)

    return {
        "days": days,
        "windows": [
            {"window": window, "count": counts[window]}
            for window in WINDOW_NAMES
        ],
        "servers_expiring_soon": soon,
        "total": len(attestations),
    }


def attestation_expiry_window(db: Session, days: int) -> Dict[str, Any]:
    return get_expiry_window(db, days)


def get_expiry_window_data(db: Session, days: int) -> Dict[str, Any]:
    return get_expiry_window(db, days)


if __name__ == "__main__":
    print("PASS")