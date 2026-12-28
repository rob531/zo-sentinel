#!/usr/bin/env python3
"""Hand flyctl the credential this project already mandates -- from ONE place.

FU-151. On 2026-07-28 four independent lanes hit the same wall within six hours:
`moat-rescore-weekly` (06:13Z), `mcplookup-nightly-db-backup` (07:10Z),
`discovery-harvest-daily` (11:00Z) and `plan-200k-count-tracker` (12:12Z). Every
one of them shelled out to `flyctl`, and every one of them got

    Error: no access token available. Please login with 'flyctl auth login'

The token was never dead. flyctl enforces its OWN client-side 720h re-login
timer and it aged out at ~730h; the 665-char value in ~/.fly/config.yml still
authenticates against api.fly.io perfectly well, and exporting it as
FLY_API_TOKEN makes the SAME binary at the SAME moment answer
`flyctl auth whoami` immediately. plan-200k measured the whole delta and it is
one environment variable.

FU-137 already established the remedy and shipped it -- into exactly ONE caller
(`db_backups/backup_zo_sentinel.py::_hydrate_fly_token`). Every other flyctl
caller on the box kept reading the ambient credential, so the identical outage
recurred the next day in a different lane. That is the standing scar
[[fix_landed_in_the_watcher_not_the_actor]]: **a helper the caller was never
pointed at is an uncalled helper.** This module exists so there is exactly one
place to point them, and so the NEXT flyctl caller inherits the fix instead of
rediscovering the outage.

AUTHORITY NOTE, stated explicitly because this touches a credential path:
this grants NO new authority and creates NO new secret. The `fly` token already
exists in AgentVault, AgentVault is already this project's mandated key path,
and the callers below already hold the prod access they are using it for. What
changes is only WHICH already-granted credential path flyctl is handed. Whether
a *non-expiring org token* should replace the 30-day interactive re-login is a
separate, open chairman question (FU-134 (a) vs (b)) and is deliberately NOT
decided here.

Never raises. If the vault is unreachable we fall through to whatever ambient
credential exists and let the live proxy attempt be the judge -- a credential
helper that can itself take down the lane is a worse bargain than the bug.
"""
from __future__ import annotations

import os
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_FETCH = r"D:\agentvault\fetch_secret.py"
VAULT_SERVICE = "fly"


def hydrate_fly_token(env=None, fetch_path=None, runner=None):
    """Export FLY_API_TOKEN from AgentVault if it is not already set.

    Returns (hydrated: bool, note: str). Never raises.

    `env`, `fetch_path` and `runner` are injection points for tests only; the
    production call site passes nothing.
    """
    env = os.environ if env is None else env
    if env.get("FLY_API_TOKEN"):
        return False, "FLY_API_TOKEN already present in environment"

    fetch = Path(fetch_path or env.get("AGENTVAULT_FETCH") or DEFAULT_FETCH)
    if not fetch.exists():
        return False, f"agentvault fetch_secret.py not found at {fetch}"

    run = runner or (lambda cmd: subprocess.run(cmd, capture_output=True,
                                                text=True, timeout=60))
    try:
        p = run([sys.executable, str(fetch), VAULT_SERVICE])
        tok = (p.stdout or "").strip()
        if p.returncode == 0 and tok:
            env["FLY_API_TOKEN"] = tok
            return True, f"FLY_API_TOKEN hydrated from AgentVault (len={len(tok)})"
        return False, f"agentvault returned rc={p.returncode} with no token"
    except Exception as e:  # pragma: no cover - degraded but non-fatal by contract
        return False, f"agentvault fetch failed (non-fatal): {e}"



