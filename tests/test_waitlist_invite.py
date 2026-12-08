"""Waitlist auto-invite: filtering, per-run cap, dry-run, and no-key behaviour."""
from app import waitlist_invite as wi


def _fake(entries, calls):
    def api(method, path, body=None):
        calls.append((method, path, body))
        if method == "GET":
            return {"data": entries, "total_count": len(entries)}
        return {}
    return api


def test_self_test_passes():
    assert wi.self_test() == 0


def test_invites_only_real_addresses():
    entries = [
        {"id": "a", "email_address": "jane@acme.io"},
        {"id": "b", "email_address": "test@acme.io"},
        {"id": "c", "email_address": "x@mailinator.com"},
        {"id": "d", "email_address": "robin@ai-assaymark.ai"},
        {"id": "e", "email_address": "<svg>@evil.com"},
    ]
    calls = []
    rep = wi.run_once(api=_fake(entries, calls))
    posts = [p for m, p, _ in calls if m == "POST"]
    assert posts == ["/waitlist_entries/a/invite"]
    assert rep["invited"] == 1 and rep["pending"] == 5 and rep["eligible"] == 1
    assert sum(rep["skipped"].values()) == 4
    # never leaks a full address
    assert "jane@acme.io" not in str(rep)


def test_cap_holds_everything():
    entries = [{"id": str(i), "email_address": f"p{i}@acme.io"} for i in range(5)]
    calls = []
    rep = wi.run_once(api=_fake(entries, calls), max_invites=3)
    assert rep["held_over_cap"] and rep["invited"] == 0
    assert not [c for c in calls if c[0] == "POST"]


def test_dry_run_posts_nothing():
    calls = []
    rep = wi.run_once(api=_fake([{"id": "a", "email_address": "jane@acme.io"}], calls),
                      dry_run=True)
    assert rep["invited"] == 0 and not [c for c in calls if c[0] == "POST"]


def test_no_key_is_unknown_not_crash(monkeypatch):
    monkeypatch.delenv("CLERK_SECRET_KEY", raising=False)
    rep = wi.run_once()
    assert rep["status"] == "unknown"


def test_invite_error_counted_not_raised():
    def api(method, path, body=None):
        if method == "GET":
            return {"data": [{"id": "a", "email_address": "jane@acme.io"}]}
        raise wi.ClerkError("HTTP 422 already invited")
    rep = wi.run_once(api=api)
    assert rep["errors"] == 1 and rep["invited"] == 0 and rep["status"] == "ok"


def test_background_disabled_without_key(monkeypatch):
    monkeypatch.delenv("CLERK_SECRET_KEY", raising=False)
    assert wi.start_background() is False
