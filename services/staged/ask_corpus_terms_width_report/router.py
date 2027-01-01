"""ask_corpus_terms_width_report.py -- term-width profile of the AskCorpusDoc index.

Characterises the lexical corpus index (app table `ask_corpus_index`,
model app.models.AskCorpusDoc: server_id, snippet, terms, content_hash,
indexed_at) by banding documents on how many terms they carry.

Pure core: compute_terms_width_bands(rows) -> dict, stdlib only, no I/O.
Data layer: the real app.db session + app.models.AskCorpusDoc (never a stub).
"""
from __future__ import annotations

import statistics
from collections import OrderedDict
from typing import Any, Dict, Iterable, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

router = APIRouter(prefix="/api", tags=["ask-corpus"])

BAND_WIDTH = 3


def _term_count(terms: Any) -> int:
    """Number of terms carried by a doc. Accepts a list (flat index) or the
    field-scoped dict form ({field: [terms]}) the indexer writes."""
    if terms is None:
        return 0
    if isinstance(terms, (list, tuple, set)):
        return len(terms)
    if isinstance(terms, dict):
        total = 0
        for value in terms.values():
            if isinstance(value, (list, tuple, set)):
                total += len(value)
            elif value is not None:
                total += 1
        return total
    return 0


def _band_label(count: int) -> str:
    """Term-count band of width BAND_WIDTH: 1-3, 4-6, 7-9, ..."""
    if count <= 0:
        return "0"
    low = ((count - 1) // BAND_WIDTH) * BAND_WIDTH + 1
    return f"{low}-{low + BAND_WIDTH - 1}"


def compute_terms_width_bands(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Band documents by term count. Pure: no DB, no network, no side effects.

    rows: list of dicts with 'server_id' (str) and 'terms' (list[str]).
    Returns {'bands': [{'band', 'servers', 'docs'}], 'total_servers',
    'total_docs', 'median_terms'}.
    """
    bands: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    servers_by_band: Dict[str, set] = {}
    all_servers: set = set()
    counts: List[int] = []

    for row in rows or []:
        if not isinstance(row, dict):
            continue
        server_id = row.get("server_id")
        server_id = str(server_id) if server_id is not None else ""
        count = _term_count(row.get("terms"))
        counts.append(count)
        if server_id:
            all_servers.add(server_id)

        label = _band_label(count)
        band = bands.get(label)
        if band is None:
            band = {"band": label, "servers": 0, "docs": 0}
            bands[label] = band
            servers_by_band[label] = set()
        band["docs"] = int(band["docs"]) + 1
        if server_id:
            servers_by_band[label].add(server_id)

    for label, band in bands.items():
        band["servers"] = len(servers_by_band[label])

    median_terms = float(statistics.median(counts)) if counts else 0.0

    return {
        "bands": [bands[label] for label in bands],
        "total_servers": len(all_servers),
        "total_docs": len(counts),
        "median_terms": median_terms,
    }


def load_corpus_rows(db: Session) -> List[Dict[str, Any]]:
    """Read the real corpus index into the row shape compute_terms_width_bands takes."""
    result = db.execute(select(AskCorpusDoc.server_id, AskCorpusDoc.terms)).all()
    return [
        {"server_id": str(server_id), "terms": terms}
        for server_id, terms in result
    ]


class TermsWidthBand(BaseModel):
    band: str = Field(..., description="Term-count band label, e.g. '4-6'")
    servers: int = Field(..., description="Distinct servers with a doc in the band")
    docs: int = Field(..., description="Documents in the band")


class TermsWidthReport(BaseModel):
    bands: list[TermsWidthBand]
    total_servers: int
    total_docs: int
    median_terms: float


@router.get("/ask/corpus-terms-width", response_model=TermsWidthReport,
            summary="Term-width bands of the ask corpus index")
def corpus_terms_width(db: Session = Depends(get_session)) -> TermsWidthReport:
    """Profile the corpus index by term-count band."""
    return TermsWidthReport(**compute_terms_width_bands(load_corpus_rows(db)))


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    synthetic = [
        {"server_id": "s1", "terms": ["a"]},
        {"server_id": "s1", "terms": ["a", "b"]},
        {"server_id": "s2", "terms": ["a", "b", "c", "d"]},
        {"server_id": "s2", "terms": ["a", "b", "c", "d", "e"]},
        {"server_id": "s2", "terms": ["a", "b", "c", "d", "e", "f", "g", "h"]},
    ]
    report = compute_terms_width_bands(synthetic)
    assert report["total_docs"] == 5, report
    assert report["total_servers"] == 2, report
    assert report["median_terms"] == 4.0, report
    by_band = {b["band"]: b for b in report["bands"]}
    assert by_band["4-6"]["docs"] == 2, report
    assert by_band["1-3"]["docs"] == 2, report
    assert by_band["7-9"]["docs"] == 1, report
    assert by_band["4-6"]["servers"] == 1, report

    empty = compute_terms_width_bands([])
    assert empty["total_docs"] == 0 and empty["total_servers"] == 0, empty
    assert empty["median_terms"] == 0.0, empty

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    AskCorpusDoc.__table__.create(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    s.add_all([
        # ask_corpus_index PK is server_id -> one doc per server.
        AskCorpusDoc(server_id="srv1", snippet="one", terms=["a"],
                     content_hash="h1"),
        AskCorpusDoc(server_id="srv2", snippet="four", terms=["a", "b", "c", "d"],
                     content_hash="h3"),
    ])
    s.commit()
    s.close()

    that_app = FastAPI()
    that_app.include_router(router)

    def _override_session():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    that_app.dependency_overrides[get_session] = _override_session
    c = TestClient(that_app)
    r = c.get("/api/ask/corpus-terms-width")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["total_docs"] == 2, j
    assert j["total_servers"] == 2, j
    db_bands = {b["band"]: b for b in j["bands"]}
    assert db_bands["1-3"]["docs"] == 1, j
    assert db_bands["4-6"]["docs"] == 1, j
    assert j["median_terms"] == 2.5, j

    print("PASS")


if __name__ == "__main__":
    try:
        _self_test()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD
        print(f"FAIL: {exc!r}")
        raise SystemExit(1)
