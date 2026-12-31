"""Logic for the MCP handshake authentication posture mix report."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def compute_www_auth_mix(
    db: Session, days: int = 30, limit: int = 20
) -> Dict[str, Any]:
    """Return the authentication posture mix for recently observed handshakes."""
    cutoff = datetime.utcnow() - timedelta(days=max(0, int(days)))

    www_auth = McpHandshakeReading.www_auth
    absent = or_(www_auth.is_(None), www_auth == "")
    bearer = and_(~absent, func.lower(www_auth).contains("bearer"))
    other_scheme = and_(~absent, ~func.lower(www_auth).contains("bearer"))

    row = db.execute(
        select(
            func.count(McpHandshakeReading.id).label("total_handshakes"),
            func.coalesce(
                func.sum(case((absent, 1), else_=0)), 0
            ).label("absent_count"),
            func.coalesce(
                func.sum(case((bearer, 1), else_=0)), 0
            ).label("bearer_count"),
            func.coalesce(
                func.sum(case((other_scheme, 1), else_=0)), 0
            ).label("other_scheme_count"),
            func.coalesce(
                func.sum(
                    case((McpHandshakeReading.init_status >= 400, 1), else_=0)
                ),
                0,
            ).label("init_failures"),
            func.coalesce(
                func.sum(
                    case((McpHandshakeReading.tools_status >= 400, 1), else_=0)
                ),
                0,
            ).label("tools_failures"),
        ).where(McpHandshakeReading.observed_at >= cutoff)
    ).one()

    total = int(row.total_handshakes or 0)
    counts = {
        "absent": int(row.absent_count or 0),
        "bearer": int(row.bearer_count or 0),
        "other_scheme": int(row.other_scheme_count or 0),
    }
    bucket_order = {"absent": 0, "bearer": 1, "other_scheme": 2}
    ordered = sorted(
        counts.items(), key=lambda item: (-item[1], bucket_order[item[0]])
    )
    buckets = [
        {
            "bucket": name,
            "count": count,
            "pct": (count / total) if total else 0.0,
        }
        for name, count in ordered[: max(0, int(limit))]
    ]

    return {
        "days": int(days),
        "total_handshakes": total,
        "buckets": buckets,
        "init_failures": int(row.init_failures or 0),
        "tools_failures": int(row.tools_failures or 0),
    }


# Compatibility names for the thin router layer.
www_auth_mix = compute_www_auth_mix
get_www_auth_mix = compute_www_auth_mix
handshake_www_auth_mix = compute_www_auth_mix
get_handshake_www_auth_mix = compute_www_auth_mix


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = TestingSession()
    db.add_all(
        [
            McpHandshakeReading(
                id=1,
                server_id="server-1",
                read_date=datetime.utcnow(),
                www_auth=None,
                init_status=200,
                tools_status=200,
            ),
            McpHandshakeReading(
                id=2,
                server_id="server-2",
                read_date=datetime.utcnow(),
                www_auth="Bearer abc",
                init_status=200,
                tools_status=200,
            ),
            McpHandshakeReading(
                id=3,
                server_id="server-3",
                read_date=datetime.utcnow(),
                www_auth="Basic xyz",
                init_status=200,
                tools_status=200,
            ),
        ]
    )
    db.commit()

    def override_get_session():
        yield db

    that_app = FastAPI()

    @that_app.get("/api/handshake/www-auth-mix")
    def handshake_www_auth_mix_endpoint(session: Session = Depends(get_session)):
        return compute_www_auth_mix(session, days=30, limit=20)

    that_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(that_app).get("/api/handshake/www-auth-mix")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total_handshakes"] == 3, payload
    assert payload["init_failures"] == 0, payload
    assert {bucket["bucket"]: bucket["count"] for bucket in payload["buckets"]} == {
        "absent": 1,
        "bearer": 1,
        "other_scheme": 1,
    }, payload

    print("PASS")