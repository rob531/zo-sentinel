"""LABEL_BASIS: what each axis label rests on. Off by default; switching it on changes no label or tier."""
from datetime import datetime, timedelta, timezone

from app import mcp_endpoint as M, public_pages as P


def _view(**kw):
    v = {"server_id": "abc", "name": "demo", "url": None, "source": "github", "description": "A demo server.",
         "status": "scored", "tier": "HIGH", "evidence": 0.61,
         "axes": {"overall_risk": "HIGH", "auth_strength": "STRONG", "capability_breadth": "UNKNOWN",
                  "maintainer_trust": "UNKNOWN_AUTHOR"},
         "axis_evidence": {"auth_strength": "Observed 2026-12-20: the server asks for OAuth sign-in."},
         "scored_at": datetime.now(timezone.utc) - timedelta(days=3), "model_version": "v5",
         "trusted_cap": False, "held_back": False}
    v.update(kw)
    return v


def test_off_by_default_page_and_answer_are_untouched(monkeypatch):
    monkeypatch.delenv("LABEL_BASIS", raising=False)
    assert P.axis_basis(_view()) == {}
    page, ans = P.render_page(_view()), M.assessment_payload(_view())
    assert "Rests on:" not in page and "No answer held:" not in page and "axis_basis" not in ans
    for off in ("0", "", "true", "yes", "on"):      # only the exact value 1 switches it on
        monkeypatch.setenv("LABEL_BASIS", off)
        assert P.axis_basis(_view()) == {}


def test_on_adds_lines_and_changes_no_label(monkeypatch):
    v = _view()
    monkeypatch.delenv("LABEL_BASIS", raising=False)
    before_page, before = P.render_page(v), M.assessment_payload(v)
    monkeypatch.setenv("LABEL_BASIS", "1")
    page, ans = P.render_page(v), M.assessment_payload(v)
    b = P.axis_basis(v)
    assert b["auth_strength"]["basis"] == "OBSERVED" and "our own passive check" in b["auth_strength"]["line"]
    assert b["capability_breadth"]["basis"] == "NOT_SEEN"
    assert b["capability_breadth"]["unknown_reason"] in ("COULD_NOT_SEE", "LOOKED_AND_ABSENT", "NOT_APPLICABLE", "NOT_YET_EXPECTED")
    assert b["maintainer_trust"]["line"].startswith("No answer held:")
    assert "overall_risk" not in b                    # the six rated axes only
    assert "Rests on: seen by our own passive check." in page and "No answer held:" in page
    # every existing answer field is identical; only axis_basis is new
    assert {k: x for k, x in ans.items() if k != "axis_basis"} == before
    assert ans["tier"] == before["tier"] and ans["axes"] == before["axes"]
    # the page differs only by added help lines
    import re
    strip = lambda h: re.sub(r'<div class="help">(Rests on|No answer held):[^<]*</div>', "", h)
    assert strip(page) == strip(before_page) == before_page


def test_on_but_nothing_to_say_for_hidden_or_unassessed(monkeypatch):
    monkeypatch.setenv("LABEL_BASIS", "1")
    for v in (_view(held_back=True), _view(status="pending"), _view(axes={})):
        assert P.axis_basis(v) == {}
        P.render_page(v)
        assert "axis_basis" not in M.assessment_payload(v)
    # broken evidence shapes never raise and never read as an answer
    b = P.axis_basis(_view(axis_evidence="junk", rating_evidence=[1, 2], scored_at=None))
    assert b["capability_breadth"]["basis"] == "NOT_SEEN"
