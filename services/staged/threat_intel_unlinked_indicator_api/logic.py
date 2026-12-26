from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_session

router = APIRouter(prefix="/api/threat-intel", tags=["threat-intel"])


_UNLINKED_INDICATORS_QUERY = text(
    """
    SELECT
        r.id,
        r.indicator_type,
        r.indicator_value,
        r.pulse_name,
        r.pulse_created,
        r.is_aggregator,
        r.source,
        r.fetched_at
    FROM threat_intel_refs AS r
    WHERE NOT EXISTS (
        SELECT 1
        FROM mcp_threat_associations AS a
        WHERE a.indicator_value = r.indicator_value
    )
    ORDER BY r.fetched_at DESC
    LIMIT :limit
    """
)

_UNLINKED_INDICATORS_COUNT_QUERY = text(
    """
    SELECT COUNT(*)
    FROM threat_intel_refs AS r
    WHERE NOT EXISTS (
        SELECT 1
        FROM mcp_threat_associations AS a
        WHERE a.indicator_value = r.indicator_value
    )
    """
)


def get_unlinked_indicators(
    session: Session,
    limit: int = 50,
) -> dict:
    """Return threat-intelligence indicators not associated with a server."""
    normalized_limit = min(max(int(limit), 1), 500)

    total_unlinked = session.execute(
        _UNLINKED_INDICATORS_COUNT_QUERY
    ).scalar_one()

    rows = session.execute(
        _UNLINKED_INDICATORS_QUERY,
        {"limit": normalized_limit},
    ).mappings()

    items = [
        {
            "id": row["id"],
            "indicator_type": row["indicator_type"],
            "indicator_value": row["indicator_value"],
            "pulse_name": row["pulse_name"],
            "pulse_created": row["pulse_created"],
            "is_aggregator": row["is_aggregator"],
            "source": row["source"],
            "fetched_at": row["fetched_at"],
        }
        for row in rows
    ]

    return {
        "total_unlinked": int(total_unlinked),
        "items": items,
    }


# Compatibility aliases for callers that use a list-style name.
list_unlinked_indicators = get_unlinked_indicators
get_unlinked_indicator_items = get_unlinked_indicators


@router.get("/unlinked-indicators")
def unlinked_indicators(
    limit: int = Query(default=50, ge=1, le=500),
    session: Session = Depends(get_session),
) -> dict:
    return get_unlinked_indicators(session, limit)


@router.get("/unlinked-indicators/", include_in_schema=False)
def unlinked_indicators_trailing_slash(
    limit: int = Query(default=50, ge=1, le=500),
    session: Session = Depends(get_session),
) -> dict:
    return get_unlinked_indicators(session, limit)


if __name__ == "__main__":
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
    TestingSessionLocal = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with test_engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE threat_intel_refs (
                    id INTEGER PRIMARY KEY,
                    indicator_type VARCHAR(100),
                    indicator_value VARCHAR(500),
                    pulse_id VARCHAR(200),
                    pulse_name VARCHAR(500),
                    pulse_created DATETIME,
                    is_aggregator BOOLEAN,
                    source VARCHAR(500),
                    source_url VARCHAR(1000),
                    fetched_at DATETIME
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE mcp_threat_associations (
                    id INTEGER PRIMARY KEY,
                    indicator_value VARCHAR(500)
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO threat_intel_refs
                    (id, indicator_type, indicator_value, pulse_id, pulse_name,
                     pulse_created, is_aggregator, source, source_url, fetched_at)
                VALUES
                    (1, 'ip', '203.0.113.10', 'pulse-1', 'Pulse One',
                     '2024-01-01 00:00:00', 0, 'seed', 'https://example.test/1',
                     '2024-01-03 00:00:00'),
                    (2, 'domain', 'example.test', 'pulse-2', 'Pulse Two',
                     '2024-01-02 00:00:00', 1, 'seed', 'https://example.test/2',
                     '2024-01-02 00:00:00'),
                    (3, 'url', 'https://unlinked.test/path', 'pulse-3', 'Pulse Three',
                     '2024-01-03 00:00:00', 0, 'seed', 'https://example.test/3',
                     '2024-01-01 00:00:00')
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO mcp_threat_associations (id, indicator_value)
                VALUES (1, '203.0.113.10'), (2, '203.0.113.10')
                """
            )
        )

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/threat-intel/unlinked-indicators")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_unlinked"] == 2, payload
        values = {item["indicator_value"] for item in payload["items"]}
        assert "203.0.113.10" not in values, payload

    print("PASS")