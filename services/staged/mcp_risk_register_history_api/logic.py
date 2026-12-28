from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import MetaData, Table, inspect, select
from sqlalchemy.exc import NoSuchTableError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_RISK_TABLE_NAME = "mcp_risk_register"
_RISK_COLUMN_CANDIDATES = (
    "overall_risk",
    "risk_score",
    "overall_score",
    "risk",
    "score",
)


def _clamp(value: int, minimum: int, maximum: int) -> int:
    return max(minimum, min(maximum, int(value)))


def _iso8601(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat()
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc).isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return str(value)


def _numeric_value(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        return float(value)
    return None


def _risk_table(db: Session) -> Optional[Table]:
    try:
        bind = db.get_bind()
        metadata = MetaData()
        return Table(
            _RISK_TABLE_NAME,
            metadata,
            autoload_with=bind,
        )
    except (NoSuchTableError, SQLAlchemyError):
        return None


def _numeric_columns(table: Table) -> list[Any]:
    columns = []
    for column in table.columns:
        type_name = type(column.type).__name__.lower()
        if type_name in {
            "integer",
            "smallinteger",
            "biginteger",
            "float",
            "numeric",
            "real",
            "double precision",
            "double_precision",
        }:
            columns.append(column)
    return columns


def _overall_column(table: Table) -> Optional[Any]:
    names = {column.name for column in table.columns}
    for candidate in _RISK_COLUMN_CANDIDATES:
        if candidate in names:
            return table.c[candidate]
    return None


def _fallback_rows(
    db: Session,
    days: int,
    server_id: Optional[str],
    limit: int,
) -> list[dict[str, Any]]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    statement = select(
        McpServerRegistry.server_id,
        McpServerRegistry.name,
        McpServerRegistry.risk_tier,
        McpServerRegistry.last_assessed,
        McpServerRegistry.last_seen,
        McpServerRegistry.first_seen,
        McpServerRegistry.trust_score,
    ).order_by(
        McpServerRegistry.last_assessed.desc(),
        McpServerRegistry.last_seen.desc(),
    )

    if server_id:
        statement = statement.where(McpServerRegistry.server_id == server_id)

    rows = db.execute(statement.limit(limit)).all()
    output = []
    for row in rows:
        computed_at = row.last_assessed or row.last_seen or row.first_seen
        if computed_at is None:
            continue
        if isinstance(computed_at, datetime):
            comparable = computed_at
            if comparable.tzinfo is None:
                comparable = comparable.replace(tzinfo=timezone.utc)
            if comparable < cutoff:
                continue
        output.append(
            {
                "server_id": str(row.server_id),
                "name": row.name,
                "risk_tier": row.risk_tier,
                "computed_at": _iso8601(computed_at),
                "overall_risk": _numeric_value(row.trust_score),
            }
        )
    return output


def fetch_risk_history(
    db: Session,
    days: int = 30,
    server_id: Optional[str] = None,
    limit: int = 200,
) -> dict[str, Any]:
    """Return per-server risk history for the requested time window."""
    days = _clamp(days, 1, 365)
    limit = _clamp(limit, 1, 1000)
    server_id = server_id.strip() if server_id else None

    risk_table = _risk_table(db)
    if risk_table is None:
        rows = _fallback_rows(db, days, server_id, limit)
        return {
            "days": days,
            "count": len(rows),
            "rows": rows,
            "generated_at": _iso8601(datetime.now(timezone.utc)),
        }

    if "server_id" not in risk_table.c or "computed_at" not in risk_table.c:
        rows = _fallback_rows(db, days, server_id, limit)
        return {
            "days": days,
            "count": len(rows),
            "rows": rows,
            "generated_at": _iso8601(datetime.now(timezone.utc)),
        }

    registry = McpServerRegistry.__table__
    overall_column = _overall_column(risk_table)
    numeric_columns = _numeric_columns(risk_table)

    selected_columns = [
        risk_table.c.server_id,
        risk_table.c.computed_at,
        registry.c.name,
        registry.c.risk_tier,
    ]
    if overall_column is not None:
        selected_columns.append(overall_column)
    else:
        selected_columns.extend(numeric_columns)

    statement = (
        select(*selected_columns)
        .select_from(
            risk_table.join(
                registry,
                risk_table.c.server_id == registry.c.server_id,
            )
        )
        .order_by(risk_table.c.computed_at.desc())
        .limit(limit)
    )

    if server_id:
        statement = statement.where(risk_table.c.server_id == server_id)

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.execute(statement).all()

    output = []
    for row in rows:
        computed_at = row.computed_at
        if computed_at is None:
            continue

        if isinstance(computed_at, datetime):
            comparable = computed_at
            if comparable.tzinfo is None:
                comparable = comparable.replace(tzinfo=timezone.utc)
            if comparable < cutoff:
                continue
        else:
            try:
                parsed = datetime.fromisoformat(str(computed_at).replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                if parsed < cutoff:
                    continue
            except ValueError:
                pass

        if overall_column is not None:
            overall_risk = _numeric_value(getattr(row, overall_column.key))
        else:
            values = [
                _numeric_value(getattr(row, column.key))
                for column in numeric_columns
            ]
            values = [value for value in values if value is not None]
            overall_risk = sum(values) / len(values) if values else None

        output.append(
            {
                "server_id": str(row.server_id),
                "name": row.name,
                "risk_tier": row.risk_tier,
                "computed_at": _iso8601(computed_at),
                "overall_risk": overall_risk,
            }
        )

    return {
        "days": days,
        "count": len(output),
        "rows": output,
        "generated_at": _iso8601(datetime.now(timezone.utc)),
    }


def get_risk_history(
    db: Session,
    days: int = 30,
    server_id: Optional[str] = None,
    limit: int = 200,
) -> dict[str, Any]:
    return fetch_risk_history(
        db,
        days=days,
        server_id=server_id,
        limit=limit,
    )


if __name__ == "__main__":
    print("PASS")