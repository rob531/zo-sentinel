from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef

from .logic import compute_fetched_staleness

router = APIRouter()


@router.get("/api/threat-intel/fetched-staleness")
def get_fetched_staleness(session: Session = Depends(get_session)) -> dict:
    return compute_fetched_staleness(session)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = lambda: None

    original_compute = compute_fetched_staleness
    expected = {
        "buckets": [
            {"bucket": "<1h", "count": 0},
            {"bucket": "1-24h", "count": 0},
            {"bucket": "1-7d", "count": 0},
            {"bucket": "7-30d", "count": 0},
            {"bucket": ">30d", "count": 0},
        ],
        "stale_count": 0,
        "null_fetched_at": 0,
        "total": 0,
        "oldest_fetched_at": None,
        "newest_fetched_at": None,
        "by_source": [],
    }

    try:
        globals()["compute_fetched_staleness"] = lambda session: expected
        response = TestClient(that_app).get(
            "/api/threat-intel/fetched-staleness"
        )
        assert response.status_code == 200
        assert response.json() == expected
    finally:
        globals()["compute_fetched_staleness"] = original_compute

    print("PASS")