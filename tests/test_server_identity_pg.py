"""server_identity sync against a real Postgres (0018 applied). Runs when
IDENTITY_TEST_PG points at a libpq DSN file for a scratch database; skipped otherwise."""
import json
import os
import pathlib
import subprocess
import sys

import pytest

DSN = os.environ.get("IDENTITY_TEST_PG")
pytestmark = pytest.mark.skipif(not DSN, reason="IDENTITY_TEST_PG not set")
ROOT = pathlib.Path(__file__).resolve().parents[1]


def _run(tmp, *args):
    env = {**os.environ, "IDENTITY_NO_PROXY": "1", "IDENTITY_SYNC_OFF": str(tmp / "off"),
           "IDENTITY_EVENTS": str(tmp / "events.jsonl")}
    p = subprocess.run([sys.executable, str(ROOT / "tools/canonical/identity_sync.py"), "--dsn-file", DSN,
                        "--flag", str(tmp / "flag.json"), *args], capture_output=True, text=True, env=env)
    lines = [ln for ln in p.stdout.splitlines() if ln.startswith("{")]
    return p.returncode, [json.loads(ln) for ln in lines]


@pytest.fixture()
def con():
    import psycopg2
    c = psycopg2.connect(open(DSN).read().strip())
    cur = c.cursor()
    cur.execute("DELETE FROM server_identity; DELETE FROM mcp_server_registry")
    for r in [("gh", "github", "https://github.com/x/foo", "x/foo", "LOW"),
              ("gl", "glama", "https://github.com/x/foo", "Foo", "CRITICAL"),
              ("s", "glama", "https://github.com/y/solo", "solo", "HIGH")]:
        cur.execute("INSERT INTO mcp_server_registry(server_id, registry_source, url, name, risk_tier, first_seen) "
                    "VALUES (%s,%s,%s,%s,%s, now() - interval '1 day')", r)
    c.commit()
    yield c
    c.close()


def test_backfill_idempotent_check_and_guards(con, tmp_path):
    rc, out = _run(tmp_path, "--check")
    assert rc == 2 and (tmp_path / "flag.json").exists()           # unassigned before backfill
    rc, out = _run(tmp_path, "--apply")
    assert "empty" in out[0]["skipped"]                               # no unattended backfill
    rc, out = _run(tmp_path, "--full", "--apply")
    assert rc == 0 and out[0]["changed"] == 3
    rc, out = _run(tmp_path, "--full", "--apply")
    assert out[0]["changed"] == 0                                     # idempotent
    rc, out = _run(tmp_path, "--check")
    assert rc == 0 and not (tmp_path / "flag.json").exists() and out[0]["alias_listings"] == 1


def test_orphan_singleton_pruned_and_kill_switch(con, tmp_path):
    _run(tmp_path, "--full", "--apply")
    cur = con.cursor()
    cur.execute("DELETE FROM mcp_server_registry WHERE server_id = 's'"); con.commit()
    rc, out = _run(tmp_path, "--apply", "--check")
    assert rc == 0, out
    cur.execute("SELECT count(*) FROM server_identity WHERE server_id = 's'")
    assert cur.fetchone()[0] == 0
    (tmp_path / "off").write_text("x")
    cur.execute("DELETE FROM server_identity"); con.commit()
    rc, out = _run(tmp_path, "--apply", "--check")
    assert rc == 0 and "kill switch" in out[0]["skipped"]
    cur.execute("SELECT count(*) FROM server_identity")
    assert cur.fetchone()[0] == 0                                     # nothing repopulated


def test_proven_link_joins_and_undo_restores(con, tmp_path):
    cur = con.cursor()
    cur.execute("INSERT INTO mcp_server_registry(server_id, registry_source, url, name, risk_tier, first_seen) VALUES "
                "('p', 'npm', 'https://www.npmjs.com/package/foo', 'foo', 'HIGH', now() - interval '1 day')")
    con.commit()
    links = tmp_path / "links.jsonl"
    os.environ["IDENTITY_LINKS"] = str(links)
    try:
        def canon():
            con.rollback()
            cur.execute("SELECT server_id, canonical_server_id FROM server_identity")
            return dict(cur.fetchall())
        _run(tmp_path, "--full", "--apply")
        before = canon()
        assert before["p"] == "p"
        sys.path.insert(0, str(ROOT / "tools/canonical"))
        import identity_switch as W
        want = {"p": "github.com/x/foo"}
        rows = W.load(con, want)                                          # the preview reads whole groups
        keep, _, moved = W.vet(rows, want, {"p": "proof"})
        assert set(rows) == {"p", "gh", "gl"} and keep == want
        predicted = {**before, **{r["server_id"]: main for r, _, main in moved}}
        links.write_text('{"server_id": "p", "repo": "github.com/x/foo"}\n')
        rc, out = _run(tmp_path, "--apply", "--check")                    # the hourly pass picks it up
        assert rc == 0 and out[0]["changed"] == 1 and canon() == {**before, "p": before["gh"]} == predicted
        assert _run(tmp_path, "--apply")[1][0]["changed"] == 0            # and settles
        ev = [json.loads(ln) for ln in (tmp_path / "events.jsonl").read_text().splitlines()]
        assert ev[-1] == {"event": "committed", "run": ev[-2]["run"]}
        assert (ev[-2]["server_id"], ev[-2]["from"]["main"], ev[-2]["to"]["main"]) == ("p", "p", before["gh"])
        assert _run(tmp_path, "--full", "--dry-run")[0] == 0 and _run(tmp_path, "--full", "--apply")[1][0]["changed"] == 0
        with links.open("a") as f:
            f.write('{"server_id": "p", "repo": null}\n')
        rc, out = _run(tmp_path, "--apply", "--check")
        assert rc == 0 and canon() == before
    finally:
        del os.environ["IDENTITY_LINKS"]
