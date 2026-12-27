"""logic.py -- handshake capability count data and computation layer."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from typing import Dict, List

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def _decode_capabilities(value: object) -> Mapping[str, object]:
    """Decode a capability JSON value, treating invalid values as empty."""
    if value is None:
        return {}

    decoded: object = value
    if isinstance(value, (str, bytes, bytearray)):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return {}

    if isinstance(decoded, Mapping):
        return decoded
    return {}


def capability_count_distribution(db: Session) -> Dict[str, object]:
    """Return capability-count bands and the most common capability keys."""
    values = db.execute(select(McpHandshakeReading.capabilities)).scalars().all()

    band_counts: Counter[int] = Counter()
    key_counts: Counter[str] = Counter()

    for value in values:
        capabilities = _decode_capabilities(value)
        band_counts[len(capabilities)] += 1
        key_counts.update(str(key) for key in capabilities.keys())

    bands: List[Dict[str, int]] = [
        {"count": count, "readings": int(readings)}
        for count, readings in sorted(band_counts.items())
    ]
    top_keys: List[Dict[str, object]] = [
        {"key": key, "readings": int(readings)}
        for key, readings in sorted(key_counts.items(), key=lambda item: (-item[1], item[0]))
    ]

    return {
        "capability_count_bands": bands,
        "top_capability_keys": top_keys,
        "total_readings": len(values),
    }


get_capability_count_distribution = capability_count_distribution


router = APIRouter(prefix="/api")


@router.get("/handshake/capability-counts")
def handshake_capability_counts(db: Session = Depends(get_session)) -> Dict[str, object]:
    """Expose the handshake capability-count distribution."""
    return capability_count_distribution(db)


if __name__ == "__main__":
    from datetime import date, datetime

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(test_engine)
    test_session_factory = sessionmaker(bind=test_engine, expire_on_commit=False)

    with test_session_factory() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id="self-test-1",
                    read_date=date.today(),
                    observed_at=datetime.utcnow(),
                    capabilities={},
                ),
                McpHandshakeReading(
                    id=2,
                    server_id="self-test-2",
                    read_date=date.today(),
                    observed_at=datetime.utcnow(),
                    capabilities={"tools": {}, "resources": {}},
                ),
                McpHandshakeReading(
                    id=3,
                    server_id="self-test-3",
                    read_date=date.today(),
                    observed_at=datetime.utcnow(),
                    capabilities={"tools": {}, "resources": {}, "prompts": {}},
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with test_session_factory() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/handshake/capability-counts")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_readings"] == 3
    bands = {band["count"]: band["readings"] for band in payload["capability_count_bands"]}
    assert bands[0] == 1
    assert "tools" in {item["key"] for item in payload["top_capability_keys"]}
    print("PASS")