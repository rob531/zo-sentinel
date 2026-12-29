"""Containment tests for the py/path-injection alerts 103-108, 8174-8175, 14615-14617.

Each file: a hostile value must be refused (or kept inside the intended folder);
a valid value must keep working. Hermetic: only tmp_path is touched.
"""
from __future__ import annotations

import importlib
import io
import os
import sys
import types

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

HASH = "a" * 64


# ---------------------------------------------------------------- pi_flagged_review_api
@pytest.fixture
def pi(tmp_path, monkeypatch):
    mod = importlib.import_module("pi_flagged_review_api")
    dirs = {n: tmp_path / n for n in ("flagged", "approved", "rejected")}
    for d in dirs.values():
        d.mkdir()
    monkeypatch.setattr(mod, "FLAGGED_DIR", str(dirs["flagged"]))
    monkeypatch.setattr(mod, "APPROVED_DIR", str(dirs["approved"]))
    monkeypatch.setattr(mod, "REJECTED_DIR", str(dirs["rejected"]))
    monkeypatch.setattr(mod, "REVIEW_LOG", str(tmp_path / "log.jsonl"))
    (tmp_path / "secret.json").write_text('{"secret": true}')
    (dirs["flagged"] / f"{HASH}.json").write_text('{"review": {"x": 1}, "source": "s"}')
    return mod, tmp_path


def test_pi_valid_hash_still_works(pi):
    mod, _ = pi
    assert mod.get_full_flagged_payload(HASH)["source"] == "s"
    assert mod.get_reasoning(HASH) == {"x": 1}
    out = mod.perform_override(HASH, "APPROVE", "ok", "t")
    assert out["ok"] is True
    assert os.path.exists(os.path.join(mod.APPROVED_DIR, f"{HASH}.json"))
    assert not os.path.exists(os.path.join(mod.FLAGGED_DIR, f"{HASH}.json"))


def test_pi_load_json_file_refuses_outside_review_dirs(pi):
    mod, tmp = pi
    assert mod.load_json_file(str(tmp / "secret.json")) is None
    assert mod.load_json_file(os.path.join(mod.FLAGGED_DIR, "..", "secret.json")) is None


def test_pi_hash_with_trailing_newline_is_not_a_valid_hash(pi):
    mod, _ = pi
    assert mod.validate_hash(HASH) is True
    assert mod.validate_hash(HASH + "\n") is False
    assert mod.get_full_flagged_payload(HASH + "\n") is None
    with pytest.raises(Exception) as e:
        mod.perform_override(HASH + "\n", "APPROVE", "r", "t")
    assert getattr(e.value, "status_code", None) == 400


def test_pi_review_path_rejects_traversal(pi):
    mod, _ = pi
    with pytest.raises(ValueError):
        mod.review_path(mod.FLAGGED_DIR, "../secret.json")
    assert mod.review_path(mod.FLAGGED_DIR, f"{HASH}.json").startswith(
        os.path.realpath(mod.FLAGGED_DIR) + os.sep)


# ---------------------------------------------------------------- tlog_exporter
def _tlog_get(directory, path):
    mod = importlib.import_module("tools.tlog_exporter")
    mod.Handler.directory = str(directory)
    mod.Handler.token = None
    sent = {}

    class H(mod.Handler):
        def __init__(self, p):
            self.path = p
            self.headers = {}

        def _send(self, code, body, ctype="application/json"):
            sent["code"], sent["body"] = code, body

    H(path).do_GET()
    return sent


def test_tlog_valid_session_still_served(tmp_path):
    d = tmp_path / "tlog"
    d.mkdir()
    (d / "s1.typescript").write_bytes(b"hello")
    r = _tlog_get(d, "/raw/s1.typescript")
    assert r["code"] == 200 and r["body"] == b"hello"


def test_tlog_hostile_names_refused(tmp_path):
    d = tmp_path / "tlog"
    d.mkdir()
    (d / "ok.txt").write_bytes(b"x")
    (tmp_path / "secret.txt").write_bytes(b"secret")
    for bad in ("../secret.txt", "..%2Fsecret.txt", ".."):
        r = _tlog_get(d, "/raw/" + bad)
        assert r["code"] in (400, 404), bad
        assert r["body"] != b"secret"
    # a symlink inside the folder that points outside must not leak
    link = d / "link.txt"
    try:
        os.symlink(tmp_path / "secret.txt", link)
    except (OSError, NotImplementedError):
        return
    r = _tlog_get(d, "/raw/link.txt")
    assert r["code"] == 400 and r["body"] != b"secret"


