"""A GitHub name answered by another repository id is another repository: it starts unassessed."""
import importlib.util
import json
import pathlib
import sys
import types

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools" / "canonical"), str(ROOT / "harvest")]


@pytest.fixture()
def imp(tmp_path, monkeypatch):
    if importlib.util.find_spec("psycopg2") is None:
        extras = types.ModuleType("psycopg2.extras")
        extras.execute_values = None
        monkeypatch.setitem(sys.modules, "psycopg2", types.ModuleType("psycopg2"))
        monkeypatch.setitem(sys.modules, "psycopg2.extras", extras)
    spec = importlib.util.spec_from_file_location("sprint_import_under_test", ROOT / "harvest" / "sprint_import.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.said = []
    monkeypatch.setattr(m, "log", m.said.append)
    monkeypatch.setattr(m, "REPO_CHANGES_FILE", str(tmp_path / "changes.jsonl"), raising=False)
    return m


def harvest(tmp_path, name, *repos):
    p = tmp_path / name
    p.write_text("".join(json.dumps({
        "source": "github", "full_name": full, "html_url": "https://github.com/" + full, "description": desc,
        "gh_repo_id": rid, "fetched_at": at, "created_at": made}) + "\n" for full, rid, desc, at, made in repos))
    return str(p)


OLD = ("acme/ledger", 11, "The first project", "2026-10-01T00:00:00Z", "2024-01-01T00:00:00Z")
NEW = ("acme/ledger", 22, "A second project", "2026-12-01T00:00:00Z", "2026-11-01T00:00:00Z")
SAME = ("acme/other", 33, "Unchanged", "2026-12-01T00:00:00Z", "2024-01-01T00:00:00Z")


class Cursor:
    """Keeps the registry and the scores in dicts and answers the statements this step sends."""
    def __init__(self, reg, scores):
        self.reg, self.scores, self.events, self.sent, self.rows, self.rowcount = reg, scores, [], [], [], 0

    def execute(self, sql, p=()):
        q = " ".join(sql.split())
        self.sent.append(q)
        if q.startswith("SELECT server_id, gh_repo_id FROM mcp_server_registry"):
            self.rows = [(s, r["gh_repo_id"]) for s, r in self.reg.items() if r["gh_repo_id"] is not None]
        elif q.startswith("SELECT row_to_json(r) FROM mcp_server_registry"):
            self.rows = [(dict(self.reg[p[0]], server_id=p[0]),)]
        elif q.startswith("SELECT row_to_json(s) FROM mcp_llm_axis_scores"):
            self.rows = [(x,) for x in self.scores if x["server_id"] == p[0]]
        elif q.startswith("UPDATE mcp_server_registry SET"):
            url, desc, meta, rid, _now, _seen, _scanned, sid, was = p
            self.rowcount = int(self.reg[sid]["gh_repo_id"] == was)
            if self.rowcount:
                self.reg[sid].update(url=url, description=desc, metadata=meta, gh_repo_id=rid, risk_tier="unassessed")
        elif q.startswith("INSERT INTO score_change_events"):
            self.events += [(p[0], x["axis_name"], x["label"], None) for x in self.scores if x["server_id"] == p[1]]
        elif q.startswith("DELETE FROM mcp_llm_axis_scores"):
            self.scores[:] = [x for x in self.scores if x["server_id"] != p[0]]
        else:
            raise AssertionError(q)

    def fetchall(self):
        return self.rows

    def __iter__(self):
        return iter(self.rows)


class Con:
    done = 0

    def commit(self):
        self.done += 1

    def rollback(self):
        pass


def stored(imp, full, rid, tier="CRITICAL", at="2026-10-01T00:00:00Z"):
    return imp.sid_github(full), {"name": full, "url": "https://github.com/" + full, "description": "The first project",
                                  "registry_source": "github", "gh_repo_id": rid, "risk_tier": tier,
                                  "metadata": json.dumps({"harvested_at": at})}


def run(imp, tmp_path, *repos, reg):
    rows, bad = imp.rows_from_file(harvest(tmp_path, "h.jsonl", *repos))
    assert not bad
    scores = [{"server_id": s, "axis_name": "overall_risk", "label": r["risk_tier"]} for s, r in reg.items()]
    cur, con = Cursor(reg, scores), Con()
    return cur, con, imp.reset_changed_repositories(con, cur, imp.newest_observations(rows))


def test_another_repository_under_the_same_name_starts_unassessed(imp, tmp_path):
    reg = dict([stored(imp, "acme/ledger", 11), stored(imp, "acme/other", 33, "LOW")])
    sid, other = reg
    cur, con, said = run(imp, tmp_path, OLD, NEW, SAME, reg=reg)
    assert reg[sid]["risk_tier"] == "unassessed" and reg[sid]["gh_repo_id"] == 22
    assert reg[sid]["description"] == "A second project"          # what will be read when it is rated
    assert [x["server_id"] for x in cur.scores] == [other]          # the page reads its rating from here
    assert cur.events == [("repo-id:11>22", "overall_risk", "CRITICAL", None)]
    assert reg[other]["risk_tier"] == "LOW" and con.done == 1
    assert "different=1" in said and "reset=1" in said
    kept = [json.loads(x) for x in open(imp.REPO_CHANGES_FILE)]
    assert kept[0]["registry"]["risk_tier"] == "CRITICAL" and kept[0]["scores"][0]["label"] == "CRITICAL"
    # the next run finds nothing left to do
    assert "different=0" in imp.reset_changed_repositories(con, cur, imp.newest_observations(
        imp.rows_from_file(str(tmp_path / "h.jsonl"))[0]))


@pytest.mark.parametrize("repo,tier", [(NEW, "unassessed"), (OLD, "CRITICAL")])
def test_a_whole_import_run(imp, tmp_path, monkeypatch, repo, tier):
    reg = dict([stored(imp, "acme/ledger", 11)])
    sid = next(iter(reg))
    path = harvest(tmp_path, "h.jsonl", repo)

    class Whole(Cursor):
        def execute(self, sql, p=()):
            q = " ".join(sql.split())
            if q.startswith(("SET ", "SELECT registry_source, count")):
                self.rows = []
            elif q == "SELECT count(*) FROM mcp_server_registry":
                self.rows = [(len(self.reg),)]
            elif q == "SELECT server_id FROM mcp_server_registry":
                self.rows = [(s,) for s in self.reg]
            elif q.startswith("SELECT server_id, name, registry_source, url, description"):
                self.rows = [(s, r["name"], r["registry_source"], r["url"], r["description"]) for s, r in self.reg.items()]
            else:
                super().execute(sql, p)

        def fetchone(self):
            return self.rows[0]
    cur, con = Whole(reg, [{"server_id": sid, "axis_name": "overall_risk", "label": "CRITICAL"}]), Con()
    con.cursor, con.close = lambda: cur, lambda: None
    dsn = tmp_path / "dsn"
    dsn.write_text("postgres://u:p@h/d")
    monkeypatch.setattr(imp, "DSN_FILE", str(dsn))
    monkeypatch.setattr(imp, "DRY", False)
    monkeypatch.setattr(imp, "glob", types.SimpleNamespace(glob=lambda _p: [path]))
    monkeypatch.setattr(imp, "tunnel_provenance", lambda _p: ("own", ""))
    monkeypatch.setattr(imp, "socket", types.SimpleNamespace(create_connection=lambda *a: types.SimpleNamespace(close=lambda: None)))
    monkeypatch.setattr(imp, "psycopg2", types.SimpleNamespace(connect=lambda _d: con))
    history = []
    monkeypatch.setattr(imp, "execute_values", lambda _c, _sql, rows, page_size=0: history.extend(rows))
    monkeypatch.setitem(sys.modules, "identity_sync", types.SimpleNamespace(sync_incremental=lambda _c: {}))
    imp.main()
    assert reg[sid]["risk_tier"] == tier
    assert bool(cur.scores) == (tier == "CRITICAL")
    assert history == []                      # a fresh start is not a changed listing


def test_the_same_repository_keeps_its_rating(imp, tmp_path):
    reg = dict([stored(imp, "acme/ledger", 11)])
    cur, con, _ = run(imp, tmp_path, OLD, reg=reg)
    assert list(reg.values())[0]["risk_tier"] == "CRITICAL" and len(cur.scores) == 1 and con.done == 0


def test_no_stored_id_or_an_older_reading_changes_nothing(imp, tmp_path):
    for rid, at in ((None, "2026-10-01T00:00:00Z"), (99, "2026-12-15T00:00:00Z")):
        reg = dict([stored(imp, "acme/ledger", rid, at=at)])
        run(imp, tmp_path, NEW, reg=reg)
        assert list(reg.values())[0]["risk_tier"] == "CRITICAL"


def test_a_rating_that_rests_on_a_record_stays(imp, tmp_path, monkeypatch):
    import identity_switch
    monkeypatch.setattr(identity_switch, "protected", lambda r: ["public_report"])
    reg = dict([stored(imp, "acme/ledger", 11)])
    cur, con, said = run(imp, tmp_path, NEW, reg=reg)
    assert list(reg.values())[0]["risk_tier"] == "CRITICAL" and con.done == 0
    assert "kept_for_a_record=1" in said


def test_more_changes_than_expected_stop_the_step(imp, tmp_path, monkeypatch):
    monkeypatch.setattr(imp, "REPO_CHANGE_CAP", 0)
    reg = dict([stored(imp, "acme/ledger", 11)])
    cur, con, said = run(imp, tmp_path, NEW, reg=reg)
    assert list(reg.values())[0]["risk_tier"] == "CRITICAL" and "nothing reset" in said


def test_the_current_repository_is_the_one_imported(imp, tmp_path):
    first, _ = imp.rows_from_file(harvest(tmp_path, "a.jsonl", OLD, SAME))
    second, _ = imp.rows_from_file(harvest(tmp_path, "b.jsonl", NEW))
    newest = imp.newest_observations(first + second)
    got = imp.current_repositories(first, newest)
    assert [(r[4], r[7]) for r in got] == [("A second project", 22), ("Unchanged", 33)]
    # a harvest line from before ids were kept is told apart by the creation date, which never changes
    no_id, _ = imp.rows_from_file(harvest(tmp_path, "c.jsonl", (*OLD[:1], None, *OLD[2:]), (*SAME[:1], None, *SAME[2:])))
    got = imp.current_repositories(no_id, imp.newest_observations(first + second))
    assert [r[7] for r in got] == [22, None]
