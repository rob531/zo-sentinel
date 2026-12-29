"""Acceptance contract for the approval change ledger API.

Run with:

    python -m services.staged.approval_change_ledger_api.contract
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from datetime import date, datetime, timezone
from difflib import SequenceMatcher
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpHandshakeReading, McpToolListSnapshot


THAT_APP = FastAPI(title="Approval Change Ledger API")
RECEIPT_SECRET_ENV = "ZO_APPROVAL_RECEIPT_SECRET"
DEFAULT_RECEIPT_SECRET = "approval-change-ledger-contract-secret"


def _parse_since(value: str | date | datetime) -> date:
    """Parse a date without assuming that FastAPI supplied a string."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        raise HTTPException(status_code=422, detail="since must be an ISO date")

    candidate = value.strip()
    try:
        return date.fromisoformat(candidate[:10])
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail="since must be an ISO date or ISO datetime",
        ) from exc


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _json_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (dict, list, int, float, bool)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value
    return value


def _tokens(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (dict, list)):
        text = json.dumps(value, sort_keys=True, ensure_ascii=False)
    else:
        text = str(value)
    return re.findall(r"\s+|\w+|[^\w\s]", text, flags=re.UNICODE)


def _word_diff(before: Any, after: Any) -> list[dict[str, str]]:
    matcher = SequenceMatcher(
        a=_tokens(before),
        b=_tokens(after),
        autojunk=False,
    )
    result: list[dict[str, str]] = []
    for operation, before_start, before_end, after_start, after_end in matcher.get_opcodes():
        if operation == "equal":
            result.append(
                {
                    "op": "equal",
                    "before": "".join(_tokens(before)[before_start:before_end]),
                    "after": "".join(_tokens(after)[after_start:after_end]),
                }
            )
        elif operation == "delete":
            result.append(
                {
                    "op": "delete",
                    "before": "".join(_tokens(before)[before_start:before_end]),
                    "after": "",
                }
            )
        elif operation == "insert":
            result.append(
                {
                    "op": "insert",
                    "before": "",
                    "after": "".join(_tokens(after)[after_start:after_end]),
                }
            )
        else:
            result.append(
                {
                    "op": "replace",
                    "before": "".join(_tokens(before)[before_start:before_end]),
                    "after": "".join(_tokens(after)[after_start:after_end]),
                }
            )
    return result


def _equal(left: Any, right: Any) -> bool:
    return json.dumps(left, sort_keys=True, default=str) == json.dumps(
        right, sort_keys=True, default=str
    )


def _tool_payload(row: McpToolListSnapshot) -> dict[str, Any]:
    title = row.title
    description = row.description
    tool_text = "\n".join(part for part in (title, description) if part)
    parameters = _json_value(row.param_names)
    hints = _json_value(row.annotations)
    return {
        "tool_name": row.tool_name,
        "title": title,
        "description": description,
        "tool_text": tool_text,
        "param_names": parameters,
        "parameters": parameters,
        "annotations": hints,
        "hints": hints,
        "tool_sha256": row.tool_sha256,
        "source": row.source,
        "observed_at": row.observed_at.isoformat() if row.observed_at else None,
    }


def _handshake_payload(row: McpHandshakeReading | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "read_date": _as_date(row.read_date).isoformat()
        if _as_date(row.read_date)
        else None,
        "init_status": row.init_status,
        "tools_status": row.tools_status,
        "protocol_version": row.protocol_version,
        "server_name": row.server_name,
        "server_version": row.server_version,
        "instructions": row.instructions,
        "capabilities": _json_value(row.capabilities),
        "www_auth": row.www_auth,
        "tool_count": row.tool_count,
        "tools_sha256": row.tools_sha256,
        "source": row.source,
        "observed_at": row.observed_at.isoformat() if row.observed_at else None,
    }


