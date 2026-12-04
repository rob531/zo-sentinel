"""Hermetic tests for chairman/credit_ledger_refresh.py: no network, no vault, no tower paths."""
import importlib.util
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("clr", ROOT / "chairman" / "credit_ledger_refresh.py")
clr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(clr)

NOW = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
LEDGER = (
    "# Credit ledger\r\n\r\n"
    "## Balances (one row per provider)\r\n"
    "| provider | balance_usd | measured_at (UTC) | expires (UTC) | source |\r\n"
    "|---|---|---|---|---|\r\n"
    "| claude-cloud-credit | ? | 2026-11-27 | 2026-11-27T22:21Z | old |\r\n"
    "| anthropic-api | 19.95 | 2026-11-27T19:25Z | - | console |\r\n"
    "| anthropic-api-promo | 90.40 | 2026-11-27T19:25Z | 2026-12-15T00:00Z | console |\r\n"
    "| mistral | 0.00 | 2026-09-29 | - | out |\r\n"
    "| vast | 10.00 | 2026-10-06 | - | hand |\r\n"
    "| glide | 5.00 | 2026-10-06 | - | hand |\r\n"
    "| other | 1.00 | 2026-10-06 | - | untouched |\r\n"
    "\r\n## Reserved (work that must stay fundable)\r\n"
    "| chain | provider | ceiling_usd | note |\r\n|---|---|---|---|\r\n"
    "| E14b | anthropic-api | 6.00 | |\r\n"
    "\r\n## Sessions (append one row per cloud session)\r\n"
    "| date (UTC) | provider | spend_usd | session | what |\r\n|---|---|---|---|---|\r\n"
    "| 2026-10-09 | anthropic-api | 3.00 | api-job | x |\r\n"
)
ANCHORS = {
    "providers": {
        "anthropic-api": {"promo_row": "anthropic-api-promo", "anchors": [
            {"at": "2026-10-01T00:00Z", "cash_usd": 1.0, "promo_usd": 0},
            {"at": "2026-11-27T19:25Z", "cash_usd": 19.95, "promo_usd": 90.40, "promo_expires": "2026-12-15T00:00Z", "source": "console"}]},
        "glide": {"per_call_usd_ceiling": 0.001, "anchors": [{"at": "2026-10-06T00:00Z", "balance_usd": 5.0}]},
        "vast": {"method": "live"},
    },
    "retired": {"claude-cloud-credit": "expired", "mistral": "out"},
}


def _touch(p: Path, text: str, when: datetime):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    ts = when.timestamp()
    os.utime(p, (ts, ts))


def _autop(tmp: Path) -> Path:
    d = tmp / "autop"
    usage = {"input_tokens": 100_000, "output_tokens": 20_000}   # sonnet: 0.20 + 0.20 = 0.40
    _touch(d / "2026-11-26.md", "# r\n\nmodel claude-sonnet-5-5 | 1s | usage %s\n" % json.dumps(usage),
           datetime(2026, 11, 26, 9, tzinfo=timezone.utc))   # before the anchor: not counted
    _touch(d / "2026-11-30.md", "# r\n\nmodel claude-sonnet-5-5 | 1s | usage %s\n" % json.dumps(usage),
           datetime(2026, 11, 30, 9, tzinfo=timezone.utc))
    _touch(d / "weekly" / "2026-W48.md", "# w\n\nmodel claude-fable-5-1 | 1s | usage %s\n"
           % json.dumps({"input_tokens": 10_000, "output_tokens": 2_000}),   # 0.10 + 0.10 = 0.20
           datetime(2026, 11, 29, 9, tzinfo=timezone.utc))
    return d


def _jobs(tmp: Path) -> Path:
    d = tmp / "jobs"
    t = d / "config_x" / "20261130" / "projects" / "p" / "s.jsonl"
    msg = {"id": "m1", "model": "claude-opus-5-5", "usage": {"input_tokens": 1_000_000, "output_tokens": 0}}
    lines = [json.dumps({"timestamp": "2026-11-30T10:00:00Z", "message": msg}),
             json.dumps({"timestamp": "2026-11-30T10:00:01Z", "message": msg}),   # duplicate id: once
             json.dumps({"timestamp": "2026-11-20T10:00:00Z", "message": dict(msg, id="old")})]
    _touch(t, "\n".join(lines) + "\n", datetime(2026, 11, 30, 10, tzinfo=timezone.utc))
    return d


def test_price_usage_cache_and_unknown_model():
    assert abs(clr.price_usage("claude-sonnet-5-5", {"input_tokens": 1e6, "output_tokens": 1e6}) - 12.0) < 1e-9
    assert abs(clr.price_usage("claude-sonnet-5-5", {"cache_read_input_tokens": 1e6}) - 0.2) < 1e-9
    assert clr.price_usage("mystery-model", {"input_tokens": 1e6}) == 10.0   # top tier, conservative


def test_anthropic_local_metering_newest_anchor_promo_first(tmp_path):
    r = clr.refresh_anthropic(NOW, ANCHORS["providers"]["anthropic-api"],
                              autop_dir=_autop(tmp_path), jobs_dir=_jobs(tmp_path))
    assert r["ok"] and r["basis"] == "ESTIMATED"
    assert abs(r["spent"] - (0.40 + 0.20 + 4.00)) < 1e-6        # old autop + old job msg excluded, dup once
    assert abs(r["promo"] - (90.40 - 4.60)) < 1e-6 and r["cash"] == 19.95
    assert "no Anthropic Admin key" in r["note"]


