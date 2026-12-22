"""The GRAPH CONTEXT block must describe the target file, not its namesakes.

Every service bundle holds a router.py, logic.py and contract.py. Matching the
code graph on basename handed each service build 20 callers of other services'
files, labelled as contracts it must not break. These tests run the real SQL
against a small in-memory graph so a return to basename matching goes red.
"""
import importlib.util
import pathlib
import sqlite3

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _gr():
    spec = importlib.util.spec_from_file_location(
        "goose_runner_for_graph_context_test", ROOT / "goose_runner.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


GR = _gr()


@pytest.fixture
def graph(monkeypatch):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE code_nodes (id TEXT, label TEXT, source_file TEXT);
        CREATE TABLE code_edges (src TEXT, dst TEXT, relation TEXT);
        INSERT INTO code_nodes VALUES
          ('a_router', 'router', 'services/staged/alpha/router.py'),
          ('a_test',   'run()',  'services/staged/alpha/contract.py'),
          ('b_router', 'router', 'services/staged/beta/router.py'),
          ('b_user',   'other()', 'services/staged/beta/contract.py'),
          ('lookup',   'find()', 'lookup.py'),
          ('l_user',   'page()', 'app_shell.py'),
          ('xlookup',  'find()', 'services/staged/beta/lookup.py'),
          ('x_user',   'nope()', 'services/staged/beta/logic.py');
        INSERT INTO code_edges VALUES
          ('a_test', 'a_router', 'imports'),
          ('b_user', 'b_router', 'imports'),
          ('l_user', 'lookup', 'calls'),
          ('x_user', 'xlookup', 'calls');
    """)
    monkeypatch.setattr(
        GR, "ws_query",
        lambda sql: {"rows": [dict(r) for r in db.execute(sql).fetchall()]})


def _ctx(path):
    return GR._graph_context({"directive_id": "t", "output_file": path})


def test_service_file_gets_only_its_own_dependents(graph):
    ctx = _ctx("services/staged/alpha/router.py")
    assert "services/staged/alpha/contract.py" in ctx
    assert "beta" not in ctx


def test_new_service_file_gets_no_block(graph):
    assert _ctx("services/staged/gamma/router.py") == ""


def test_root_module_keeps_its_dependents(graph):
    ctx = _ctx("lookup.py")
    assert "app_shell.py" in ctx
    assert "beta" not in ctx


def test_absolute_path_inside_the_project_matches(graph):
    assert "alpha/contract.py" in _ctx(str(GR.PROJECT_DIR / "services/staged/alpha/router.py"))


def test_path_outside_the_project_is_silent(graph):
    assert _ctx("/somewhere/else/router.py") == ""