# ---------------------------------------------------------------- gate_attribution_report_builder
@pytest.fixture
def gate(monkeypatch, tmp_path):
    # the module imports app.db / app.models names that do not exist and uses Response
    # without importing it, so it cannot be imported as-is; stub just enough to load it.
    import fastapi
    models = types.ModuleType("app.models")
    class _Col:
        def __eq__(self, o):
            return True

        def __ge__(self, o):
            return True

    for n in ("MCPServerRegistry", "MCPLLMAxisScores", "AuditLog"):
        setattr(models, n, type(n, (), {"server_id": _Col(), "axis_name": _Col(),
                                          "target_server_id": _Col(), "timestamp": _Col()}))
    db = types.ModuleType("app.db")
    db.get_session = lambda: None
    app_pkg = types.ModuleType("app")
    monkeypatch.setitem(sys.modules, "app", app_pkg)
    monkeypatch.setitem(sys.modules, "app.models", models)
    monkeypatch.setitem(sys.modules, "app.db", db)
    monkeypatch.setattr(fastapi, "Response", fastapi.responses.Response, raising=False)
    import builtins
    monkeypatch.setattr(builtins, "Response", fastapi.responses.Response, raising=False)
    # ... and its route decorator passes media_type= to APIRouter.get, which rejects it.
    orig_get = fastapi.APIRouter.get

    def lenient_get(self, path, **kw):
        kw.pop("media_type", None)
        return orig_get(self, path, **kw)

    monkeypatch.setattr(fastapi.APIRouter, "get", lenient_get)
    sys.modules.pop("gate_attribution_report_builder", None)
    mod = importlib.import_module("gate_attribution_report_builder")
    monkeypatch.setattr(mod, "GATE_CSV_DIR", str(tmp_path), raising=False)
    return mod


class _Q:
    def __init__(self, first):
        self._first = first

    def filter(self, *a, **k):
        return self

    def first(self):
        return self._first

    def all(self):
        return []


class _Session:
    def query(self, model):
        return _Q(object())


def _drive(mod, monkeypatch, tmp_path, server_id):
    """Run generate_gate_attribution_csv with a fake session; return the path it opened."""
    monkeypatch.setattr(mod, "Depends", lambda f: (lambda: _Session()), raising=False)
    import datetime as _dt
    monkeypatch.setattr(mod, "timedelta", _dt.timedelta, raising=False)
    opened = []

    def fake_open(path, mode="r", *a, **k):
        opened.append(path)
        return io.StringIO()

    monkeypatch.setattr(mod, "open", fake_open, raising=False)
    mod.generate_gate_attribution_csv(server_id)
    return opened[0]


def test_gate_valid_server_id_writes_inside_dir(gate, monkeypatch, tmp_path):
    p = _drive(gate, monkeypatch, tmp_path, "server_1")
    assert os.path.dirname(p) == os.path.realpath(str(tmp_path))
    assert os.path.basename(p).startswith("gate_attribution_server_1_")


def test_gate_hostile_server_id_stays_inside_dir(gate, monkeypatch, tmp_path):
    for bad in ("x/../../escape", "../../etc/passwd", "a\\..\\..\\b"):
        p = _drive(gate, monkeypatch, tmp_path, bad)
        assert os.path.dirname(os.path.realpath(p)) == os.path.realpath(str(tmp_path)), bad


# ---------------------------------------------------------------- directive queue starvation contract
@pytest.fixture
def starvation(tmp_path, monkeypatch):
    mod = importlib.import_module("services.staged.directive_queue_starvation_timeline.contract")
    root = tmp_path / "directives"
    (root / "pending").mkdir(parents=True)
    (root / "proposed").mkdir()
    (root / "pending" / "task1_a.json").write_text("{}")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "secret_name.json").write_text("{}")
    monkeypatch.setattr(mod, "DIRECTIVES_ROOT", str(root), raising=False)
    from app.db import get_session
    app = FastAPI()
    app.include_router(mod.app.router)
    app.dependency_overrides[get_session] = lambda: None
    return mod, TestClient(app), root, tmp_path


def test_starvation_valid_dirs_still_work(starvation):
    mod, client, root, _ = starvation
    r = client.get("/api/directives/starvation",
                   params={"pending_dir": str(root / "pending"), "proposed_dir": str(root / "proposed")})
    assert r.status_code == 200
    assert [d["file"] for d in r.json()["directives"]] == ["task1_a.json"]


def test_starvation_hostile_dirs_refused(starvation):
    mod, client, root, tmp = starvation
    for bad in (str(tmp / "outside"), str(root / ".." / "outside"), "../outside", os.path.abspath(os.sep)):
        r = client.get("/api/directives/starvation",
                       params={"pending_dir": bad, "proposed_dir": str(root / "proposed")})
        assert r.status_code == 400, bad
        assert "secret_name.json" not in r.text


def test_starvation_root_itself_is_still_a_valid_directory(starvation):
    mod, client, root, _ = starvation
    (root / "top_1.json").write_text("{}")
    r = client.get("/api/directives/starvation",
                   params={"pending_dir": str(root), "proposed_dir": str(root / "proposed")})
    assert r.status_code == 200
    assert "top_1.json" in [d["file"] for d in r.json()["directives"]]
