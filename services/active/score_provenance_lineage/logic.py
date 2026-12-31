"""Which model scored a server, when, and whether that score is getting old.

Reads one server's rows (indexed on server_id). Publishes only what the public page
would: model versions outside the serving allowlist are left out, and a server in the
held-back payments pool shows no tier and no models.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpLlmAxisScore, McpServerRegistry
from served_tier import is_hidden, published_tier
from serving_model_allowlist import serving_model_allowlist


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def score_provenance_lineage(
    db: Session,
    server_id: str,
    stale_days: int = 30,
) -> Optional[Dict[str, Any]]:
    """Score provenance for one server, newest model first. None if the server is unknown.

    `stale` is about the newest score only: a server re-scored yesterday is not stale
    because an older model's rows are still on file."""
    server = db.get(McpServerRegistry, server_id)
    if server is None:
        return None
    # An alias listing answers with its canonical, as GET /api/verdict/{id} does (r11-327: on
    # prod 2026-12-28 this route served alias listings their own rows while /api/verdict answered
    # with the canonical). _answering_id is pool-safe (a held-back pool alias of a plain canonical
    # answers as itself) and the held-back check below runs on the listing that answers. An alias
    # of an unscored canonical gets the canonical's empty answer, never its own stale rows.
    # IDENTITY_RESOLVE=0 restores per-listing answers.
    from verdict_breakdown_api import _answering_id   # late: that module is heavy
    requested = server_id
    server_id = _answering_id(db, server_id)
    if server_id != requested:
        canon = db.get(McpServerRegistry, server_id)
        if canon is None:          # canonical row vanished between reads: answer as the listing
            server_id = requested
        else:
            server = canon

    query = select(McpLlmAxisScore).where(McpLlmAxisScore.server_id == server_id)
    allowlist = serving_model_allowlist()
    if allowlist is not None:
        query = query.where(McpLlmAxisScore.model_version.in_(allowlist))

    groups: Dict[Tuple[str, Optional[str]], List[McpLlmAxisScore]] = {}
    for row in db.execute(query).scalars():
        groups.setdefault((row.model_version, row.decision_rule_version), []).append(row)

    def newest(rows: List[McpLlmAxisScore]) -> Optional[datetime]:
        return max((t for t in (_as_utc(r.scored_at) for r in rows) if t), default=None)

    # Same order as verdict_breakdown_api._latest_model_version: newest score, undated
    # rows last, ties broken on model_version.
    ordered = sorted(
        ((version, rule, newest(rows), rows) for (version, rule), rows in groups.items()),
        key=lambda g: (g[2] is not None, g[2] or datetime.min.replace(tzinfo=timezone.utc), g[0]),
        reverse=True,
    )

    result: Dict[str, Any] = {
        "server_id": server_id,
        "risk_tier": None,
        "under_recalibration": False,
        "stale": False,
        "stale_days": stale_days,
        "models": [],
        "requested_server_id": requested if requested != server_id else None,
    }
    served_version = ordered[0][0] if ordered else None
    if is_hidden(server.name, server.description, server.url, served_version):
        # The hold hides the model's labels; the tier a standing public record states still shows.
        from app.rating_view import record_tier
        result["risk_tier"] = record_tier(db, server_id)
        result["under_recalibration"] = result["risk_tier"] is None
        return result
    if not ordered:
        from app.rating_view import record_tier
        result["risk_tier"] = record_tier(db, server_id)      # a public report needs no score beneath it
        return result

    labels = {
        row.axis_name: row.label
        for version, _rule, _at, rows in ordered if version == served_version
        for row in rows if row.label
    }
    from app.rating_view import gate_for, published
    gate = gate_for(db, server, labels)
    result["risk_tier"] = published(db, server, labels, published_tier(server.url, server.name, labels, gate))[0]
    latest = ordered[0][2]
    result["stale"] = latest is not None and latest < (
        datetime.now(timezone.utc) - timedelta(days=stale_days))
    result["models"] = [
        {
            "model_version": version,
            "decision_rule_version": rule,
            "axis_count": len(rows),
            "last_scored_at": at.isoformat() if at else None,
        }
        for version, rule, at, rows in ordered
    ]
    return result