def test_anthropic_admin_cost_api_path_and_promo_overflow(tmp_path):
    calls = []
    def fake_cost(since, until, key):
        calls.append((since, until, key))
        return {"usd": 100.0, "data_refreshed_at": None}
    r = clr.refresh_anthropic(NOW, ANCHORS["providers"]["anthropic-api"], admin_key="sk-ant-admin-x",
                              autop_dir=tmp_path, jobs_dir=tmp_path, cost_fn=fake_cost)
    assert calls and "Admin cost API" in r["note"]
    assert r["promo"] == 0.0 and abs(r["cash"] - (19.95 - 9.60)) < 1e-6


def test_promo_row_dropped_before_expiry(tmp_path):
    late = datetime(2026, 12, 14, 0, 0, tzinfo=timezone.utc)   # 24h before expiry < 30h margin
    r = clr.refresh_anthropic(late, ANCHORS["providers"]["anthropic-api"], autop_dir=tmp_path, jobs_dir=tmp_path)
    assert r["promo"] is None
    new, changes = clr.build(LEDGER, late, ANCHORS, {"anthropic-api": r})
    assert "| anthropic-api-promo |" not in new and any("dropped" in c for c in changes)


def test_vast_reads_ops_state_and_stale_falls_to_probe(tmp_path):
    st = tmp_path / "ops.json"
    st.write_text(json.dumps({"entries": [{"at": "2026-12-01T11:37:14+00:00", "balance": 24.48}]}))
    r = clr.refresh_vast(NOW, st)
    assert r["ok"] and r["balance"] == 24.48 and r["basis"] == "MEASURED"
    st.write_text(json.dumps({"entries": [{"at": "2026-11-28T11:37:14+00:00", "balance": 30.0}]}))
    assert not clr.refresh_vast(NOW, st)["ok"]
    r2 = clr.refresh_vast(NOW, st, probe=lambda: {"ok": True, "balance_usd": 22.0})
    assert r2["ok"] and r2["balance"] == 22.0


def test_glide_counts_receipts_after_anchor(tmp_path):
    rc = tmp_path / "g.json"
    rc.write_text(json.dumps({"decisions": {"a": {"decided_at": "2026-11-03T00:00:00Z"},
                                            "b": {"decided_at": "2026-10-01T00:00:00Z"}}}))
    r = clr.refresh_glide(NOW, ANCHORS["providers"]["glide"], rc)
    assert r["ok"] and abs(r["balance"] - 4.999) < 1e-9


def test_build_rewrites_only_balances_and_keeps_crlf(tmp_path):
    res = {"vast": {"ok": True, "balance": 24.48, "measured_at": NOW, "basis": "MEASURED", "note": "n|x"},
           "anthropic-api": clr.refresh_anthropic(NOW, ANCHORS["providers"]["anthropic-api"],
                                                  autop_dir=tmp_path, jobs_dir=tmp_path),
           "glide": {"ok": False, "err": "receipts missing"}}
    new, changes = clr.build(LEDGER, NOW, ANCHORS, res)
    assert "\r\n" in new and "\n" not in new.replace("\r\n", "")
    assert "claude-cloud-credit |" not in new.split("## Reserved")[0] and "| mistral |" not in new
    assert "| glide | 5.00 | 2026-10-06 | - | hand |" in new           # unrefreshable row untouched
    assert "| other | 1.00 | 2026-10-06 | - | untouched |" in new
    assert "| vast | 24.48 | 2026-12-01T15:00Z | - | MEASURED" in new and "n/x" in new   # pipe escaped
    assert new.split("## Reserved")[1] == LEDGER.split("## Reserved")[1]  # Reserved + Sessions byte-identical
    assert any("glide: NOT refreshed" in c for c in changes)


def test_main_writes_atomically_and_receipt(tmp_path, monkeypatch):
    led = tmp_path / "CREDIT_LEDGER.md"
    led.write_bytes(LEDGER.encode())
    an = tmp_path / "anchors.json"
    an.write_text(json.dumps(ANCHORS))
    st = tmp_path / "ops.json"
    st.write_text(json.dumps({"entries": [{"at": "2026-12-01T11:37:14+00:00", "balance": 24.48}]}))
    monkeypatch.setattr(clr, "OPS_AUDIT_STATE", st)
    monkeypatch.setattr(clr, "AUTOP_DIR", tmp_path / "none")
    monkeypatch.setattr(clr, "API_JOBS_DIR", tmp_path / "none")
    monkeypatch.setattr(clr, "GLIDE_RECEIPTS", tmp_path / "none.json")
    monkeypatch.setattr(clr, "VAULT", tmp_path / "no_vault.py")
    monkeypatch.setattr(clr, "TOOLS_DIR", tmp_path / "no_tools")
    monkeypatch.setattr(clr, "utcnow", lambda: NOW)
    monkeypatch.delenv("ANTHROPIC_ADMIN_KEY", raising=False)
    rc = clr.main(["--ledger", str(led), "--anchors", str(an), "--receipt", str(tmp_path / "r.jsonl")])
    assert rc == 0
    text = led.read_text(encoding="utf-8")
    assert "| vast | 24.48 |" in text and "ESTIMATED" in text
    rec = json.loads((tmp_path / "r.jsonl").read_text().splitlines()[-1])
    assert rec["written"] is True and not rec["problems"]
    assert not list(tmp_path.glob(".credit_ledger.*"))
