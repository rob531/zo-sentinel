#!/usr/bin/env python3
"""Auto-invite real people from the Clerk waitlist.

When the production Clerk instance runs in ``sign_up_mode=waitlist``, a visitor who
wants an account joins a waitlist and waits until someone presses "Invite" in
the Clerk dashboard. Nobody was pressing it. This module does it on a timer,
using only the Backend API endpoints every Clerk plan has (no paid feature). In
``sign_up_mode=public`` Clerk accepts no new waitlist entries, so the loop finds
nothing and idles; it stays on so that going back to waitlist mode strands nobody:

    GET  /v1/waitlist_entries?status=pending
    POST /v1/waitlist_entries/{id}/invite      -> Clerk sends the invite email

It still filters, so the waitlist keeps one job: keeping junk out.
An entry is SKIPPED (left pending, never rejected, so a human can still invite
it from the dashboard) when the address is malformed, on a disposable or test
domain, on our own domains, or shaped like a scanner probe. A per-run cap stops
a bot flood from turning into a burst of outbound email: above the cap the run
invites nothing and reports ``held_over_cap``.

Runs two ways:

* in the app: ``start_background()`` is called from ``app.main`` lifespan and
  loops every ``WAITLIST_INVITE_INTERVAL_SECS`` (default 900). One worker per
  machine holds a file lock; a second machine racing for the same entry just
  gets a Clerk error for an already-invited entry, which is counted, not fatal.
  Disable with ``WAITLIST_AUTO_INVITE=0``.
* by hand, inside the Fly machine (where CLERK_SECRET_KEY lives)::

      python -m app.waitlist_invite --dry-run   # list + classify, invite nothing
      python -m app.waitlist_invite             # invite
      python -m app.waitlist_invite --self-test

  Stdlib only at import time, so the file can also be copied onto a machine
  and run as a plain script before a deploy carries it.

Output is one JSON line with counts; email addresses are masked in output.
Exit codes: 0 ran, 2 could not evaluate (no key / API error).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

log = logging.getLogger("waitlist_invite")

CLERK_API = "https://api.clerk.com/v1"
# api.clerk.com is behind Cloudflare, which 403s urllib's default UA with
# "error code: 1010" (see tools/clerk_reconcile.py). A named UA is required.
USER_AGENT = "assaymark-waitlist-invite/1.0 (+https://ai-assaymark.ai)"
MAX_INVITES_PER_RUN = int(os.environ.get("WAITLIST_MAX_INVITES_PER_RUN", "25"))

OWN_DOMAINS = {"mcprisky.io", "ai-assaymark.ai"}
TEST_DOMAINS = {
    "example.com", "example.org", "example.net", "test.com", "test.org",
    "localhost", "email.com", "domain.com", "mail.test",
}
TEST_TLDS = (".test", ".invalid", ".local", ".localhost", ".example")
DISPOSABLE_DOMAINS = {
    "mailinator.com", "guerrillamail.com", "guerrillamail.info", "sharklasers.com",
    "grr.la", "10minutemail.com", "10minutemail.net", "tempmail.com", "temp-mail.org",
    "tempmail.net", "yopmail.com", "yopmail.net", "trashmail.com", "getnada.com",
    "dispostable.com", "maildrop.cc", "mailnesia.com", "throwawaymail.com",
    "fakeinbox.com", "mintemail.com", "mohmal.com", "emailondeck.com",
    "tempr.email", "discard.email", "spamgourmet.com", "mailcatch.com",
    "burnermail.io", "moakt.com", "tmail.ws", "tmpmail.org", "tmpmail.net",
}
JUNK_LOCALPARTS = {
    "test", "testing", "tester", "asdf", "asdfasdf", "qwerty", "foo", "bar",
    "foobar", "admin", "root", "null", "none", "noreply", "no-reply", "abc",
    "aaa", "xxx", "user", "fake", "spam",
}
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)+$")
PROBE_RE = re.compile(r"[<>\"'`;(){}\[\]\\$|]|\.\./|%[0-9a-fA-F]{2}|script|select\s|union\s",
                      re.IGNORECASE)


def mask(email: str) -> str:
    """j***n@example.com -- enough to recognise, not enough to harvest."""
    try:
        local, domain = email.split("@", 1)
    except ValueError:
        return "<malformed>"
    if len(local) <= 2:
        return local[:1] + "***@" + domain
    return local[0] + "***" + local[-1] + "@" + domain


def classify(email: str | None) -> tuple[bool, str]:
    """(invite?, reason). Pure; the self-test pins it."""
    if not email:
        return False, "no_email"
    e = email.strip().lower()
    if PROBE_RE.search(e):
        return False, "probe_shape"
    if not EMAIL_RE.match(e):
        return False, "malformed"
    local, domain = e.rsplit("@", 1)
    if domain in OWN_DOMAINS or any(domain.endswith("." + d) for d in OWN_DOMAINS):
        return False, "own_domain"
    if domain in TEST_DOMAINS or domain.endswith(TEST_TLDS):
        return False, "test_domain"
    if domain in DISPOSABLE_DOMAINS:
        return False, "disposable"
    if local.split("+", 1)[0] in JUNK_LOCALPARTS:
        return False, "junk_localpart"
    return True, "ok"


class ClerkError(Exception):
    pass


def _call(secret: str, method: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(CLERK_API + path, data=data, method=method, headers={
        "Authorization": f"Bearer {secret}",
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode("utf-8", "replace")[:300]
        except Exception:  # noqa: BLE001
            detail = "<unreadable>"
        raise ClerkError(f"HTTP {e.code} on {method} {path.split('?')[0]}: {detail}")
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise ClerkError(f"unreachable: {e}")


def run_once(secret: str | None = None, dry_run: bool = False,
             max_invites: int = MAX_INVITES_PER_RUN, api=None) -> dict:
    """One pass. ``api`` is injectable for tests: (method, path, body) -> dict."""
    secret = secret if secret is not None else os.environ.get("CLERK_SECRET_KEY", "")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    report: dict = {"at": now, "dry_run": dry_run, "pending": 0, "eligible": 0,
                    "invited": 0, "skipped": {}, "errors": 0, "held_over_cap": False,
                    "invited_masked": [], "skipped_masked": []}
    if api is None:
        if not secret:
            report["status"] = "unknown"
            report["reason"] = "CLERK_SECRET_KEY not set"
            return report

        def api(method, path, body=None):
            return _call(secret, method, path, body)

    try:
        page = api("GET", "/waitlist_entries?status=pending&limit=500&offset=0"
                          "&order_by=%2Bcreated_at", None)
        pending = page.get("data", []) if isinstance(page, dict) else page
    except ClerkError as e:
        report["status"] = "unknown"
        report["reason"] = str(e)
        return report

    report["pending"] = len(pending)
    eligible = []
    for entry in pending:
        email = entry.get("email_address")
        ok, why = classify(email)
        if ok:
            eligible.append(entry)
        else:
            report["skipped"][why] = report["skipped"].get(why, 0) + 1
            report["skipped_masked"].append(f"{mask(email or '')} ({why})")
    report["eligible"] = len(eligible)

    if len(eligible) > max_invites:
        report["held_over_cap"] = True
        report["status"] = "held"
        report["reason"] = (f"{len(eligible)} eligible > cap {max_invites}; "
                            "looks like a flood, inviting nothing this run")
        return report

    for entry in eligible:
        if dry_run:
            report["invited_masked"].append(mask(entry["email_address"]) + " (would invite)")
            continue
        try:
            api("POST", f"/waitlist_entries/{entry['id']}/invite", {"ignore_existing": False})
            report["invited"] += 1
            report["invited_masked"].append(mask(entry["email_address"]))
        except ClerkError as e:
            report["errors"] += 1
            log.warning("waitlist invite failed for %s: %s", mask(entry["email_address"]), e)
    report["status"] = "ok"
    return report


def _record(report: dict) -> None:
    """Best-effort: fold the run into app_stats under waitlist:<day>. Never raises."""
    try:
        from sqlalchemy import text

        from app.db import SessionLocal
    except Exception:  # noqa: BLE001 -- standalone script mode has no app
        return
    day = report["at"][:10]
    key = f"waitlist:{day}"
    try:
        with SessionLocal() as db:
            row = db.execute(text("SELECT value FROM app_stats WHERE key = :k"),
                             {"k": key}).first()
            prev = row[0] if row else {}
            if isinstance(prev, str):
                prev = json.loads(prev or "{}")
            agg = {
                "day": day,
                "runs": int(prev.get("runs", 0)) + 1,
                "invited": int(prev.get("invited", 0)) + report.get("invited", 0),
                "errors": int(prev.get("errors", 0)) + report.get("errors", 0),
                "last_pending": report.get("pending", 0),
                "last_skipped": report.get("skipped", {}),
                "last_status": report.get("status"),
                "last_at": report["at"],
            }
            is_pg = db.bind is not None and db.bind.dialect.name == "postgresql"
            cast = "CAST(:v AS jsonb)" if is_pg else ":v"
            db.execute(text(f"INSERT INTO app_stats(key, value, updated_at) VALUES (:k, {cast}, "
                            "CURRENT_TIMESTAMP) ON CONFLICT (key) DO UPDATE SET "
                            "value = excluded.value, updated_at = CURRENT_TIMESTAMP"),
                       {"k": key, "v": json.dumps(agg)})
            db.commit()
    except Exception:  # noqa: BLE001
        log.debug("waitlist app_stats write failed", exc_info=True)


_started = False


def start_background(interval: float | None = None) -> bool:
    """Start the loop in this worker if enabled and this worker wins the lock."""
    global _started
    if _started or os.environ.get("WAITLIST_AUTO_INVITE", "1") == "0":
        return False
    if not os.environ.get("CLERK_SECRET_KEY"):
        return False
    interval = interval or float(os.environ.get("WAITLIST_INVITE_INTERVAL_SECS", "900"))
    try:
        import fcntl
        import tempfile

        fh = open(os.path.join(tempfile.gettempdir(), "waitlist_invite.lock"), "w")
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except Exception:  # noqa: BLE001 -- another worker on this machine owns it
        return False
    _started = True

    def loop():
        time.sleep(60)  # let boot settle; never compete with startup
        while True:
            try:
                rep = run_once()
                if rep.get("invited") or rep.get("errors") or rep.get("held_over_cap"):
                    log.warning("waitlist_invite %s", json.dumps(
                        {k: rep[k] for k in ("status", "pending", "eligible", "invited",
                                             "skipped", "errors", "held_over_cap")}))
                _record(rep)
            except Exception:  # noqa: BLE001 -- the loop must outlive any one failure
                log.warning("waitlist_invite run crashed", exc_info=True)
            time.sleep(interval)

    t = threading.Thread(target=loop, name="waitlist_invite", daemon=True)
    t._waitlist_lock = fh  # keep the lock fd alive for the thread's lifetime
    t.start()
    return True


def self_test() -> int:
    cases = {
        "jane.doe@gmail.com": True, "a.b+mcp@company.co.uk": True,
        "test@gmail.com": False, "x@example.com": False, "bob@mailinator.com": False,
        "robin@ai-assaymark.ai": False, "<script>@x.com": False, "a@b": False,
        "foo'or'1@x.com": False, "": False, "user@host.test": False,
    }
    bad = [e for e, want in cases.items() if classify(e)[0] is not want]
    calls: list = []
    entries = [{"id": "wle_1", "email_address": "jane@acme.io"},
               {"id": "wle_2", "email_address": "test@acme.io"}]

    def fake(method, path, body=None):
        calls.append((method, path))
        return {"data": entries, "total_count": 2} if method == "GET" else {}

    rep = run_once(api=fake)
    ok_flow = rep["invited"] == 1 and ("POST", "/waitlist_entries/wle_1/invite") in calls \
        and not any("wle_2" in p for _, p in calls)
    calls.clear()
    held = run_once(api=fake, max_invites=0)
    ok_cap = held["held_over_cap"] and not any(m == "POST" for m, _ in calls)
    calls.clear()
    dry = run_once(api=fake, dry_run=True)
    ok_dry = dry["invited"] == 0 and not any(m == "POST" for m, _ in calls)
    ok = not bad and ok_flow and ok_cap and ok_dry
    print(json.dumps({"self_test": "pass" if ok else "fail", "classify_failures": bad,
                      "flow": ok_flow, "cap": ok_cap, "dry_run": ok_dry}))
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--max", type=int, default=MAX_INVITES_PER_RUN)
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test()
    rep = run_once(dry_run=a.dry_run, max_invites=a.max)
    if not a.dry_run:
        _record(rep)
    print("WAITLIST_JSON=" + json.dumps(rep))
    return 2 if rep.get("status") == "unknown" else 0


if __name__ == "__main__":
    sys.exit(main())
