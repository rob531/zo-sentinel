"""tools/staging_drain/pg_probe.py: what it holds, and that it never touches a remote database."""
from tools.staging_drain import pg_probe


def _result(mb=5, **route):
    return {"mb": mb, "routes": [{"path": "/x", "status": 200, "seconds": 0.1, "detail": "", **route}]}


def test_a_fast_small_200_passes():
    assert pg_probe.judge(_result()) == []


def test_crash_slow_heavy_and_unexercised_routes_are_held():
    assert "500" in pg_probe.judge(_result(status=500))[0]
    assert "took" in pg_probe.judge(_result(seconds=9.0))[0]
    assert "MB" in pg_probe.judge(_result(mb=2384))[0]
    assert "not exercised" in pg_probe.judge(_result(status=422))[0]
    assert pg_probe.judge({"mb": 0, "routes": []}) == ["no GET route to probe"]


def test_only_a_local_postgres_is_accepted(monkeypatch, capsys):
    for url in ("", "sqlite://", "postgresql://u@db.example.com:5432/app"):
        monkeypatch.setenv("DATABASE_URL", url)
        assert pg_probe.main(["--seed"]) == 2
        assert "refusing" in capsys.readouterr().out