def _receipt_payload(
    server_id: str,
    since: date,
    from_read_date: date | None,
    to_read_date: date | None,
    changes: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "server_id": server_id,
        "since": since.isoformat(),
        "from_read_date": from_read_date.isoformat() if from_read_date else None,
        "to_read_date": to_read_date.isoformat() if to_read_date else None,
        "change_count": len(changes),
        "changes": changes,
    }


def _sign_payload(payload: dict[str, Any]) -> str:
    secret = os.environ.get(RECEIPT_SECRET_ENV, DEFAULT_RECEIPT_SECRET).encode("utf-8")
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")
    return hmac.new(secret, canonical, hashlib.sha256).hexdigest()


def _make_receipt(payload: dict[str, Any]) -> dict[str, Any]:
    change_sha256 = hashlib.sha256(
        json.dumps(
            payload["changes"],
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            default=str,
        ).encode("utf-8")
    ).hexdigest()
    signature = _sign_payload(payload)
    return {
        **payload,
        "change_sha256": change_sha256,
        "algorithm": "HMAC-SHA256",
        "signed": True,
        "signature": signature,
    }


def _compare_tools(
    before_tools: dict[str, McpToolListSnapshot],
    after_tools: dict[str, McpToolListSnapshot],
) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    for tool_name in sorted(set(before_tools) | set(after_tools)):
        before_row = before_tools.get(tool_name)
        after_row = after_tools.get(tool_name)
        before = _tool_payload(before_row) if before_row else None
        after = _tool_payload(after_row) if after_row else None

        fields = (
            ("tool_text", "tool_text"),
            ("parameters", "parameters"),
            ("hints", "hints"),
        )
        for field, key in fields:
            before_value = before.get(key) if before else None
            after_value = after.get(key) if after else None
            if not _equal(before_value, after_value):
                changes.append(
                    {
                        "tool_name": tool_name,
                        "field": field,
                        "before": before_value,
                        "after": after_value,
                        "diff": _word_diff(before_value, after_value),
                    }
                )
    return changes


