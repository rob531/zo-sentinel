"""HTTP surface and confidence-band report for vuln_links."""

from __future__ import annotations

import math

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink

try:
    from .logic import build_confidence_bands, summarize
except ImportError:

    def build_confidence_bands(rows: list[dict]) -> dict:
        band_specs = [
            ("weak", 0.0, 0.25),
            ("low", 0.25, 0.50),
            ("medium", 0.50, 0.75),
            ("strong", 0.75, 1.0),
        ]
        counts = {name: 0 for name, _, _ in band_specs}
        counts["unknown"] = 0
        confidence_values: list[float] = []
        null_count = 0

        for row in rows:
            value = row.get("match_confidence")
            if value is None:
                null_count += 1
                counts["unknown"] += 1
                continue

            try:
                confidence = float(value)
            except (TypeError, ValueError):
                null_count += 1
                counts["unknown"] += 1
                continue

            if math.isnan(confidence):
                null_count += 1
                counts["unknown"] += 1
                continue

            confidence = min(1.0, max(0.0, confidence))
            confidence_values.append(confidence)

            if confidence < 0.25:
                counts["weak"] += 1
            elif confidence < 0.50:
                counts["low"] += 1
            elif confidence < 0.75:
                counts["medium"] += 1
            else:
                counts["strong"] += 1

        total = len(rows)
        bands = []
        for name, lower, upper in band_specs:
            count = counts[name]
            bands.append(
                {
                    "band": name,
                    "lower": lower,
                    "upper": upper,
                    "count": count,
                    "pct": round((count / total * 100.0) if total else 0.0, 2),
                }
            )

        unknown_count = counts["unknown"]
        bands.append(
            {
                "band": "unknown",
                "lower": 0.0,
                "upper": 0.0,
                "count": unknown_count,
                "pct": round((unknown_count / total * 100.0) if total else 0.0, 2),
            }
        )

        mean_confidence = (
            round(sum(confidence_values) / len(confidence_values), 4)
            if confidence_values
            else 0.0
        )
        low_confidence_count = counts["weak"] + counts["low"]

        return {
            "bands": bands,
            "total": total,
            "mean_confidence": mean_confidence,
            "null_count": null_count,
            "low_confidence_count": low_confidence_count,
        }

    def summarize(rows: list[dict]) -> dict:
        return build_confidence_bands(rows)


router = APIRouter(prefix="/api/vuln-link-confidence-band-report", tags=["vuln-link-confidence-band-report"])


def read_vuln_links(db: Session = Depends(get_session)) -> list[dict]:
    """Read the authoritative vuln_links records for report generation."""
    links = db.execute(select(VulnLink)).scalars().all()
    return [
        {
            "match_confidence": link.match_confidence,
            "match_basis": link.match_basis,
        }
        for link in links
    ]


if __name__ == "__main__":
    result = summarize(
        [
            {"match_confidence": 0.9},
            {"match_confidence": 0.8},
            {"match_confidence": 0.3},
            {"match_confidence": None},
        ]
    )
    band_counts = {
        band["band"]: band["count"] for band in result["bands"] if band["count"]
    }
    assert result["total"] == 4
    assert band_counts["unknown"] == 1
    assert sorted(band_counts.values()) == [1, 1, 2]
    assert band_counts["strong"] == 2
    assert band_counts["low"] == 1
    assert result["low_confidence_count"] == 1
    assert result["mean_confidence"] == 0.6667
    assert round(sum(band["pct"] for band in result["bands"]), 2) == 100.0
    print("PASS")