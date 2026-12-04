"""logic.py -- verdict_reasoning_keyphrase_rollup service.

Provides a pure‑function that aggregates key‑phrases from the
`verdict_reasoning` column of `McpServerRegistry`.  The function is
intended to be called from a FastAPI router (see router.py) and can be
exercised directly in the module’s ``__main__`` self‑test.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry

# a tiny stop‑word list – enough for the test suite
_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "were",
    "been",
    "have",
    "has",
    "had",
    "will",
    "shall",
    "should",
    "could",
    "would",
    "might",
    "must",
    "may",
    "also",
    "such",
    "into",
    "over",
    "under",
    "about",
    "after",
    "before",
    "while",
    "when",
    "where",
    "which",
    "who",
    "whom",
    "whose",
    "than",
    "then",
    "them",
    "they",
    "their",
    "there",
    "here",
}


def _tokenise(text: str) -> List[str]:
    """Return lower‑cased words ≥4 chars, stripped of stop‑words."""
    words = re.findall(r"\b\w+\b", text.lower())
    return [w for w in words if len(w) >= 4 and w not in _STOPWORDS]


def verdict_reasoning_keyphrases(
    db: Session,
    source: Optional[str] = None,
    limit: int = 25,
) -> Dict:
    """
    Aggregate key‑phrases from ``verdict_reasoning`` per verdict.

    Parameters
    ----------
    db:
        SQLAlchemy session.
    source:
        Optional ``registry_source`` filter.  If ``None`` all sources are used.
    limit:
        Maximum number of key‑phrases returned per verdict.

    Returns
    -------
    dict
        ``{
            "source": <source or "all">,
            "total_servers": <int>,
            "by_verdict": [
                {
                    "verdict": <verdict>,
                    "keyphrases": [{"term": <str>, "count": <int>}, ...],
                },
                ...
            ],
        }```
    """
    stmt = select(McpServerRegistry.verdict, McpServerRegistry.verdict_reasoning)
    if source:
        stmt = stmt.where(McpServerRegistry.registry_source == source)

    rows = db.execute(stmt).all()
    total_servers = len(rows)

    # verdict → term → count
    agg: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))

    for verdict, reasoning in rows:
        if not reasoning:
            continue
        for term in _tokenise(reasoning):
            agg[verdict][term] += 1

    by_verdict: List[Dict] = []
    for verdict, term_counts in agg.items():
        sorted_terms = sorted(
            term_counts.items(),
            key=lambda kv: (-kv[1], kv[0]),
        )[:limit]
        keyphrases = [{"term": term, "count": int(cnt)} for term, cnt in sorted_terms]
        by_verdict.append({"verdict": verdict, "keyphrases": keyphrases})

    return {
        "source": source or "all",
        "total_servers": total_servers,
        "by_verdict": by_verdict,
    }


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from datetime import datetime
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Import the declarative base used by the real models.
    from app.db import Base  # type: ignore

    # In‑memory SQLite for the self‑test.
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, future=True)

    # Seed data: 6 servers, 3 verdicts, repeated token “exfiltration”.
    seed = [
        {
            "server_id": f"srv-{i}",
            "verdict": v,
            "verdict_reasoning": "Detected exfiltration activity on host",
            "registry_source": "test_src",
            "risk_tier": "high",
            "last_assessed": datetime.utcnow(),
        }
        for i, v in enumerate(
            ["malicious", "malicious", "benign", "benign", "suspicious", "suspicious"]
        )
    ]

    with SessionLocal() as db:
        for row in seed:
            db.add(
                McpServerRegistry(
                    server_id=row["server_id"],
                    verdict=row["verdict"],
                    verdict_reasoning=row["verdict_reasoning"],
                    registry_source=row["registry_source"],
                    risk_tier=row["risk_tier"],
                    last_assessed=row["last_assessed"],
                )
            )
        db.commit()

        result = verdict_reasoning_keyphrases(db, source=None, limit=25)

        # ---- assertions ----------------------------------------------------
        assert result["total_servers"] == 6, "total server count mismatch"
        found = False
        for vb in result["by_verdict"]:
            for kp in vb["keyphrases"]:
                assert isinstance(kp["term"], str)
                assert isinstance(kp["count"], int) and kp["count"] > 0
                if kp["term"] == "exfiltration":
                    assert kp["count"] >= 2  # at least two per verdict in our seed
                    found = True
        assert found, "'exfiltration' keyphrase not found in result"
        # --------------------------------------------------------------------
        print("PASS")