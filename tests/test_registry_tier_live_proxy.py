"""The tier sync and the drift guard follow a LIVE proxy, not a listening one (2026-12-13).

After the reboot, and again when the flyctl agent it leaned on went away, the tower's proxy on 15432
kept listening with a dead tunnel: connects were accepted then dropped. Both scheduled tier tasks
connect through apply_risk_tier_backfill._connect, which now asks fly_token.ensure_live_proxy for a
port PostgreSQL answers on. No network, no flyctl, no database here."""
import argparse
import importlib.util
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "tools", "rescore"))
import apply_risk_tier_backfill as B  # noqa: E402

_p = os.path.join(_ROOT, "tools", "rescore", "registry_tier_drift_guard.py")
_spec = importlib.util.spec_from_file_location("registry_tier_drift_guard_lp", _p)
G = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(G)


def _args(**kw):
    a = argparse.Namespace(dsn_file="x", host="127.0.0.1", port=15432, apply=False,
                           fly_app="mcplookup-db", no_proxy_check=False)
    for k, v in kw.items():
        setattr(a, k, v)
    return a


class Ensure:
    def __init__(self, give):
        self.give, self.calls = give, []

    def __call__(self, port, app, err, log=None, host="127.0.0.1"):
        self.calls.append((port, app, host))
        return self.give, None


def test_live_proxy_on_the_asked_port_is_used_as_is():
    e = Ensure(15432)
    assert B._live_port(_args(), e) == 15432
    assert e.calls == [(15432, "mcplookup-db", "127.0.0.1")]


def test_half_dead_proxy_is_followed_to_the_fresh_port():
    assert B._live_port(_args(), Ensure(15433)) == 15433


def test_no_proxy_check_never_touches_a_proxy():
    e = Ensure(15999)
    assert B._live_port(_args(no_proxy_check=True), e) == 15432
    assert e.calls == []


def test_remote_host_is_not_proxied():
    e = Ensure(15999)
    assert B._live_port(_args(host="db.internal"), e) == 15432
    assert e.calls == []


def test_connect_dials_the_live_port(tmp_path, monkeypatch):
    dsn = tmp_path / "dsn.txt"
    dsn.write_text("postgres://u:p@somehost:5432/dbn")
    seen = {}

    class Conn:
        def set_session(self, readonly):
            seen["readonly"] = readonly

    fake = type(sys)("psycopg2")
    fake.connect = lambda **kw: seen.update(kw) or Conn()
    monkeypatch.setitem(sys.modules, "psycopg2", fake)
    a = _args(dsn_file=str(dsn))
    B._connect(a, Ensure(15434))
    assert seen["port"] == 15434 and seen["host"] == "127.0.0.1" and seen["readonly"] is True
    assert a.port == 15434


def test_flags_parse():
    a = B.parse_args(["--dsn-file", "x", "--no-proxy-check", "--fly-app", "other"])
    assert a.no_proxy_check and a.fly_app == "other"
    a = B.parse_args(["--dsn-file", "x"])
    assert not a.no_proxy_check and a.fly_app == "mcplookup-db"


def test_guard_passes_no_proxy_check_through(monkeypatch):
    got = {}

    def fake_connect(ba):
        got["no_proxy_check"] = ba.no_proxy_check
        raise RuntimeError("stop here")

    monkeypatch.setattr(G.B, "_connect", fake_connect)
    rc = G.main(["--dsn-file", "x", "--no-proxy-check", "--skip-full"])
    assert rc == 3 and got["no_proxy_check"] is True
    rc = G.main(["--dsn-file", "x", "--skip-full"])
    assert got["no_proxy_check"] is False
