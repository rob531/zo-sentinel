"""official_registry_import against a real Postgres (IDENTITY_TEST_PG = DSN file); skipped otherwise."""
import json
import os
import pathlib
import subprocess
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_official_registry_import import entry  # noqa: E402

DSN = os.environ.get("IDENTITY_TEST_PG")
pytestmark = pytest.mark.skipif(not DSN, reason="IDENTITY_TEST_PG not set")
ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_insert_is_unassessed_idempotent_and_undoable(tmp_path):
    import psycopg2
    con = psycopg2.connect(open(DSN).read().strip())
    con.autocommit = True
    cur = con.cursor()
    cur.execute("DELETE FROM server_identity; DELETE FROM mcp_server_registry")
    cur.execute("INSERT INTO mcp_server_registry(server_id, registry_source, url, name, risk_tier) "
                "VALUES ('g', 'github', 'https://github.com/x/foo', 'x/foo', 'LOW')")
    cur.execute("INSERT INTO server_identity(server_id, base_key, identity_key, identity_class, "
                "canonical_server_id, rule) VALUES ('g', 'github.com/x/foo', 'github.com/x/foo', 'single', 'g', 't')")
    cur.execute("INSERT INTO mcp_server_registry(server_id, registry_source, url, name, risk_tier, metadata) VALUES "
                "('p', 'pulsemcp', 'https://github.com/p/old', 'p', 'LOW', %s)",
                ('{"remotes": [{"url": "https://pulse.acme.io/mcp"}]}',))
    cur.execute("INSERT INTO server_identity(server_id, base_key, identity_key, identity_class, canonical_server_id, "
                "rule) VALUES ('p', 'github.com/p/old', 'github.com/p/old', 'single', 'p', 't')")
    src = tmp_path / "l.jsonl"
    es = [entry("io.github.x/foo", repo="https://github.com/x/foo"),
          entry("a/one", repo="https://github.com/a/one"), entry("b/two", repo="https://github.com/b/two"),
          entry("p/new", repo="https://github.com/p/new", remote="https://pulse.acme.io/mcp"),
          entry("a/hosted", remote="https://tools.acme.io/mcp")]
    src.write_text("".join(json.dumps(e) + "\n" for e in es), encoding="utf-8")
    code = ("import sys; sys.path[:0] = ['harvest', 'tools/canonical']; import official_registry_import as o; "
            "o.MIN_LIST = 1; sys.exit(o.main(sys.argv[1:]))")

    def run(*a):
        p = subprocess.run([sys.executable, "-c", code, "--from", str(src), "--backlog", "--max-new", "50",
                            "--dsn-file", DSN, *a], cwd=ROOT, capture_output=True, text=True,
                           env={**os.environ, "IDENTITY_NO_PROXY": "1"})
        assert p.returncode == 0, p.stdout + p.stderr
        return json.loads(p.stdout.splitlines()[-1])
    report = run()
    assert report["new"] == 2 and report["held_back"] == {"no_repository": 1, "repo_linked": 0, "endpoint_held": 1}
    cur.execute("SELECT count(*) FROM mcp_server_registry")
    assert cur.fetchone()[0] == 2                                     # report only: nothing written
    first = run("--apply")
    assert first["inserted"] == 2 and first["same_server_held"] == 1
    assert "inserted" not in run("--apply")                            # second run finds nothing new
    src.write_text(json.dumps(es[-1]) + "\n", encoding="utf-8")      # only a held-back entry left: exit 0
    left = run("--apply")
    assert left["ok"] and left["to_insert"] == 0 and "inserted" not in left
    cur.execute("SELECT DISTINCT risk_tier, trust_score FROM mcp_server_registry WHERE server_id NOT IN ('g', 'p')")
    assert cur.fetchall() == [("unassessed", None)]
    cur.execute("DELETE FROM mcp_server_registry WHERE registry_source = 'mcp_registry' "
                "AND metadata::jsonb->>'harvest_run' = %s", (first["run_id"],))
    assert cur.rowcount == 2
