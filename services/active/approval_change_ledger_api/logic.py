"""logic.py -- data/computation layer for approval_change_ledger_api.

Provides a single public entry point `get_approval_change_ledger` that
compares tool‑list snapshots for a server and returns a diff together with
a signed‑approval receipt (handshake reading).  All queries are performed
with SQLAlchemy ORM over the real application models; no in‑memory stubs
are used.
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.models import (
    McpToolListSnapshot,
    McpHandshakeReading,
)
from app.rating_view import reading_listing


def _validate_date(date_str: str) -> str:
    """Validate a YYYY‑MM‑DD string; raise ValueError if malformed."""
    if len(date_str) != 10:
        raise ValueError(f"date '{date_str}' is not 10 characters")
    try:
        datetime.strptime(date_str, "%Y-%m-%d")
    except Exception as exc:
        raise ValueError(f"date '{date_str}' is not a valid YYYY‑MM‑DD") from exc
    return date_str


def _snapshot_map(
    rows: List[McpToolListSnapshot],
) -> Dict[str, Dict[str, McpToolListSnapshot]]:
    """
    Return a mapping ``read_date -> {tool_name -> row}`` for the supplied rows.
    """
    out: Dict[str, Dict[str, McpToolListSnapshot]] = {}
    for row in rows:
        out.setdefault(row.read_date, {})[row.tool_name] = row
    return out


def _diff_snapshots(
    earlier: Dict[str, McpToolListSnapshot],
    later: Dict[str, McpToolListSnapshot],
) -> tuple[List[str], List[str], List[str]]:
    """
    Compute added, removed and changed tool names between two snapshots.

    *added* – present only in ``later``.
    *removed* – present only in ``earlier``.
    *changed* – present in both and, when both rows are detailed
                (description not NULL), any of description, param_names
                or annotations differ.
    """
    earlier_names = set(earlier.keys())
    later_names = set(later.keys())

    added = sorted(later_names - earlier_names)
    removed = sorted(earlier_names - later_names)

    changed: List[str] = []
    common = earlier_names & later_names
    for name in sorted(common):
        e_row = earlier[name]
        l_row = later[name]

        # If either side lacks a description we treat it as a names‑only row;
        # such rows never contribute to a “changed” finding.
        if e_row.description is None or l_row.description is None:
            continue

        if (
            e_row.description != l_row.description
            or e_row.param_names != l_row.param_names
            or e_row.annotations != l_row.annotations
        ):
            changed.append(name)

    return added, removed, changed


def _capped(snapshot: Dict[str, McpToolListSnapshot]) -> bool:
    """True when a reading is a detailed one cut off at the 300-tool cap."""
    rows = list(snapshot.values())
    return len(rows) >= 300 and all((row.source or "").startswith("mcpsec_") for row in rows)


def _truncate_list(lst: List[str], limit: int = 200) -> tuple[List[str], bool]:
    """Return at most ``limit`` items and a flag indicating truncation."""
    if len(lst) > limit:
        return lst[:limit], True
    return lst, False


def _latest_handshake(db: Session, server_id: str) -> Optional[Dict]:
    """Fetch the most recent handshake reading for the server."""
    stmt = (
        select(McpHandshakeReading)
        .where(McpHandshakeReading.server_id == server_id)
        .order_by(McpHandshakeReading.read_date.desc())
        .limit(1)
    )
    row = db.execute(stmt).scalar_one_or_none()
    if row is None:
        return None
    return {
        "read_date": row.read_date,
        "init_status": row.init_status,
        "tools_status": row.tools_status,
        "tool_count": row.tool_count,
        "tools_sha256": row.tools_sha256,
        "source": row.source,
        "observed_at": (
            row.observed_at.isoformat()
            if isinstance(row.observed_at, datetime)
            else str(row.observed_at)
        ),
    }


def _tool_list_unread(handshake: Dict) -> bool:
    """True when the handshake recorded an answer other than 200 for the tool list."""
    answer = handshake["tools_status"]
    if answer is None:
        answer = handshake["init_status"]
    return answer is not None and answer != 200


def get_approval_change_ledger(
    db: Session,
    server_id: str,
    since: Optional[str] = None,
) -> Dict:
    """
    Return a diff of tool‑list snapshots for ``server_id``.

    Parameters
    ----------
    db:
        SQLAlchemy session (provided by FastAPI dependency).
    server_id:
        Identifier of the server whose change ledger is requested.
    since:
        Optional YYYY‑MM‑DD string.  If supplied the diff is computed
        between the snapshot taken on that date (if it exists) and the
        most recent later snapshot.  If omitted the diff is between the
        two most recent snapshots.  A newer handshake that recorded zero
        tools counts as the most recent (empty) snapshot; it leaves no
        snapshot rows of its own.

    Returns
    -------
    dict
        ``{
            "status": "UNKNOWN" | "UNCHANGED" | "CHANGED",
            "added": [...],
            "removed": [...],
            "changed": [...],
            "receipt": {...} | None,
            "compared": {"earlier": date, "later": date | None},
            "not_comparable": [...] (optional, reasons),
            "truncated": bool (optional, present only when any list was cut)
        }``

    Raises
    ------
    ValueError
        If ``since`` is present but not a valid YYYY‑MM‑DD string.
    """
    # ------------------------------------------------------------------
    # Validate ``since`` if provided.
    # ------------------------------------------------------------------
    if since is not None:
        _validate_date(since)
    # Readings are stored per listing: every listing of a server answers with the same one's.
    server_id = reading_listing(db, server_id, McpToolListSnapshot, read_date=since)

    # ------------------------------------------------------------------
    # Load all snapshots for the server (single query, filtered by server_id).
    # ------------------------------------------------------------------
    stmt = select(McpToolListSnapshot).where(
        McpToolListSnapshot.server_id == server_id
    )
    rows = db.execute(stmt).scalars().all()

    if not rows:
        # No snapshots at all – the server is unknown to the ledger.
        return {"status": "UNKNOWN"}

    # ------------------------------------------------------------------
    # Organise rows by read_date.
    # ------------------------------------------------------------------
    snapshots_by_date = _snapshot_map(rows)
    sorted_dates = sorted(snapshots_by_date.keys())

    # ------------------------------------------------------------------
    # Fetch the latest handshake receipt (may be None). When it is newer than
    # every snapshot it is the latest word on the tool list.
    # ------------------------------------------------------------------
    receipt = _latest_handshake(db, server_id)
    not_comparable: List[str] = []
    if receipt is not None and receipt["read_date"] > sorted_dates[-1]:
        if receipt["tools_status"] == 200 and receipt["tool_count"] == 0:
            snapshots_by_date[receipt["read_date"]] = {}
            sorted_dates.append(receipt["read_date"])
        elif _tool_list_unread(receipt):
            not_comparable.append(
                f"current tool list: it could not be read on {receipt['read_date']}"
            )

    # ------------------------------------------------------------------
    # Determine the two dates to compare.
    # ------------------------------------------------------------------
    if since:
        if since not in snapshots_by_date:
            # ``since`` date not present – treat as unknown.
            return {"status": "UNKNOWN"}
        earlier_date = since
        # The most recent later date, if any.
        later_date = sorted_dates[-1] if sorted_dates[-1] > since else None
    else:
        # No explicit ``since`` – compare the two most recent dates.
        if len(sorted_dates) >= 2:
            earlier_date, later_date = sorted_dates[-2], sorted_dates[-1]
        else:
            earlier_date, later_date = sorted_dates[-1], None

    if later_date is None:
        # Nothing to compare with: neither a change nor its absence is established.
        not_comparable.append(
            "only one reading" if len(sorted_dates) == 1
            else "no reading later than the since date"
        )
        return {
            "status": "UNKNOWN",
            "added": [],
            "removed": [],
            "changed": [],
            "receipt": receipt,
            "compared": {"earlier": earlier_date, "later": None},
            "not_comparable": not_comparable,
        }

    earlier_snapshot = snapshots_by_date[earlier_date]
    later_snapshot = snapshots_by_date[later_date]

    # ------------------------------------------------------------------
    # Compute diff.
    # ------------------------------------------------------------------
    added, removed, changed = _diff_snapshots(earlier_snapshot, later_snapshot)

    # Session repair 2026-12-30: the detailed ('mcpsec_') readings stop at 300 tools.
    # A capped baseline cannot prove an addition and a capped later reading cannot
    # prove a removal, so those sides are reported as not comparable, not as changes.
    if _capped(earlier_snapshot):
        added = []
        not_comparable.append("additions: the earlier reading stops at 300 tools")
    if _capped(later_snapshot):
        removed = []
        not_comparable.append("removals: the later reading stops at 300 tools")

    # ------------------------------------------------------------------
    # Apply truncation limits.
    # ------------------------------------------------------------------
    added, added_trunc = _truncate_list(added)
    removed, removed_trunc = _truncate_list(removed)
    changed, changed_trunc = _truncate_list(changed)

    truncated = added_trunc or removed_trunc or changed_trunc

    # ------------------------------------------------------------------
    # Determine headline status.
    # ------------------------------------------------------------------
    if added or removed or changed:
        status = "CHANGED"
    elif not_comparable:
        status = "UNKNOWN"
    else:
        status = "UNCHANGED"

    # ------------------------------------------------------------------
    # Assemble response.
    # ------------------------------------------------------------------
    out: Dict = {
        "status": status,
        "added": added,
        "removed": removed,
        "changed": changed,
        "receipt": receipt,
        "compared": {"earlier": earlier_date, "later": later_date},
    }
    if not_comparable:
        out["not_comparable"] = not_comparable
    if truncated:
        out["truncated"] = True
    return out