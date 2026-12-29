"""OSV scan rotation -- the scan that looked at the same 500 servers forever.

get_mcp_servers_for_osv_scan() used `ORDER BY trust_score ASC NULLS FIRST
LIMIT 500`. Once every server had a trust_score, each hourly cycle rescanned
the same bottom 500. Prod on 2026-12-29: 22 cycles in a row reported "scanned
500 servers, recorded 0 vulnerabilities" while 4,854 of 5,354 servers were
never scanned.

The fake write_service below answers the registry query the way a database
would (WHERE server_id > x, ORDER BY, LIMIT), so the negative control
reproduces the stall.
"""

import contextlib
import io
import os
import re
import types

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(REPO, "threat_intel_ingestor.py")

PRE_FIX_SELECT = '''def get_mcp_servers_for_osv_scan():
    result = ws_query("""
        SELECT server_id, name, url
        FROM mcp_server_registry
        ORDER BY trust_score ASC NULLS FIRST
        LIMIT 500
    """)
    if result and result.get('rows'):
        return result['rows']
    return []

def commit_osv_scan_cursor():
    pass

'''


@contextlib.contextmanager
def _no_makedirs():
    real = os.makedirs
    os.makedirs = lambda *a, **k: None
    try:
        yield
    finally:
        os.makedirs = real


def _load(src_text, tmp_path):
    mod = types.ModuleType("tii_rotation")
    mod.__file__ = SRC
    with _no_makedirs():
        exec(compile(src_text, SRC, "exec"), mod.__dict__)
    mod.log = lambda *a, **k: None
    mod.OSV_CURSOR_FILE = str(tmp_path / "osv_cursor")
    return mod


def _registry(n, dupes=()):
    rows = [{"server_id": "srv-%05d" % i, "name": "n%d" % i,
             "url": "https://npmjs.com/package/pkg%d" % i, "trust_score": 20.0 + i * 0.01}
            for i in range(n)]
    for i in dupes:  # append-only register: the same server listed again
        rows.append(dict(rows[i]))
    return rows


def _wire(mod, registry, state=None):
    state = state if state is not None else {"down": False}
    scanned = []
    mod.query_osv = lambda eco, pkg: (scanned.append(pkg) or []) if eco == "npm" else []

    def ws_query(sql):
        if state["down"]:
            return None
        if "mcp_server_registry" not in sql:
            return {"rows": []}
        rows = list(registry)
        m = re.search(r"server_id > '((?:[^']|'')*)'", sql)
        if m:
            cur = m.group(1).replace("''", "'")
            rows = [r for r in rows if r["server_id"] > cur]
        if "ORDER BY trust_score" in sql:
            rows.sort(key=lambda r: r["trust_score"])
        else:
            rows.sort(key=lambda r: r["server_id"])
        limit = int(re.search(r"LIMIT\s+(\d+)", sql).group(1))
        return {"rows": [{k: r[k] for k in ("server_id", "name", "url")} for r in rows[:limit]]}

    mod.ws_query = ws_query
    mod.ws_write = lambda t, row: {"ok": True}
    return scanned, state


def _src():
    return io.open(SRC, encoding="utf-8").read()


def test_cycles_cover_the_whole_register_then_wrap(tmp_path):
    mod = _load(_src(), tmp_path)
    scanned, _ = _wire(mod, _registry(1234))
    for _ in range(3):                      # 500 + 500 + 234
        mod.process_osv_vulns()
    assert len(scanned) == 1234 and len(set(scanned)) == 1234
    mod.process_osv_vulns()                 # wraps to the start
    assert scanned[1234:] == scanned[:500]


def test_exact_multiple_of_batch_wraps(tmp_path):
    mod = _load(_src(), tmp_path)
    scanned, _ = _wire(mod, _registry(1000))
    for _ in range(3):
        mod.process_osv_vulns()
    assert len(set(scanned)) == 1000
    assert scanned[1000:] == scanned[:500]


def test_cursor_survives_a_restart(tmp_path):
    reg = _registry(1234)
    mod = _load(_src(), tmp_path)
    first, _ = _wire(mod, reg)
    mod.process_osv_vulns()
    mod2 = _load(_src(), tmp_path)          # fresh process, same cursor file
    second, _ = _wire(mod2, reg)
    mod2.process_osv_vulns()
    assert not set(first) & set(second)
    assert len(first) == len(second) == 500


def test_unwritable_cursor_file_still_rotates(tmp_path):
    mod = _load(_src(), tmp_path)
    mod.OSV_CURSOR_FILE = str(tmp_path / "missing_dir" / "osv_cursor")
    scanned, _ = _wire(mod, _registry(1234))
    for _ in range(3):
        mod.process_osv_vulns()
    assert len(set(scanned)) == 1234


def test_write_service_down_keeps_place(tmp_path):
    mod = _load(_src(), tmp_path)
    scanned, state = _wire(mod, _registry(1234))
    mod.process_osv_vulns()
    state["down"] = True
    assert mod.process_osv_vulns() == 0
    state["down"] = False
    mod.process_osv_vulns()
    assert len(scanned) == 1000 and len(set(scanned)) == 1000


def test_repeated_rows_and_new_servers_do_not_skip_anyone(tmp_path):
    reg = _registry(1234, dupes=range(0, 600, 3))
    mod = _load(_src(), tmp_path)
    scanned, _ = _wire(mod, reg)
    mod.process_osv_vulns()
    reg.append({"server_id": "srv-00000a", "name": "new", "trust_score": 1.0,
                "url": "https://npmjs.com/package/brand-new"})   # sorts before the cursor
    reg.append({"server_id": "zzz-late", "name": "late", "trust_score": 1.0,
                "url": "https://npmjs.com/package/late"})
    for _ in range(12):
        mod.process_osv_vulns()
    assert set(scanned) == {"pkg%d" % i for i in range(1234)} | {"brand-new", "late"}


def test_quote_in_server_id_is_escaped(tmp_path):
    mod = _load(_src(), tmp_path)
    mod.OSV_SCAN_BATCH = 2
    reg = [{"server_id": sid, "name": "n", "trust_score": 1.0,
            "url": "https://npmjs.com/package/p%d" % i}
           for i, sid in enumerate(["a", "b'c", "d", "e"])]
    scanned, _ = _wire(mod, reg)
    mod.process_osv_vulns()
    mod.process_osv_vulns()
    assert sorted(scanned) == ["p0", "p1", "p2", "p3"]


def test_negctl_pre_fix_select_rescans_the_same_500(tmp_path):
    src = _src()
    start = src.index("def get_mcp_servers_for_osv_scan(")
    end = src.index("def get_npm_packages_from_facts(")
    mod = _load(src[:start] + PRE_FIX_SELECT + src[end:], tmp_path)
    scanned, _ = _wire(mod, _registry(1234))
    for _ in range(3):
        mod.process_osv_vulns()
    assert len(scanned) == 1500 and len(set(scanned)) == 500, \
        "pre-fix source must reproduce the prod stall"