def probe(env=None, runner=None):
    """Decide Fly authentication from EVIDENCE, not from flyctl's 720h clock.

    `flyctl auth whoami` on a bare shell exits 1 with "no access token
    available. Please login with 'flyctl auth login'" whenever the CLIENT-SIDE
    re-login timer has rolled over -- a message that names the wrong thing
    (FU-134). The credential is fine; it simply is not in the environment yet.
    Hydrating FLY_API_TOKEN from AgentVault first and THEN probing is what the
    nightly moat backup has done successfully since 2026-07-29, including at
    hours_remaining = -37.5.

    Returns (ok: bool, detail: str). Never raises.

    `env` and `runner` are injection points for tests only; the production call
    site passes nothing.
    """
    env = os.environ if env is None else env
    _, note = hydrate_fly_token(env=env)
    run = runner or (lambda cmd: subprocess.run(
        cmd, capture_output=True, text=True, timeout=60, env=dict(env)))
    try:
        p = run(["flyctl", "auth", "whoami"])
    except Exception as e:  # pragma: no cover - exercised via injected runner
        return False, "probe raised: %s [%s]" % (e, note)
    out = ((getattr(p, "stdout", "") or "") + (getattr(p, "stderr", "") or "")).strip()
    first = out.splitlines()[0][:160] if out else "(no output)"
    if p.returncode == 0 and out:
        return True, "authenticated live as %s [%s]" % (first, note)
    return False, "flyctl rc=%s: %s [%s]" % (p.returncode, first, note)

# PostgreSQL SSLRequest: length 8, code 80877103. Any PostgreSQL server answers it with one byte, 'S' or
# 'N', before authentication -- so it proves the tunnel reaches PostgreSQL without needing credentials.
_PG_SSL_REQUEST = struct.pack("!ii", 8, 80877103)


def pg_alive(port, host="127.0.0.1", timeout=3):
    """True only if a PostgreSQL server answers THROUGH the port.

    port_open() is not enough: after the 2026-12-13 reboot the tower's proxy on 15432 kept listening
    while its tunnel was dead (flyctl's agent had not come back), so every connect was accepted and then
    dropped ("server closed the connection unexpectedly") and every caller reused it. Never raises."""
    try:
        s = socket.create_connection((host, port), timeout=timeout)
    except OSError:
        return False
    try:
        s.settimeout(timeout)
        s.sendall(_PG_SSL_REQUEST)
        return s.recv(1) in (b"S", b"N")
    except OSError:
        return False
    finally:
        try:
            s.close()
        except OSError:
            pass


def free_port(after, host="127.0.0.1", tries=20):
    """The first port above `after` with nothing listening."""
    for p in range(after + 1, after + 1 + tries):
        if not port_open(p, host=host, timeout=0.5):
            return p
    raise RuntimeError(f"no free port in {after + 1}..{after + tries}")


_RECHECK_TIMEOUT_S = 10


def _app_tag_path(port):
    return Path(os.environ.get("TEMP", "/tmp")) / f"_flyctl_proxy_{port}.app"


def _tag_follow_port(port, app):
    """Record which Fly app a follow proxy we spawned points at. Never raises."""
    try:
        _app_tag_path(port).write_text(app, encoding="utf-8")
    except OSError:
        pass


def live_follow_port(after, app, host="127.0.0.1", tries=20):
    """The first port above `after` where a follow proxy WE started for `app` (its tag says so) and
    PostgreSQL answers through it, else None. An untagged or other-app listener is never reused, so
    a proxy to another database on a nearby port cannot be picked up. Never raises."""
    for p in range(after + 1, after + 1 + tries):
        try:
            tagged = _app_tag_path(p).read_text(encoding="utf-8").strip() == app
        except OSError:
            tagged = False
        if tagged and port_open(p, host=host, timeout=0.2) and pg_alive(p, host=host):
            return p
    return None


def port_open(port, host="127.0.0.1", timeout=2):
    """True if something is already listening. A live proxy is reused, never duplicated."""
    try:
        s = socket.socket()
        s.settimeout(timeout)
        s.connect((host, port))
        s.close()
        return True
    except OSError:
        return False


