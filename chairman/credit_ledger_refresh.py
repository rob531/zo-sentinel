#!/usr/bin/env python3
"""credit_ledger_refresh.py -- keep CREDIT_LEDGER.md's Balances table current with no
human reporting balances (GR-21 follow-up, 2026-12-01).

WHY: budget_guard_sentinel.py (via creds_runway.py) reads ONLY the ledger and calls any
balance older than 7 days STALE -> HALT(INDETERMINATE). Every row was hand-typed, so the
guard sat in HALT for weeks on data nobody refreshed. This lane rewrites the Balances
rows from what the tower can actually read, and says on each row how it knows.

Every row it writes starts its source cell with a basis tag:
  MEASURED   the provider's own balance, read by API today (vast).
  ESTIMATED  the newest anchor (a console read or top-up, chairman/credit_anchors.json)
             minus spend metered on the tower since then. Used where the provider has no
             balance endpoint (anthropic-api, glide). Fresh, but only as good as the
             metering: spend the tower cannot see is not netted, and the row says so.

Per provider:
  vast           MEASURED from D:\\zo\\runs\\ops_audit_state.json (vast-jobs-daily-audit reads
                 the live balance every morning); if that reading is >36h old, the
                 existing authenticated probe is run instead (creds_runway.live_vast_probe).
  anthropic-api  ESTIMATED. With an Admin key (AgentVault/keyring service
                 'anthropic-admin' or env ANTHROPIC_ADMIN_KEY) spend comes from the
                 Usage & Cost Analytics API (/v1/organizations/analytics/cost). Without one
                 it is metered locally at list price from the two known callers of the
                 vault key: autop_reflect (daily + weekly usage lines) and api_jobs
                 transcripts. Promo credit is consumed first; the promo row is dropped
                 30h before it expires so the guard never sees an EXPIRED wall.
  glide          ESTIMATED: anchor minus GLiDE decision receipts x a per-call ceiling.
  retired        rows named in credit_anchors.json "retired" are removed.

A provider that cannot be refreshed keeps its existing row untouched, so it goes STALE
and the guard halts, which is the correct, fail-closed outcome. Only the Balances table
is rewritten; Reserved and Sessions are left byte-for-byte alone. The new text is parsed
with creds_runway before it is written, and the write is atomic.

  python credit_ledger_refresh.py               # refresh the tower ledger in place
  python credit_ledger_refresh.py --dry-run     # print the new Balances table only
  python credit_ledger_refresh.py --json        # machine receipt on stdout
Exit: 0 written (or dry-run), 1 nothing could be refreshed, 2 bad input / refused write.
$0 by construction: no paid API call is ever made (the cost API is free to read).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS_DIR = Path(os.environ.get("ZO_TOOLS_DIR", r"D:\zo\Zocomputer Agents\_tools"))
TOWER_LEDGER = Path(r"D:\zo\zo-sentinel\zo-sentinel\chairman\CREDIT_LEDGER.md")
TOWER_REPO = Path(r"D:\zo\zo-sentinel\zo-sentinel")
VAULT = Path(r"D:\agentvault\fetch_secret.py")
OPS_AUDIT_STATE = Path(r"D:\zo\runs\ops_audit_state.json")
AUTOP_DIR = Path(r"D:\zo\Zocomputer Agents\_staging\autop_reflect")
API_JOBS_DIR = Path(r"D:\zo\api_jobs")
GLIDE_RECEIPTS = TOOLS_DIR / "glide_decisions.json"

VAST_MAX_AGE_H = 36.0
PROMO_DROP_BEFORE_H = 30.0   # refresh runs daily; drop the promo row before the guard can see it EXPIRED
COST_API = "https://api.anthropic.com/v1/organizations/analytics/cost"

# List prices, USD per 1M tokens (input, output). Cache write 1.25x input, cache read 0.1x input.
PRICES = {
    "claude-fable-5-2": (8.0, 40.0), "claude-mythos-5-2": (8.0, 40.0),
    "claude-fable-5-1": (10.0, 50.0), "claude-mythos-5-1": (10.0, 50.0), "claude-fable-5": (10.0, 50.0),
    "claude-opus-5-5": (4.0, 20.0), "claude-opus-5": (5.0, 25.0), "claude-opus-4-8": (5.0, 25.0),
    "claude-opus-4-7": (5.0, 25.0), "claude-opus-4-6": (5.0, 25.0),
    "claude-sonnet-5-5": (2.0, 10.0), "claude-sonnet-5": (2.0, 10.0), "claude-sonnet-4-6": (3.0, 15.0),
    "claude-haiku-5-5": (0.10, 0.50), "claude-haiku-4-5": (1.0, 5.0),
}
UNKNOWN_MODEL_PRICE = (10.0, 50.0)   # price an unrecognised model at the top tier (conservative)

BAL_HEADER = "| provider | balance_usd | measured_at (UTC) | expires (UTC) | source |"
BAL_SEP = "|---|---|---|---|---|"


# ---------------------------------------------------------------- small helpers
def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def stamp(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def parse_ts(s) -> datetime | None:
    if not s:
        return None
    s = str(s).strip().replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        s += "T00:00:00+00:00"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}\+00:00", s):
        s = s.replace("+00:00", ":00+00:00")
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def clean_cell(s: str) -> str:
    return re.sub(r"\s+", " ", str(s).replace("|", "/")).strip()


def money(x: float) -> str:
    return "%.2f" % round(max(0.0, x) + 1e-9, 2)


def price_usage(model: str, u: dict) -> float:
    pin, pout = PRICES.get((model or "").strip(), UNKNOWN_MODEL_PRICE)
    def n(k):
        v = u.get(k) or 0
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0
    usd = (n("input_tokens") * pin + n("output_tokens") * pout
           + n("cache_creation_input_tokens") * pin * 1.25
           + n("cache_read_input_tokens") * pin * 0.10) / 1e6
    return usd


def vault_secret(service: str) -> str | None:
    """AgentVault fetch; never printed. Returns None on any miss."""
    if not VAULT.exists():
        return None
    try:
        p = subprocess.run([sys.executable, str(VAULT), service], capture_output=True, timeout=60)
    except Exception:
        return None
    if p.returncode != 0:
        return None
    v = (p.stdout or b"").decode("utf-8", "replace").strip()
    return v or None


# ---------------------------------------------------------------- anchors
def load_anchors(path: Path | None, repo: Path | None) -> tuple[dict, str]:
    """Anchors from origin/main when the tower repo can fetch (a merged PR is how a
    top-up is recorded), else the file beside this script / given by --anchors."""
    if path is None and repo is not None and (repo / ".git").exists():
        try:
            subprocess.run(["git", "-C", str(repo), "fetch", "-q", "origin", "main"],
                           capture_output=True, timeout=120)
            p = subprocess.run(["git", "-C", str(repo), "show", "origin/main:chairman/credit_anchors.json"],
                               capture_output=True, timeout=60)
            if p.returncode == 0:
                return json.loads(p.stdout.decode("utf-8")), "origin/main:chairman/credit_anchors.json"
        except Exception:
            pass
    path = path or (HERE / "credit_anchors.json")
    return json.loads(path.read_text(encoding="utf-8")), str(path)


def newest_anchor(cfg: dict) -> dict | None:
    anchors = [a for a in (cfg.get("anchors") or []) if parse_ts(a.get("at"))]
    return max(anchors, key=lambda a: parse_ts(a["at"])) if anchors else None


# ---------------------------------------------------------------- vast
def refresh_vast(now: datetime, ops_state: Path, probe=None) -> dict:
    try:
        d = json.loads(ops_state.read_text(encoding="utf-8"))
        ent = [e for e in d.get("entries") or [] if isinstance(e, dict) and parse_ts(e.get("at"))]
        last = max(ent, key=lambda e: parse_ts(e["at"])) if ent else None
    except Exception as e:  # noqa: BLE001
        last, err = None, "%s: %s" % (type(e).__name__, e)
    else:
        err = "no dated entries"
    if last is not None and isinstance(last.get("balance"), (int, float)):
        at = parse_ts(last["at"])
        if (now - at) <= timedelta(hours=VAST_MAX_AGE_H) and at <= now + timedelta(minutes=10):
            return {"ok": True, "balance": float(last["balance"]), "measured_at": at, "basis": "MEASURED",
                    "note": "vast-jobs-daily-audit live read (ops_audit_state.json)"}
        err = "ops_audit_state reading is %.0fh old" % ((now - at).total_seconds() / 3600)
    if probe is not None:
        r = probe()
        if isinstance(r, dict) and r.get("ok"):
            return {"ok": True, "balance": float(r["balance_usd"]), "measured_at": now, "basis": "MEASURED",
                    "note": "authenticated vast probe (ops_audit_state stale: %s)" % err}
        err += "; probe: %s" % (r or {}).get("err", "failed")
    return {"ok": False, "err": err}


# ---------------------------------------------------------------- anthropic spend
def autop_spend(since: datetime, autop_dir: Path) -> tuple[float, int, list]:
    """autop_reflect writes 'model X | ... | usage {json}' as line 3 of each run file,
    right after the call returns: the file mtime is the spend time."""
    usd, n, bad = 0.0, 0, []
    files = sorted(glob.glob(str(autop_dir / "*.md"))) + sorted(glob.glob(str(autop_dir / "weekly" / "*.md")))
    for f in files:
        try:
            mt = datetime.fromtimestamp(os.path.getmtime(f), timezone.utc)
            if mt <= since:
                continue
            head = Path(f).read_text(encoding="utf-8", errors="replace").splitlines()[:6]
        except OSError as e:
            bad.append("%s: %s" % (f, e))
            continue
        for ln in head:
            m = re.match(r"^model (\S+) \|.*\| usage (\{.*\})\s*$", ln)
            if m:
                try:
                    usd += price_usage(m.group(1), json.loads(m.group(2)))
                    n += 1
                except ValueError:
                    bad.append(f)
                break
    return usd, n, bad


def api_jobs_spend(since: datetime, jobs_dir: Path) -> tuple[float, int]:
    """run_api_job.ps1 isolates every API-key job in config_<label>/<stamp>/, so every
    assistant message in those transcripts was billed to the vault key."""
    usd, seen = 0.0, set()
    for f in glob.glob(str(jobs_dir / "config_*" / "**" / "*.jsonl"), recursive=True):
        try:
            if datetime.fromtimestamp(os.path.getmtime(f), timezone.utc) <= since:
                continue
            fh = open(f, encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                if '"usage"' not in line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                msg = rec.get("message") if isinstance(rec, dict) else None
                ts = parse_ts(rec.get("timestamp")) if isinstance(rec, dict) else None
                if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict) or ts is None or ts <= since:
                    continue
                key = msg.get("id") or rec.get("uuid")
                if key in seen:
                    continue
                seen.add(key)
                usd += price_usage(msg.get("model"), msg["usage"])
    return usd, len(seen)


def admin_cost_spend(since: datetime, now: datetime, key: str) -> dict:
    """Usage & Cost Analytics API: USD after discounts, before credits. Free to read."""
    total_cents, refreshed, page, pages = 0.0, None, None, 0
    start = since.replace(minute=0, second=0, microsecond=0)
    while True:
        q = [("starting_at", start.strftime("%Y-%m-%dT%H:%M:%SZ")),
             ("ending_at", now.strftime("%Y-%m-%dT%H:%M:%SZ")), ("limit", "1000")]
        if page:
            q.append(("page", page))
        req = urllib.request.Request(COST_API + "?" + urllib.parse.urlencode(q), headers={
            "x-api-key": key, "anthropic-version": "2023-06-01",
            "anthropic-beta": "analytics-usage-cost-2026-08-24"})
        with urllib.request.urlopen(req, timeout=60) as r:
            d = json.loads(r.read().decode("utf-8"))
        for row in d.get("data") or []:
            try:
                total_cents += float(row.get("amount") or 0)
            except (TypeError, ValueError):
                pass
        refreshed = d.get("data_refreshed_at") or refreshed
        pages += 1
        if not d.get("has_more") or pages > 50:
            break
        page = d.get("next_page")
    return {"usd": total_cents / 100.0, "data_refreshed_at": refreshed}


def refresh_anthropic(now: datetime, cfg: dict, *, admin_key=None, autop_dir=AUTOP_DIR,
                      jobs_dir=API_JOBS_DIR, cost_fn=admin_cost_spend) -> dict:
    a = newest_anchor(cfg)
    if not a:
        return {"ok": False, "err": "no anchor"}
    at = parse_ts(a["at"])
    cash, promo = float(a.get("cash_usd") or 0), float(a.get("promo_usd") or 0)
    pexp = parse_ts(a.get("promo_expires"))
    how, spend_pre, spend_post = None, 0.0, 0.0
    if admin_key:
        try:
            if pexp and pexp < now:
                spend_pre = cost_fn(at, pexp, admin_key)["usd"] if pexp > at else 0.0
                spend_post = cost_fn(max(at, pexp), now, admin_key)["usd"]
            else:
                spend_pre = cost_fn(at, now, admin_key)["usd"]
            how = "Admin cost API (up to its data_refreshed_at; can lag 4-24h)"
        except Exception as e:  # noqa: BLE001
            how = None
            admin_err = "%s" % type(e).__name__
    if how is None:
        au, au_n, _ = autop_spend(at, autop_dir)
        aj, aj_n = api_jobs_spend(at, jobs_dir)
        spend_pre = au + aj   # day-level split around promo expiry is not worth the precision
        how = ("tower metering at list price: autop_reflect %d run(s) $%.2f, api_jobs %d msg(s) $%.2f; "
               "calls outside these two are not seen" % (au_n, au, aj_n, aj))
        if admin_key:
            how += " (Admin cost API failed: %s)" % admin_err
        else:
            how += " (no Anthropic Admin key on the tower)"
    spent = spend_pre + spend_post
    promo_left = max(0.0, promo - spend_pre) if (pexp is None or pexp > now) else 0.0
    cash_left = cash - max(0.0, spend_pre - promo) - spend_post
    promo_live = bool(promo and pexp and (pexp - now) > timedelta(hours=PROMO_DROP_BEFORE_H))
    return {"ok": True, "basis": "ESTIMATED", "measured_at": now, "cash": cash_left,
            "promo": promo_left if promo_live else None, "promo_expires": pexp, "spent": spent,
            "note": "anchor %s (%s): cash %s + promo %s, minus $%.2f spent since: %s" % (
                stamp(at), a.get("source", "?"), money(cash), money(promo), spent, how)}


# ---------------------------------------------------------------- glide
def refresh_glide(now: datetime, cfg: dict, receipts: Path = GLIDE_RECEIPTS) -> dict:
    a = newest_anchor(cfg)
    if not a:
        return {"ok": False, "err": "no anchor"}
    at, per = parse_ts(a["at"]), float(cfg.get("per_call_usd_ceiling") or 0.001)
    try:
        d = json.loads(receipts.read_text(encoding="utf-8"))
        dec = d.get("decisions", d) if isinstance(d, dict) else d
        items = list(dec.values()) if isinstance(dec, dict) else list(dec)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "err": "glide receipts unreadable: %s" % type(e).__name__}
    calls = sum(1 for x in items if isinstance(x, dict) and (parse_ts(x.get("decided_at")) or at) > at)
    spent = calls * per
    return {"ok": True, "basis": "ESTIMATED", "measured_at": now,
            "balance": float(a.get("balance_usd") or 0) - spent,
            "note": "anchor %s %s (%s) minus %d GLiDE call(s) x $%.4f ceiling since; Fastino has no balance API" % (
                money(float(a.get("balance_usd") or 0)), stamp(at), a.get("source", "?"), calls, per)}


# ---------------------------------------------------------------- ledger rewrite
def split_balances(text: str):
    """-> (before_lines, rows{name: line}, row_order, after_lines). Raises on no table."""
    lines = text.split("\n")
    start = next((i for i, l in enumerate(lines) if re.match(r"^##\s+Balances\b", l.strip())), None)
    if start is None:
        raise ValueError("no '## Balances' section")
    i = start + 1
    while i < len(lines) and not lines[i].strip().startswith("|"):
        i += 1
    if i + 1 >= len(lines):
        raise ValueError("Balances table missing")
    head_end = i + 2   # header + separator
    j = head_end
    rows, order = {}, []
    while j < len(lines) and lines[j].strip().startswith("|"):
        cells = [c.strip() for c in lines[j].strip().strip("|").split("|")]
        rows[cells[0]] = lines[j].rstrip("\r")
        order.append(cells[0])
        j += 1
    return lines[:head_end], rows, order, lines[j:]


def row(name, bal, measured, expires, source) -> str:
    return "| %s | %s | %s | %s | %s |" % (name, bal, measured, expires, clean_cell(source))


def build(text: str, now: datetime, anchors: dict, results: dict) -> tuple[str, list]:
    crlf = "\r\n" in text
    body = text.replace("\r\n", "\n")
    head, rows, order, tail = split_balances(body)
    changes = []
    for name in list(order):
        if name in (anchors.get("retired") or {}):
            rows.pop(name)
            order.remove(name)
            changes.append("%s: retired (%s)" % (name, anchors["retired"][name]))
    when = stamp(now)
    v = results.get("vast")
    if v and v.get("ok"):
        rows["vast"] = row("vast", money(v["balance"]), stamp(v["measured_at"]), "-",
                           "MEASURED %s: %s" % (when, v["note"]))
        changes.append("vast: MEASURED %s" % money(v["balance"]))
    elif v:
        changes.append("vast: NOT refreshed (%s); row left to go STALE" % v.get("err"))
    an = results.get("anthropic-api")
    promo_name = ((anchors.get("providers") or {}).get("anthropic-api") or {}).get("promo_row", "anthropic-api-promo")
    if an and an.get("ok"):
        rows["anthropic-api"] = row("anthropic-api", money(an["cash"]), when, "-",
                                    "ESTIMATED %s: purchased balance. %s. The console is the only true balance" % (when, an["note"]))
        changes.append("anthropic-api: ESTIMATED %s" % money(an["cash"]))
        if an.get("promo") is not None:
            rows[promo_name] = row(promo_name, money(an["promo"]), when, stamp(an["promo_expires"]),
                                   "ESTIMATED %s: promotional credit, consumed before the purchased balance (same anchor and metering as anthropic-api)" % when)
            changes.append("%s: ESTIMATED %s" % (promo_name, money(an["promo"])))
        elif promo_name in rows:
            rows.pop(promo_name)
            changes.append("%s: dropped (expires within %dh or already gone)" % (promo_name, PROMO_DROP_BEFORE_H))
        if promo_name in rows and promo_name not in order:
            order.insert(order.index("anthropic-api") + 1 if "anthropic-api" in order else len(order), promo_name)
    elif an:
        changes.append("anthropic-api: NOT refreshed (%s)" % an.get("err"))
    g = results.get("glide")
    if g and g.get("ok"):
        rows["glide"] = row("glide", money(g["balance"]), when, "-", "ESTIMATED %s: %s" % (when, g["note"]))
        changes.append("glide: ESTIMATED %s" % money(g["balance"]))
    elif g:
        changes.append("glide: NOT refreshed (%s)" % g.get("err"))
    for n in rows:
        if n not in order:
            order.append(n)
    out = "\n".join(head + [rows[n] for n in order if n in rows] + tail)
    return (out.replace("\n", "\r\n") if crlf else out), changes


def validate(text: str, now: datetime, touched=()) -> list:
    """Parse with creds_runway exactly as the guard will; block on a fatal parse or on a
    problem in a row this run wrote. Missing module -> header check only."""
    try:
        sys.path.insert(0, str(TOOLS_DIR))
        import creds_runway  # noqa: PLC0415
    except Exception:
        return [] if BAL_HEADER in text.replace("\r\n", "\n") else ["Balances header changed"]
    parsed = creds_runway.parse_ledger_text(text)
    res = creds_runway.evaluate(parsed, now)
    bad = list(parsed["fatal"])
    for p in res.get("providers") or []:
        if p.get("provider") in touched:
            bad += ["%s: %s" % (p["provider"], x) for x in p.get("problems") or []]
    return bad


def atomic_write(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".credit_ledger.", dir=str(path.parent))
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, path)


# ---------------------------------------------------------------- main
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--ledger", type=Path, default=Path(os.environ.get("CREDIT_LEDGER") or TOWER_LEDGER))
    ap.add_argument("--anchors", type=Path, default=None, help="default: origin/main of the tower repo, else beside this script")
    ap.add_argument("--repo", type=Path, default=TOWER_REPO)
    ap.add_argument("--receipt", type=Path, default=None, help="append a JSON line receipt here")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    now = utcnow()
    try:
        anchors, anchor_src = load_anchors(a.anchors, a.repo)
        text = a.ledger.read_text(encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        print("credit_ledger_refresh: REFUSED: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 2
    prov = anchors.get("providers") or {}
    probe = None
    try:
        sys.path.insert(0, str(TOOLS_DIR))
        import creds_runway  # noqa: PLC0415
        probe = creds_runway.live_vast_probe
    except Exception:
        pass
    results = {}
    if "vast" in prov:
        results["vast"] = refresh_vast(now, OPS_AUDIT_STATE, probe)
    if "anthropic-api" in prov:
        key = os.environ.get("ANTHROPIC_ADMIN_KEY") or vault_secret("anthropic-admin")
        if key and not key.startswith("sk-ant-admin"):
            key = None   # a standard key cannot read the cost API; never send it there
        results["anthropic-api"] = refresh_anthropic(now, prov["anthropic-api"], admin_key=key)
    if "glide" in prov:
        results["glide"] = refresh_glide(now, prov["glide"])
    try:
        new, changes = build(text, now, anchors, results)
    except ValueError as e:
        print("credit_ledger_refresh: REFUSED: %s" % e, file=sys.stderr)
        return 2
    touched = [n for n in ("vast", "anthropic-api", "anthropic-api-promo", "glide")
               if (results.get("anthropic-api" if n.startswith("anthropic") else n) or {}).get("ok")]
    problems = validate(new, now, touched)
    refreshed = sum(1 for r in results.values() if r.get("ok"))
    receipt = {"tool": "credit_ledger_refresh", "at": stamp(now), "ledger": str(a.ledger),
               "anchors": anchor_src, "changes": changes, "problems": problems,
               "written": False, "dry_run": a.dry_run}
    if problems:
        receipt["refused"] = "new ledger would not parse cleanly"
    elif not a.dry_run and new != text and refreshed:
        atomic_write(a.ledger, new)
        receipt["written"] = True
    if a.receipt:
        a.receipt.parent.mkdir(parents=True, exist_ok=True)
        with a.receipt.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(receipt) + "\n")
    if a.json:
        print(json.dumps(receipt, indent=1))
    else:
        print("CREDIT-LEDGER-REFRESH %s ledger=%s" % (receipt["at"], a.ledger))
        for c in changes:
            print("  " + c)
        for p in problems:
            print("  PROBLEM " + p)
        if a.dry_run:
            _, rows, order, _ = split_balances(new.replace("\r\n", "\n"))
            print("\n".join(rows[n] for n in order))
        print("  written=%s" % receipt["written"])
    if problems:
        return 2
    return 0 if refreshed else 1


if __name__ == "__main__":
    sys.exit(main())
