"""logic.py -- unauthenticated access field coverage computation.

Reads the real mcp_unauth_access table through the app SQLAlchemy session.
"""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    return False


def field_coverage(db: Session) -> Dict[str, Any]:
    """Return field-level populated and missing counts for mcp_unauth_access."""
    rows = db.execute(
        select(
            McpUnauthAccess.server_id,
            McpUnauthAccess.url,
            McpUnauthAccess.unauth_access,
            McpUnauthAccess.source,
        )
    ).all()

    fields: List[Dict[str, Any]] = []
    for field_name in ("url", "unauth_access", "source"):
        missing = sum(1 for row in rows if _is_missing(getattr(row, field_name)))
        fields.append(
            {
                "field": field_name,
                "populated": len(rows) - missing,
                "missing": missing,
            }
        )

    return {
        "total_rows": len(rows),
        "distinct_servers": len(
            {row.server_id for row in rows if row.server_id is not None}
        ),
        "fields": fields,
    }


get_field_coverage = field_coverage
unauth_access_field_coverage = field_coverage


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)
    test_session = TestSession()

    test_session.add_all(
        [
            McpUnauthAccess(
                server_id="server-1",
                url="https://example.test/one",
                unauth_access=True,
                source="registry",
            ),
            McpUnauthAccess(
                server_id="server-2",
                url="https://example.test/two",
                unauth_access=False,
                source="scan",
            ),
            McpUnauthAccess(
                server_id="server-3",
                url="https://example.test/three",
                unauth_access=True,
                source="",
            ),
        ]
    )
    test_session.commit()

    that_app = FastAPI()

    @that_app.get("/api/unauth-access/field-coverage")
    def field_coverage_endpoint(db: Session = Depends(get_session)):
        return field_coverage(db)

    that_app.dependency_overrides[get_session] = lambda: test_session
    response = TestClient(that_app).get("/api/unauth-access/field-coverage")
    payload = response.json()

    assert response.status_code == 200
    assert payload["total_rows"] == 3
    assert payload["distinct_servers"] == 3
    assert payload["fields"][2] == {
        "field": "source",
        "populated": 2,
        "missing": 1,
    }
    print("PASS")