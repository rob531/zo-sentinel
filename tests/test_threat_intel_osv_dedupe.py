"""OSV dedupe -- the check that never matched.

process_osv_vulns() asked threat_already_recorded(server, 'osv:<id>', 'osv:<id>')
but writes evidence 'OSV:<id> | ...'. The check used a case-sensitive LIKE on
evidence, so it never found the row it had just written, and every hourly cycle
re-appended every advisory. Prod on 2026-12-05: 122,204 OSV rows for 1,167
distinct (server, advisory) pairs; one pair alone held 745 copies.

The fake write_service below applies SQL LIKE the way DuckDB/Postgres do
(case-sensitive), so the negative control reproduces the prod duplication.
"""

import contextlib
import io
import os
import re
import types

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(REPO, "threat_intel_ingestor.py")

PRE_FIX_CHECK = '''def threat_already_recorded(server_id, threat_type, article_url):
    result = ws_query(f"SELECT 1 FROM mcp_threat_associations WHERE server_id = '{server_id}' AND threat_type = '{threat_type}' AND evidence LIKE '%{article_url[:50]}%' LIMIT 1")
    return result and result.get('rows') and len(result['rows']) > 0
'''


@contextlib.contextmanager
def _no_makedirs():
    real = os.makedirs
    os.makedirs = lambda *a, **k: None
    try:
        yield
    finally:
        os.makedirs = real


def _load(src_text):
    mod = types.ModuleType("tii_dedupe")
    mod.__file__ = SRC
    with _no_makedirs():
        exec(compile(src_text, SRC, "exec"), mod.__dict__)
    return mod


def _like(value, pattern):
    rx = "^" + "".join(".*" if c == "%" else "." if c == "_" else re.escape(c) for c in pattern) + "$"
    return re.match(rx, value, re.S) is not None


def _wire(mod, down=False):
    table = []
    mod.log = lambda *a, **k: None
    mod.get_mcp_servers_for_osv_scan = lambda: [
        {"server_id": "s1", "name": "n", "url": "https://npmjs.com/package/left-pad"}]
    vuln = {"id": "GHSA-xxxx-yyyy-zzzz", "summary": "mcp server package RCE", "severity": []}
    mod.query_osv = lambda eco, pkg: ([vuln] if eco == "npm" else [])

    def ws_query(sql):
        if down:
            return None
        sid = re.search(r"server_id = '((?:[^']|'')*)'", sql).group(1).replace("''", "'")
        tt = re.search(r"threat_type = '((?:[^']|'')*)'", sql).group(1).replace("''", "'")
        m = re.search(r"(LOWER\(evidence\)|evidence) LIKE '((?:[^']|'')*)'", sql)
        rows = []
        for r in table:
            if r["server_id"] != sid or r["threat_type"] != tt:
                continue
            if m:
                ev = r["evidence"].lower() if m.group(1).startswith("LOWER") else r["evidence"]
                if not _like(ev, m.group(2).replace("''", "'")):
                    continue
            rows.append({"1": 1})
        return {"rows": rows[:1]}

    def ws_write(t, row):
        table.append(row)
        return {"ok": True}

    mod.ws_query = ws_query
    mod.ws_write = ws_write
    return table


def _cycles(mod, n):
    for _ in range(n):
        mod.process_osv_vulns()


def test_three_cycles_write_one_row():
    mod = _load(io.open(SRC, encoding="utf-8").read())
    table = _wire(mod)
    _cycles(mod, 3)
    assert len(table) == 1


def test_negctl_pre_fix_check_duplicates_every_cycle():
    src = io.open(SRC, encoding="utf-8").read()
    start = src.index("def threat_already_recorded(")
    end = src.index("\ndef ", start + 1) + 1
    pre = src[:start] + PRE_FIX_CHECK + "\n" + src[end:]
    pre = pre.replace("if threat_already_recorded(server_id, f'osv:{vuln_id}', source='osv'):",
                      "if threat_already_recorded(server_id, f'osv:{vuln_id}', f'osv:{vuln_id}'):")
    assert "f'osv:{vuln_id}', f'osv:{vuln_id}')" in pre, "call site moved: update this test"
    mod = _load(pre)
    table = _wire(mod)
    _cycles(mod, 3)
    assert len(table) == 3, "pre-fix source must reproduce the prod duplication"


def test_write_service_down_fails_closed():
    mod = _load(io.open(SRC, encoding="utf-8").read())
    table = _wire(mod, down=True)
    _cycles(mod, 2)
    assert table == []


def test_fragment_is_case_insensitive_and_quotes_escaped():
    mod = _load(io.open(SRC, encoding="utf-8").read())
    table = _wire(mod)
    table.append({"server_id": "o'brien/mcp", "threat_type": "article_intel",
                  "evidence": "Article: X | URL https://Example.com/A"})
    assert mod.threat_already_recorded("o'brien/mcp", "article_intel", "https://example.com/a")
    assert not mod.threat_already_recorded("o'brien/mcp", "article_intel", "https://other.org")
