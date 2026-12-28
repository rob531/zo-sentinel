"""The number beside a tier is the model's certainty in its own label, never "evidence"."""
import json
import pathlib
import re
from datetime import datetime, timezone

from app import mcp_endpoint as M
from app import public_pages as P

VIEW = {"server_id": "abc", "name": "demo", "url": None, "source": "github", "description": "Reads files.",
        "status": "scored", "tier": "MEDIUM", "evidence": 0.7149, "axes": {"overall_risk": "MEDIUM"},
        "scored_at": datetime.now(timezone.utc), "model_version": "v5", "trusted_cap": False, "held_back": False}
NUMBER_CALLED_EVIDENCE = re.compile(r"evidence\s+[01]\.\d", re.I)


def test_page_badge_and_mcp_text_name_the_number_correctly():
    page, badge = P.render_page(VIEW), P.render_badge(VIEW)
    text = M._assessment_text(M.assessment_payload(VIEW))
    for out in (page, badge, text):
        assert "model certainty 0.71" in out
        assert not NUMBER_CALLED_EVIDENCE.search(out)
    assert P.CERTAINTY_NOTE in page and P.DISCLAIMER in page and P.DISCLAIMER in badge


def test_mcp_keeps_the_old_field_for_existing_readers():
    p = M.assessment_payload(VIEW)
    assert p["evidence"] == p["model_certainty"] == 0.71
    assert p["model_certainty_note"] == P.CERTAINTY_NOTE


def test_no_number_means_no_note():
    v = {**VIEW, "evidence": None}
    assert "model certainty" not in P.render_badge(v) and P.CERTAINTY_NOTE not in P.render_page(v)
    assert "model certainty" not in M._assessment_text(M.assessment_payload(v))


def test_brand_formats():
    b = json.loads((pathlib.Path(P.__file__).parent / "brand" / "brand.json").read_text(encoding="utf-8"))
    for k in ("badge_format", "attribution"):
        assert "model certainty" in b[k] and "evidence {" not in b[k]
