from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Dict, List, Optional, Set

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

BAND_ORDER = ("0", "1-20", "21-50", "51-120", "121+", "none")


class TitleLengthBand(BaseModel):
    band: str
    count: int
    servers: int
    avg_title_len: float


class TitleLengthBandResponse(BaseModel):
    source: str
    bands: List[TitleLengthBand]
    total: int


def _band_for_length(length: int) -> str:
    if length == 0:
        return "0"
    if length <= 20:
        return "1-20"
    if length <= 50:
        return "21-50"
    if length <= 120:
        return "51-120"
    return "121+"


def title_length_band_summary(db: Session) -> TitleLengthBandResponse:
    """Summarize snapshot titles by length using the real application model."""
    rows = db.execute(
        select(McpToolListSnapshot.title, McpToolListSnapshot.server_id)
    ).all()

    counts: Dict[str, int] = {band: 0 for band in BAND_ORDER}
    servers: Dict[str, Set[str]] = {band: set() for band in BAND_ORDER}
    length_totals: Dict[str, int] = {band: 0 for band in BAND_ORDER}

    for title, server_id in rows:
        if title is None:
            band = "none"
        else:
            length = len(title)
            band = _band_for_length(length)
            length_totals[band] += length

        counts[band] += 1
        if server_id is not None:
            servers[band].add(server_id)

    bands = [
        TitleLengthBand(
            band=band,
            count=counts[band],
            servers=len(servers[band]),
            avg_title_len=(
                float(length_totals[band]) / counts[band]
                if counts[band] and band != "none"
                else 0.0
            ),
        )
        for band in BAND_ORDER
    ]

    return TitleLengthBandResponse(
        source="mcp_tool_list_snapshots",
        bands=bands,
        total=sum(counts.values()),
    )


router = APIRouter(prefix="/api")


@router.get(
    "/tool-snapshots/title-length-band",
    response_model=TitleLengthBandResponse,
)
def tool_snapshot_title_length_band(
    db: Session = Depends(get_session),
) -> TitleLengthBandResponse:
    return title_length_band_summary(db)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    seeded = [
        (1, "", "server-a", "empty"),
        (2, "a" * 10, "server-a", "short"),
        (3, "b" * 10, "server-b", "short-2"),
        (4, "c" * 21, "server-a", "medium"),
        (5, "d" * 50, "server-b", "medium-2"),
        (6, "e" * 120, "server-a", "long"),
        (7, "f" * 121, "server-b", "long-2"),
        (8, None, "server-a", "missing"),
    ]
    with SessionLocal() as db:
        for row_id, title, server_id, tool_name in seeded:
            db.add(
                McpToolListSnapshot(
                    id=row_id,
                    read_date=date.today(),
                    server_id=server_id,
                    title=title,
                    tool_name=tool_name,
                )
            )
        db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with SessionLocal() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get("/api/tool-snapshots/title-length-band")

    assert response.status_code == 200
    payload = response.json()
    assert payload["source"] == "mcp_tool_list_snapshots"
    assert payload["total"] == len(seeded)
    assert {band["band"]: band["count"] for band in payload["bands"]} == {
        "0": 1,
        "1-20": 2,
        "21-50": 2,
        "51-120": 1,
        "121+": 1,
        "none": 1,
    }
    assert {
        band["band"]: band["servers"]
        for band in payload["bands"]
    } == {
        "0": 1,
        "1-20": 2,
        "21-50": 2,
        "51-120": 1,
        "121+": 1,
        "none": 1,
    }
    print("PASS")