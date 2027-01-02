"""Logic for the package provenance trail-key inventory service."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any, Dict, Iterable

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance


def _trail_keys(trail: Any) -> list[str]:
    """Return the top-level keys from a provenance trail JSON value."""
    value = trail
    if isinstance(value, (str, bytes, bytearray)):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return []

    if not isinstance(value, dict):
        return []

    return [str(key) for key in value]


def _is_empty_trail(trail: Any) -> bool:
    value = trail
    if isinstance(value, (str, bytes, bytearray)):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return True
    return value is None or value == "" or value == {} or value == []


def provenance_trail_key_inventory(db: Session) -> Dict[str, Any]:
    """Compute trail-key inventory statistics from real provenance rows."""
    rows = db.execute(select(McpPackageProvenance)).all()
    key_counts: Counter[str] = Counter()
    rows_with_null_trail = 0
    rows_with_attestation = 0
    rows_with_repo_url = 0

    for row in rows:
        trail = getattr(row, "trail", None)
        if _is_empty_trail(trail):
            rows_with_null_trail += 1
        else:
            key_counts.update(set(_trail_keys(trail)))

        if getattr(row, "attestation", None) is not None:
            rows_with_attestation += 1
        if getattr(row, "repo_url", None) is not None:
            rows_with_repo_url += 1

    return {
        "total_rows": int(len(rows)),
        "distinct_trail_keys": sorted(key_counts),
        "key_counts": [
            {"key": key, "count": int(key_counts[key])}
            for key in sorted(key_counts)
        ],
        "rows_with_attestation": int(rows_with_attestation),
        "rows_with_repo_url": int(rows_with_repo_url),
        "rows_with_null_trail": int(rows_with_null_trail),
    }


get_trail_key_inventory = provenance_trail_key_inventory
build_trail_key_inventory = provenance_trail_key_inventory


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    class _RowsResult:
        def __init__(self, rows: Iterable[Any]) -> None:
            self._rows = list(rows)

        def all(self) -> list[Any]:
            return self._rows

    class _TestSession:
        def __init__(self, rows: Iterable[Any]) -> None:
            self.rows = list(rows)

        def execute(self, statement: Any) -> _RowsResult:
            return _RowsResult(self.rows)

    test_rows = [
        McpPackageProvenance(
            server_id="__logic_self_test__",
            trail={"a": 1},
            attestation="signed",
        ),
        McpPackageProvenance(
            server_id="__logic_self_test__",
            trail={"a": 1, "b": 2},
        ),
        McpPackageProvenance(
            server_id="__logic_self_test__",
            trail=None,
        ),
    ]
    test_session = _TestSession(test_rows)

    test_app = FastAPI()

    @test_app.get("/api/provenance/trail-key-inventory")
    def trail_key_inventory(db: Session = Depends(get_session)) -> Dict[str, Any]:
        return provenance_trail_key_inventory(db)

    def override_session() -> Iterable[_TestSession]:
        yield test_session

    test_app.dependency_overrides[get_session] = override_session
    response = TestClient(test_app).get("/api/provenance/trail-key-inventory")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_rows"] == 3
    assert next(item["count"] for item in payload["key_counts"] if item["key"] == "a") == 2
    assert payload["rows_with_null_trail"] == 1
    assert payload["rows_with_attestation"] == 1
    print("PASS")