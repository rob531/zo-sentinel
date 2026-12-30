"""MiniMax-key model switch: LADDER_MINIMAX_MODEL / LADDER_MINIMAX_TRIAL / config
file. Unset = prior behaviour; substituted model failing falls back to the rung's
own model; a trial arm is stable per directive id."""
import json

import escalation as E


def _clean(monkeypatch, tmp_path):
    monkeypatch.delenv("LADDER_MINIMAX_MODEL", raising=False)
    monkeypatch.delenv("LADDER_MINIMAX_TRIAL", raising=False)
    monkeypatch.setenv("LADDER_MINIMAX_CONFIG", str(tmp_path / "absent.json"))


def test_unset_is_baseline(monkeypatch, tmp_path):
    _clean(monkeypatch, tmp_path)
    assert E.minimax_model_for(E.LADDER[0], "d1") is None
    assert E.minimax_model_for(E.LADDER[1], None) is None


def test_default_override_only_touches_minimax_rungs(monkeypatch, tmp_path):
    _clean(monkeypatch, tmp_path)
    monkeypatch.setenv("LADDER_MINIMAX_MODEL", "MiniMax-M4")
    assert E.minimax_model_for(E.LADDER[0]) == "MiniMax-M4"
    assert E.minimax_model_for(E.LADDER[1], "d") == "MiniMax-M4"
    other = next(s for s in E.LADDER if s.backend != "minimax_direct")
    assert E.minimax_model_for(other, "d") is None


def test_trial_is_stable_per_directive_and_roughly_sized(monkeypatch, tmp_path):
    _clean(monkeypatch, tmp_path)
    monkeypatch.setenv("LADDER_MINIMAX_TRIAL", "MiniMax-M4:20,DeepSeek-Flash:20")
    spec = E.LADDER[1]
    picks = [E.minimax_model_for(spec, f"gen_{i}") for i in range(2000)]
    assert picks == [E.minimax_model_for(spec, f"gen_{i}") for i in range(2000)]
    m4 = picks.count("MiniMax-M4") / 2000
    ds = picks.count("DeepSeek-Flash") / 2000
    assert 0.15 < m4 < 0.25 and 0.15 < ds < 0.25
    assert E.minimax_model_for(spec, None) is None   # no directive id -> baseline


def test_config_file_wins_and_delete_restores(monkeypatch, tmp_path):
    _clean(monkeypatch, tmp_path)
    cfg = tmp_path / "ladder_minimax.json"
    monkeypatch.setenv("LADDER_MINIMAX_CONFIG", str(cfg))
    monkeypatch.setenv("LADDER_MINIMAX_MODEL", "MiniMax-M4")
    cfg.write_text(json.dumps({"model": "", "trial": ""}))
    assert E.minimax_model_for(E.LADDER[0]) is None          # file turns env off
    cfg.write_text(json.dumps({"model": "DeepSeek-Flash"}))
    import os
    os.utime(cfg, (1, 1))                                    # force a new mtime
    assert E.minimax_model_for(E.LADDER[0]) == "DeepSeek-Flash"
    cfg.unlink()
    assert E.minimax_model_for(E.LADDER[0]) == "MiniMax-M4"  # back to env


def _ask_with(monkeypatch, fake):
    monkeypatch.setitem(E.BACKEND_ADAPTERS, "minimax_direct", fake)
    monkeypatch.setattr(E, "_log_call", lambda *a, **k: None)
    monkeypatch.setattr(E.rung_quota, "available", lambda m: (True, ""))
    monkeypatch.setattr(E._limiter, "available", lambda m, r: True)
    monkeypatch.setattr(E._limiter, "record", lambda m: None)
    return E.ask("builder_medium", "p", max_attempts=1, route_key="d1")


def test_ask_serves_substituted_model(monkeypatch, tmp_path):
    _clean(monkeypatch, tmp_path)
    monkeypatch.setenv("LADDER_MINIMAX_MODEL", "MiniMax-M4")
    seen = []

    def fake(spec, *a):
        seen.append(spec.model_id)
        return "ok", None, None
    r = _ask_with(monkeypatch, fake)
    assert r.success and r.model == "MiniMax-M4" and seen == ["MiniMax-M4"]
    assert E.LADDER[1].model_id == "MiniMax-M3"   # the ladder row itself is untouched


def test_ask_falls_back_to_rung_model(monkeypatch, tmp_path):
    _clean(monkeypatch, tmp_path)
    monkeypatch.setenv("LADDER_MINIMAX_MODEL", "MiniMax-M4")
    seen = []

    def fake(spec, *a):
        seen.append(spec.model_id)
        if spec.model_id == "MiniMax-M4":
            return None, "HTTPError: 400 unknown model", None
        return "ok", None, None
    r = _ask_with(monkeypatch, fake)
    assert r.success and r.model == "MiniMax-M3"
    assert seen == ["MiniMax-M4", "MiniMax-M3"]
    assert ("MiniMax-M4", "call_failed", "HTTPError: 400 unknown model") in r.attempts
