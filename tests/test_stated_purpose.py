"""The "describes itself as offensive security tooling" line: reviewed, quoted, and outside the rating."""
import json
import re
from datetime import datetime, timezone

import pytest

from app import mcp_endpoint as M
from app import public_pages as P
from app import stated_purpose as S

SID, QUOTE = "abc123", "penetration testing <tools>"


@pytest.fixture(autouse=True)
def reviewed(monkeypatch):
    monkeypatch.delenv("STATED_PURPOSE", raising=False)
    monkeypatch.setattr(S, "_reviewed", lambda: {SID: QUOTE})


def _view(**kw):
    v = {"server_id": SID, "name": "demo/server", "url": "https://github.com/demo/server",
         "source": "github", "description": "Runs  Penetration testing\n<tools> for you.", "status": "scored",
         "tier": "MEDIUM", "evidence": 0.71, "axes": {"overall_risk": "MEDIUM", "auth_strength": "UNKNOWN"},
         "scored_at": datetime(2026, 12, 20, tzinfo=timezone.utc), "model_version": "v5",
         "trusted_cap": False, "held_back": False}
    v.update(kw)
    return v


def test_line_shows_with_source_escaped_quote_and_dispute_link():
    h = P.render_page(_view())
    line = re.search(r'<p class="note"><b>Describes itself.*?</p>', h).group(0)
    assert "Its description says" in line and "penetration testing &lt;tools&gt;" in line
    assert "does not change the rating" in line and "/dispute#server_id=abc123" in line


@pytest.mark.parametrize("change", [{"server_id": "other"}, {"description": "Reads files."}, {"description": None}])
def test_no_line_when_not_reviewed_or_listing_no_longer_says_so(change):
    v = _view(**change)
    assert S.LABEL not in P.render_page(v)
    assert "stated_purpose" not in M.assessment_payload(v)


def test_off_switch(monkeypatch):
    monkeypatch.setenv("STATED_PURPOSE", "0")
    assert S.LABEL not in P.render_page(_view())
    assert "stated_purpose" not in M.assessment_payload(_view())


@pytest.mark.parametrize("v", [_view(), _view(tier="CRITICAL"), _view(status="unassessed", tier=None, axes={})])
def test_only_the_line_changes(monkeypatch, v):
    page, badge, index, mcp = P.render_page(v), P.render_badge(v), P.indexable(v), M.assessment_payload(v)
    monkeypatch.setenv("STATED_PURPOSE", "0")
    off = P.render_page(v)
    assert re.sub(r'<p class="note"><b>Describes itself.*?</p>', "", page) == off and page != off
    assert P.render_badge(v) == badge and P.indexable(v) == index
    assert mcp.pop("stated_purpose")["quote"] == QUOTE
    assert M.assessment_payload(v) == mcp


def test_mcp_text_names_the_source():
    text = M._assessment_text(M.assessment_payload(_view()))
    assert f'its description says "{QUOTE}"' in text and S.NOTE in text


def test_reviewed_list_is_well_formed():
    servers = json.loads(S.DATA.read_text(encoding="utf-8"))["servers"]
    assert servers
    for sid, quote in servers.items():
        assert re.fullmatch(r"[0-9a-f]{16}|[0-9a-f]{32}", sid), sid
        assert len(quote.strip()) >= 5, sid