def start_proxy(port, app, err_path, log=None):
    """Hydrate, then spawn `flyctl proxy <port>:5432 -a <app>` with stderr KEPT.

    stderr goes to a FILE, never a PIPE (FU-133): on the success path the proxy
    outlives the caller by hours and nobody drains it, so a pipe would fill its
    buffer and wedge flyctl itself -- trading a silent failure for a worse one.

    Returns the Popen. Does NOT wait for the port; use wait_for_proxy().
    """
    hydrated, note = hydrate_fly_token()
    if log:
        log("fly token: " + note)
    err_path = Path(err_path)
    err_path.parent.mkdir(parents=True, exist_ok=True)
    err_f = open(err_path, "w+", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(["flyctl", "proxy", f"{port}:5432", "-a", app],
                            stdout=subprocess.DEVNULL, stderr=err_f)
    proc._fly_err_file = err_f  # keep the handle alive for the process lifetime
    return proc


def proxy_error_detail(proc, err_path):
    """The last line flyctl actually said, plus its exit code. Never raises.

    The whole point of FU-133: the harness ran the command that explains the
    failure and pointed its output at DEVNULL, then raised a message naming only
    the symptom. A diagnostic that discards the only message naming the cause is
    why this class of outage cost two lanes a day each.
    """
    detail = ""
    try:
        f = getattr(proc, "_fly_err_file", None)
        if f is not None:
            f.flush()
        said = Path(err_path).read_text(encoding="utf-8", errors="replace").strip()
        if said:
            detail = " -- flyctl said: " + said.splitlines()[-1]
    except OSError:
        pass
    rc = proc.poll() if proc is not None else None
    if rc is not None:
        detail = f" (flyctl exited {rc}){detail}"
    return detail


def wait_for_proxy(proc, port, err_path, timeout_s=60, poll_s=2, host="127.0.0.1"):
    """Block until the port answers. Raise RuntimeError NAMING flyctl's own reason.

    A flyctl that has already exited is not waited out for the remaining clock --
    waiting out a corpse is theatre.
    """
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        time.sleep(poll_s)
        if pg_alive(port, host=host):
            return True
        if proc is not None and proc.poll() is not None:
            break
    raise RuntimeError(
        f"fly proxy did not come up in {timeout_s}s"
        + proxy_error_detail(proc, err_path))


def ensure_live_proxy(port, app, err_path, timeout_s=60, log=None, host="127.0.0.1"):
    """-> (port, proc). Reuse a proxy only if PostgreSQL answers through it.

    A port that listens but does not reach PostgreSQL (a half-dead tunnel) is left alone -- it may
    belong to another job or task -- and a fresh proxy is started on the next free port, whose
    number is returned. proc is None when an existing proxy was reused.

    r12-21 (2026-12-28): before declaring `port` half-dead, probe it once more with a longer timeout
    (a 3s miss right after a statement-timeout hour is usually a slow answer, not a dead tunnel), and
    before spawning, REUSE a proxy that already answers on a follow port. Without both, every hourly
    caller that saw one slow probe left one more `flyctl proxy` behind: ZoIdentitySync stacked 8 live
    orphans on 15433..15440 between 12-25 and 12-28, none ever reused or closed. Only a follow proxy
    this function started for the same `app` (tagged in TEMP) is reused."""
    requested = port
    if port_open(port, host=host):
        if pg_alive(port, host=host) or pg_alive(port, host=host, timeout=_RECHECK_TIMEOUT_S):
            return port, None
        follow = live_follow_port(port, app, host=host)
        if follow is not None:
            if log:
                log(f"proxy on {port} listens but PostgreSQL does not answer through it (half-dead "
                    f"tunnel); reusing the live proxy already on {follow}")
            return follow, None
        new = free_port(port, host=host)
        if log:
            log(f"proxy on {port} listens but PostgreSQL does not answer through it (half-dead "
                f"tunnel); leaving it alone, starting a fresh fly proxy on {new}")
        port = new
    elif log:
        log(f"starting fly proxy {port}:5432 -a {app}")
    proc = start_proxy(port, app, err_path, log=log)
    wait_for_proxy(proc, port, err_path, timeout_s=timeout_s, host=host)
    if port != requested:
        _tag_follow_port(port, app)
    return port, proc


def ensure_proxy(port, app, err_path, timeout_s=60, log=None, host="127.0.0.1"):
    """Fixed-port form: reuse a LIVE proxy, else hydrate + spawn + wait. Returns proc (None = reused).

    A half-dead proxy on `port` cannot be replaced in place without killing someone else's process,
    so this raises naming the problem; callers that can follow a port should use ensure_live_proxy."""
    got, proc = ensure_live_proxy(port, app, err_path, timeout_s=timeout_s, log=log, host=host)
    if got != port:
        raise RuntimeError(f"proxy on {port} is half-dead; a live one is now on {got} -- "
                           f"use ensure_live_proxy() to follow it")
    return proc


def _selftest():
    """ACCEPTANCE: run me directly. No network, no vault, no flyctl required."""
    fails = []

    def check(name, cond):
        print(("PASS " if cond else "FAIL ") + name)
        if not cond:
            fails.append(name)

    # 1. a token already in the environment is never overwritten
    env = {"FLY_API_TOKEN": "preset"}
    hy, note = hydrate_fly_token(env=env)
    check("preset token untouched", hy is False and env["FLY_API_TOKEN"] == "preset"
          and "already present" in note)

    # 2. a missing vault is non-fatal and says so
    env = {}
    hy, note = hydrate_fly_token(env=env, fetch_path=r"Z:\definitely\not\here.py")
    check("missing vault non-fatal", hy is False and "not found" in note
          and "FLY_API_TOKEN" not in env)

    # 3. a working vault hydrates
    here = Path(__file__)

    class R:
        returncode, stdout = 0, "  fm2_tok  \n"
    env = {}
    hy, note = hydrate_fly_token(env=env, fetch_path=str(here), runner=lambda c: R())
    check("vault hydrates", hy is True and env.get("FLY_API_TOKEN") == "fm2_tok")

    # 4. a vault that errors is non-fatal and leaves the env alone
    env = {}

    def boom(cmd):
        raise OSError("vault down")
    hy, note = hydrate_fly_token(env=env, fetch_path=str(here), runner=boom)
    check("vault failure non-fatal", hy is False and "non-fatal" in note
          and "FLY_API_TOKEN" not in env)

    # 5. the error detail carries flyctl's own last line, not just the symptom
    import tempfile

    class P:
        def poll(self):
            return 1
    with tempfile.TemporaryDirectory() as d:
        ep = Path(d) / "e.err"
        ep.write_text("some noise\nError: no access token available\n")
        detail = proxy_error_detail(P(), ep)
    check("error names the cause", "no access token available" in detail
          and "exited 1" in detail)

    # 6. a missing stderr file must not raise
    check("absent stderr file is survivable",
          isinstance(proxy_error_detail(P(), Path("Z:/nope/none.err")), str))


    # 7. the probe reports OK from a LIVE answer, not from the clock
    class Ok:
        returncode, stdout, stderr = 0, "someone@tokens.fly.io\n", ""
    ok, detail = probe(env={"FLY_API_TOKEN": "preset"}, runner=lambda c: Ok())
    check("probe trusts a live success", ok is True
          and "someone@tokens.fly.io" in detail)

    # 8. NEGATIVE CONTROL -- the misleading timer message must still read RED.
    #    Without this the probe could return True unconditionally and pass.
    class Bad:
        returncode, stdout, stderr = 1, "", (
            "Error: no access token available. Please login with "
            "'flyctl auth login'\n")
    ok, detail = probe(env={"FLY_API_TOKEN": "preset"}, runner=lambda c: Bad())
    check("probe reports a real failure", ok is False
          and "rc=1" in detail and "no access token" in detail)

    # 9. a runner that explodes is survivable, never an exception
    def boom_runner(cmd):
        raise OSError("flyctl not on PATH")
    ok, detail = probe(env={"FLY_API_TOKEN": "preset"}, runner=boom_runner)
    check("probe survives a missing flyctl", ok is False and "raised" in detail)
    total = 9
    print(("SELFTEST FAILED: " + ", ".join(fails)) if fails
          else "SELFTEST OK (%d/%d)" % (total, total))
    return 1 if fails else 0


def main(argv=None):
    """--probe = evidence-based auth check (rc 0/1). Default = self-test."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--probe" in argv:
        ok, detail = probe()
        print(("FLY AUTH OK: " if ok else "FLY AUTH FAILED: ") + detail)
        return 0 if ok else 1
    return _selftest()


if __name__ == "__main__":
    raise SystemExit(main())