@THAT_APP.get("/api/changes/{server_id}")
def approval_changes(
    server_id: str,
    since: str = Query(..., description="ISO date or datetime cutoff"),
    db=Depends(get_session),
) -> dict[str, Any]:
    cutoff = _parse_since(since)

    tool_rows = list(
        db.execute(
            select(McpToolListSnapshot)
            .where(McpToolListSnapshot.server_id == server_id)
            .order_by(
                McpToolListSnapshot.read_date,
                McpToolListSnapshot.tool_name,
            )
        )
        .scalars()
        .all()
    )
    handshake_rows = list(
        db.execute(
            select(McpHandshakeReading)
            .where(McpHandshakeReading.server_id == server_id)
            .order_by(McpHandshakeReading.read_date)
        )
        .scalars()
        .all()
    )

    tool_dates = sorted(
        {
            parsed
            for parsed in (_as_date(row.read_date) for row in tool_rows)
            if parsed is not None
        }
    )
    baseline_dates = [item for item in tool_dates if item <= cutoff]
    current_dates = [item for item in tool_dates if item > cutoff]

    findings: list[dict[str, str]] = []
    if not tool_rows:
        findings.append(
            {
                "code": "UNKNOWN_TOOL_LIST",
                "message": "No anonymous tool list was observed; tool availability is UNKNOWN.",
            }
        )
    if not handshake_rows:
        findings.append(
            {
                "code": "UNKNOWN_SERVER_HINTS",
                "message": "No handshake reading was observed; server hints are UNKNOWN.",
            }
        )

    from_read_date = baseline_dates[-1] if baseline_dates else None
    to_read_date = current_dates[-1] if current_dates else None

    if from_read_date is None:
        findings.append(
            {
                "code": "UNKNOWN_BASELINE",
                "message": "No tool-list snapshot exists on or before the requested cutoff.",
            }
        )
    if to_read_date is None:
        findings.append(
            {
                "code": "UNKNOWN_COMPARISON",
                "message": "No later tool-list snapshot exists after the requested cutoff.",
            }
        )

    before_tools = {
        row.tool_name: row
        for row in tool_rows
        if _as_date(row.read_date) == from_read_date
    }
    after_tools = {
        row.tool_name: row
        for row in tool_rows
        if _as_date(row.read_date) == to_read_date
    }

    changes = (
        _compare_tools(before_tools, after_tools)
        if from_read_date is not None and to_read_date is not None
        else []
    )

    before_handshakes = {
        _as_date(row.read_date): row
        for row in handshake_rows
        if _as_date(row.read_date) is not None
    }
    after_handshakes = {
        _as_date(row.read_date): row
        for row in handshake_rows
        if _as_date(row.read_date) is not None
    }
    before_handshake = (
        before_handshakes.get(from_read_date) if from_read_date is not None else None
    )
    after_handshake = (
        after_handshakes.get(to_read_date) if to_read_date is not None else None
    )

    handshake_hint_fields = (
        "instructions",
        "capabilities",
        "www_auth",
        "server_name",
        "server_version",
        "protocol_version",
    )
    before_hints = (
        {
            field: _json_value(getattr(before_handshake, field))
            for field in handshake_hint_fields
        }
        if before_handshake
        else None
    )
    after_hints = (
        {
            field: _json_value(getattr(after_handshake, field))
            for field in handshake_hint_fields
        }
        if after_handshake
        else None
    )
    if not _equal(before_hints, after_hints):
        changes.append(
            {
                "tool_name": None,
                "field": "server_hints",
                "before": before_hints,
                "after": after_hints,
                "diff": _word_diff(before_hints, after_hints),
            }
        )

    if from_read_date is None or to_read_date is None:
        status = "UNKNOWN"
    elif changes:
        status = "CHANGED"
    else:
        status = "UNCHANGED"

    receipt_payload = _receipt_payload(
        server_id,
        cutoff,
        from_read_date,
        to_read_date,
        changes,
    )
    receipt = _make_receipt(receipt_payload)

    snapshot = {
        "read_date": (
            from_read_date.isoformat() if from_read_date is not None else None
        ),
        "tools": {
            name: _tool_payload(row) for name, row in sorted(before_tools.items())
        },
        "handshake": _handshake_payload(before_handshake),
    }
    current = {
        "read_date": to_read_date.isoformat() if to_read_date is not None else None,
        "tools": {
            name: _tool_payload(row) for name, row in sorted(after_tools.items())
        },
        "handshake": _handshake_payload(after_handshake),
    }

    return {
        "server_id": server_id,
        "since": cutoff.isoformat(),
        "status": status,
        "findings": findings,
        "snapshot": snapshot,
        "current": current,
        "changes": changes,
        "diff": changes,
        "approval_receipt": receipt,
        "receipt": receipt,
    }


def _seed_data(session) -> None:
    observed_at = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    session.add_all(
        [
            McpToolListSnapshot(
                server_id="contract-server",
                read_date=date(2026, 12, 17),
                tool_name="search",
                title="Search",
                description="Find useful things",
                param_names=["q"],
                annotations=["fast"],
                tool_sha256="a" * 64,
                source="contract",
                observed_at=observed_at,
            ),
            McpToolListSnapshot(
                server_id="contract-server",
                read_date=date(2026, 12, 28),
                tool_name="search",
                title="Search",
                description="Find useful records",
                param_names=["q", "limit"],
                annotations=["fast", "safe"],
                tool_sha256="b" * 64,
                source="contract",
                observed_at=observed_at,
            ),
            McpToolListSnapshot(
                server_id="contract-server",
                read_date=date(2026, 12, 28),
                tool_name="details",
                title="Details",
                description="Show record details",
                param_names=["id"],
                annotations=["read only"],
                tool_sha256="c" * 64,
                source="contract",
                observed_at=observed_at,
            ),
            McpHandshakeReading(
                server_id="contract-server",
                read_date=date(2026, 12, 17),
                init_status="ok",
                tools_status="ok",
                protocol_version="2025-06-18",
                server_name="Contract Server",
                server_version="1.0",
                instructions="Use search carefully",
                capabilities={"tools": {}},
                www_auth=None,
                tool_count=1,
                tools_sha256="a" * 64,
                source="contract",
                observed_at=observed_at,
            ),
            McpHandshakeReading(
                server_id="contract-server",
                read_date=date(2026, 12, 28),
                init_status="ok",
                tools_status="ok",
                protocol_version="2025-06-18",
                server_name="Contract Server",
                server_version="1.1",
                instructions="Use search and review details",
                capabilities={"tools": {}, "logging": {}},
                www_auth=None,
                tool_count=2,
                tools_sha256="b" * 64,
                source="contract",
                observed_at=observed_at,
            ),
        ]
    )
    session.commit()


