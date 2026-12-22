"""CSP must allow production Clerk's Frontend API host and must report.

Live 2026-12-22: the pk_live key on /app decodes to clerk.ai-assaymark.ai, the
host clerk-js loads from. The report-only CSP allowed only *.clerk.com and
*.clerk.accounts.dev (neither matches) and had no report-uri, so enforcing it
would block sign-in and nobody could have seen the violations.

Two poles: on the unpatched header these assertions fail (host absent, no
report-uri, POST /api/csp-report 404/405); patched, they pass.
"""
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app import main as M  # noqa: E402

FAPI = "https://clerk.ai-assaymark.ai"


def _policy(c):
    r = c.get("/health")
    h = r.headers.get("content-security-policy-report-only") or r.headers.get("content-security-policy")
    assert h, "no CSP header on a plain response"
    out = {}
    for part in h.split(";"):
        toks = part.split()
        if toks:
            out[toks[0]] = toks[1:]
    return out


@pytest.fixture()
def client():
    return TestClient(M.app)


@pytest.mark.parametrize("directive", ["script-src", "connect-src", "frame-src"])
def test_prod_clerk_fapi_host_is_allowed(client, directive):
    pol = _policy(client)
    assert FAPI in pol.get(directive, []), "%s does not allow %s" % (directive, FAPI)


def test_no_scheme_wide_script_source(client):
    # Widening script-src to https: or * would also "allow" the host; refuse it.
    srcs = _policy(client)["script-src"]
    assert "https:" not in srcs and "*" not in srcs


def test_policy_has_report_uri_served_by_post(client):
    pol = _policy(client)
    assert pol.get("report-uri") == ["/api/csp-report"]
    body = {"csp-report": {"document-uri": "https://ai-assaymark.ai/app?secret=1",
                           "effective-directive": "script-src-elem",
                           "blocked-uri": "https://evil.example/x.js?q=1"}}
    before = M._CSP_REPORTS.get(("script-src-elem", "evil.example"), 0)
    r = client.post("/api/csp-report", json=body,
                    headers={"content-type": "application/csp-report"})
    assert r.status_code == 204
    assert M._CSP_REPORTS[("script-src-elem", "evil.example")] == before + 1
    assert "secret" not in repr(dict(M._CSP_REPORTS))


@pytest.mark.parametrize("raw", [
    b"", b"not json", b"[]", b'{"csp-report": 3}', b'{"csp-report": {}}',
    # Argon QA-20261222T052952Z-5836: malformed IPv6 netloc raised ValueError -> 500
    b'{"csp-report": {"effective-directive": "script-src", "blocked-uri": "https://[bad"}}',
    b'{"csp-report": {"effective-directive": "script-src", "blocked-uri": "https://[::1:80"}}',
    b'{"csp-report": {"effective-directive": ["a", "b"], "blocked-uri": "inline"}}',
    b'{"csp-report": {"effective-directive": "   ", "blocked-uri": "inline"}}',
    b"[" * 6000 + b"]" * 6000,  # deep nesting under the size cap: RecursionError
], ids=lambda b: "len%d" % len(b))
def test_garbage_reports_are_204_and_not_counted(client, raw):
    n = sum(M._CSP_REPORTS.values())
    r = client.post("/api/csp-report", content=raw, headers={"content-type": "application/csp-report"})
    assert r.status_code == 204
    assert sum(M._CSP_REPORTS.values()) == n


def test_oversized_report_is_dropped(client):
    n = sum(M._CSP_REPORTS.values())
    pad = "x" * (M._CSP_REPORT_MAX + 10)
    raw = ('{"csp-report": {"effective-directive": "img-src", "blocked-uri": "https://a.example/%s"}}' % pad).encode()
    r = client.post("/api/csp-report", content=raw, headers={"content-type": "application/csp-report"})
    assert r.status_code == 204
    assert sum(M._CSP_REPORTS.values()) == n


def test_distinct_keys_are_capped_and_overflow_is_counted(client, monkeypatch):
    monkeypatch.setattr(M, "_CSP_REPORTS", M._Counter())
    extra = 25
    for i in range(M._CSP_REPORT_KEYS + extra):
        raw = ('{"csp-report": {"effective-directive": "img-src", "blocked-uri": "https://h%d.example/"}}' % i).encode()
        client.post("/api/csp-report", content=raw, headers={"content-type": "application/csp-report"})
    assert len(M._CSP_REPORTS) == M._CSP_REPORT_KEYS
    assert M._CSP_REPORTS[M._CSP_OVERFLOW] == extra + 1  # never silently dropped


def test_report_fields_cannot_forge_log_lines(client, monkeypatch, caplog):
    # Argon QA-20261222T052952Z-5836: CR/LF in directive / non-URL blocked-uri reached the log raw
    monkeypatch.setattr(M, "_CSP_REPORTS", M._Counter())
    raw = (b'{"csp-report": {"effective-directive": "script-src\\nCRITICAL:forged=1", '
           b'"blocked-uri": "inline\\r\\nWARNING:fake_log=1"}}')
    with caplog.at_level("WARNING", logger="csp"):
        r = client.post("/api/csp-report", content=raw, headers={"content-type": "application/csp-report"})
    assert r.status_code == 204
    (key,) = M._CSP_REPORTS
    assert key[0] == "script-src"
    assert "\n" not in key[1] and "\r" not in key[1] and " " not in key[1]
    assert all("\n" not in rec.getMessage() and "\r" not in rec.getMessage() for rec in caplog.records)