def _run_self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    McpToolListSnapshot.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_session():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    THAT_APP.dependency_overrides[get_session] = override_get_session

    previous_secret = os.environ.get(RECEIPT_SECRET_ENV)
    os.environ[RECEIPT_SECRET_ENV] = "contract-test-secret"
    try:
        with TestingSession() as session:
            _seed_data(session)
            tool_count_before = session.query(McpToolListSnapshot).count()
            handshake_count_before = session.query(McpHandshakeReading).count()

        with TestClient(THAT_APP) as client:
            response = client.get(
                "/api/changes/contract-server",
                params={"since": "2026-12-17"},
            )
            assert response.status_code == 200, response.text
            body = response.json()

            assert body["server_id"] == "contract-server"
            assert body["since"] == "2026-12-17"
            assert body["status"] == "CHANGED"
            assert body["snapshot"]["read_date"] == "2026-12-17"
            assert body["current"]["read_date"] == "2026-12-28"

            fields = {
                (change["tool_name"], change["field"])
                for change in body["changes"]
            }
            assert ("search", "tool_text") in fields
            assert ("search", "parameters") in fields
            assert ("search", "hints") in fields
            assert ("details", "tool_text") in fields
            assert (None, "server_hints") in fields

            text_change = next(
                change
                for change in body["changes"]
                if change["tool_name"] == "search"
                and change["field"] == "tool_text"
            )
            assert text_change["before"] == "Search\nFind useful things"
            assert text_change["after"] == "Search\nFind useful records"
            assert text_change["diff"]
            assert any(part["op"] != "equal" for part in text_change["diff"])

            receipt = body["approval_receipt"]
            signed_payload = _receipt_payload(
                body["server_id"],
                _parse_since(body["since"]),
                _as_date(receipt["from_read_date"]),
                _as_date(receipt["to_read_date"]),
                body["changes"],
            )
            assert receipt["signed"] is True
            assert receipt["algorithm"] == "HMAC-SHA256"
            assert receipt["signature"] == _sign_payload(signed_payload)
            assert receipt["change_count"] == len(body["changes"])

            datetime_response = client.get(
                "/api/changes/contract-server",
                params={"since": "2026-12-17T00:00:00Z"},
            )
            assert datetime_response.status_code == 200, datetime_response.text
            assert datetime_response.json()["since"] == "2026-12-17"

            unknown = client.get(
                "/api/changes/unknown-server",
                params={"since": "2026-12-17"},
            )
            assert unknown.status_code == 200, unknown.text
            unknown_body = unknown.json()
            assert unknown_body["status"] == "UNKNOWN"
            assert unknown_body["snapshot"]["read_date"] is None
            assert unknown_body["current"]["read_date"] is None
            assert unknown_body["findings"]
            assert unknown_body["approval_receipt"]["signature"]

        with TestingSession() as session:
            assert session.query(McpToolListSnapshot).count() == tool_count_before
            assert session.query(McpHandshakeReading).count() == handshake_count_before
    finally:
        THAT_APP.dependency_overrides.pop(get_session, None)
        if previous_secret is None:
            os.environ.pop(RECEIPT_SECRET_ENV, None)
        else:
            os.environ[RECEIPT_SECRET_ENV] = previous_secret
        engine.dispose()

    print("PASS")


if __name__ == "__main__":
    _run_self_test()