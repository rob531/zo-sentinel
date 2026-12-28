"""Daily official MCP Registry intake (starts 2026-12-29).

Reads the full public list once, then adds servers we do not hold, newest first, in batches of up to
5,000 (at most 3 a day, so the backlog clears over several days and later days add only what is new).
Entries that name no repository are first checked by registry_repo_links.py; unchecked ones are not added.
Each batch waits until every earlier row has an identity AND the latest hourly ZoIdentitySync pass is clean
(ran, ok, under 2 h old). If that does not come within 4 h it logs PAUSED and stops for the day.
Stop it: create OFF in OFFICIAL_REGISTRY_HOME. Undo a batch: the run_id in status.jsonl is metadata harvest_run.
Exit 0 = ok, nothing to load (or only held-back entries left), off, before the start date, or paused for the first day. Exit 1 = the list could not be read,
a write failed, or this is the second paused run in a row (a stuck load must be noticed). --dry-run writes nothing."""
import json, os, subprocess, sys, time
from datetime import datetime, timezone
APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
H = os.environ.get("OFFICIAL_REGISTRY_HOME", r"D:\zo\runs\official_registry")
START = datetime(2026, 12, 29, 19, 0, tzinfo=timezone.utc)
SYNC_LOG = r"D:\zo\runs\identity\logs\hourly.log"
DSN = r"D:\zo\runs\rescore_20260703\_dsn.txt"
LIST, OFF = os.path.join(H, "list_latest.jsonl"), os.path.join(H, "OFF")
LINKS = os.path.join(H, "repo_links.jsonl")
BATCH, PER_DAY, WAIT_TRIES = 5000, 3, 16                         # 16 x 15 min = up to 4 h for the hourly job
DRY = "--dry-run" in sys.argv

def log(m):
    line = datetime.now(timezone.utc).isoformat(timespec="seconds") + " " + m
    print(line, flush=True)
    if "--self-test" in sys.argv: return
    with open(os.path.join(H, "daily.log"), "a", encoding="utf-8") as f: f.write(line + "\n")

def tool(*a):
    p = subprocess.run([sys.executable, os.path.join(APP, "harvest", "official_registry_import.py"), "--dsn-file", DSN,
                        "--status-out", os.path.join(H, "status.jsonl"), *a], capture_output=True, text=True, timeout=3600)
    j = json.loads([l for l in p.stdout.splitlines() if l.startswith("{")][-1])
    log(json.dumps(j)); return j

def link():
    """Look for the repositories of entries that name none. Never fails the run."""
    try:
        p = subprocess.run([sys.executable, os.path.join(APP, "harvest", "registry_repo_links.py"), "--from", LIST,
                            "--links", LINKS, "--dsn-file", DSN], capture_output=True, text=True, timeout=5400)
        log("links: " + ((p.stdout.strip().splitlines() or [""])[-1] if p.returncode == 0 else "FAILED " + p.stderr[-300:]))
    except Exception as e: log("links: FAILED %r" % e)

<<<<<<< HEAD
def sightings():
    """Record who is listed today before anything is added. The list file is replaced tomorrow."""
    p = subprocess.run([sys.executable, os.path.join(APP, "harvest", "registry_sightings.py"), "--from", LIST,
                        "--log", os.path.join(H, "sightings.jsonl")], capture_output=True, text=True, timeout=1800)
    log("sightings: " + (p.stdout.strip() or p.stderr[-300:])); return p.returncode == 0

=======
>>>>>>> origin/main
def waiting():
    sys.path[:0] = [os.path.join(APP, "harvest"), os.path.join(APP, "tools", "canonical")]
    from identity_sync import pg_conn; from official_registry_import import pending_identities
    con = pg_conn(DSN)
    try:
        con.set_session(readonly=True); con.cursor().execute("SET statement_timeout = '300s'"); return pending_identities(con)
    finally: con.close()

def pass_clean(lines, now):
    """Is the newest identity check ok, fresh, and from a pass that was not skipped?"""
    ran, good = False, False
    for l in lines:
        try: j = json.loads(l)
        except ValueError: continue
        if j.get("mode") == "incremental": ran = "changed" in j and "skipped" not in j
        elif "skipped" in j: ran = False
        elif "at" in j:
            good = ran and j.get("ok") is True and (now - datetime.fromisoformat(j["at"])).total_seconds() < 7200
            ran = False
    return good

def sync_ok():
    with open(SYNC_LOG, encoding="utf-8", errors="replace") as f: return pass_clean(f.readlines()[-60:], datetime.now(timezone.utc))

def clear(n=waiting, sleep=time.sleep, ok=sync_ok):
    for i in range(WAIT_TRIES):
        w, g = n(), ok(); log("waiting for an identity: %d; latest identity pass clean: %s" % (w, g))
        if w == 0 and g: return True
        if i < WAIT_TRIES - 1: sleep(900)
    return False

PAUSES = os.path.join(H, "paused_runs.txt")

def paused(path=PAUSES):
    """Count paused runs in a row. First = working as designed (0); from the second on = stuck (1)."""
    n = 1
    if os.path.exists(path):
        with open(path) as f: n += int(f.read().strip() or 0)
    with open(path, "w") as f: f.write(str(n))
    log("PAUSED (run %d in a row): identities not clean; nothing more loaded today" % n)
    return 0 if n < 2 else 1

def main():
    if os.path.exists(OFF): log("OFF file present; nothing done"); return 0
    if not DRY and datetime.now(timezone.utc) < START: log("before %s; nothing done" % START.isoformat()); return 0
    if not tool("--fetch", LIST + ".new")["ok"]: return 1
    os.replace(LIST + ".new", LIST)
<<<<<<< HEAD
    if not DRY and not sightings(): return 1
=======
>>>>>>> origin/main
    link()                                                       # a failure only means those entries stay held back
    load = ("--from", LIST, "--links", LINKS, "--backlog", "--max-new", str(BATCH))
    for _ in range(1 if DRY else PER_DAY):
        if os.path.exists(OFF): log("OFF file present; stopping"); return 0
        j = tool(*load)                                          # report only
        if not j["ok"]: return 1
        if not j["to_insert"]:                                   # nothing new, or only held-back entries: a good day
            log("nothing to load"); break
        if DRY: break
        if not clear(): return paused()
        if not tool(*load, "--apply")["ok"]: return 1
        if not j["left_for_later"]: break
    if not DRY and os.path.exists(PAUSES): os.remove(PAUSES)         # a full run without a pause resets the count
    return 0

def self_test():
    now = datetime(2026, 12, 29, 19, tzinfo=timezone.utc); ok = '{"mode":"incremental","considered":1,"changed":1}'
    sk = '{"mode":"incremental","skipped":"cap"}'; c = lambda t, o="true": '{"at":"2026-12-29T%s:00+00:00","ok":%s}' % (t, o)
    t = [pass_clean([ok, c("18:48")], now), not pass_clean([sk, c("18:48")], now), not pass_clean([ok, c("18:48", "false")], now),
         not pass_clean([ok, c("16:48")], now), not pass_clean([], now), not pass_clean([ok, c("17:48"), sk, c("18:48")], now)]
    z = lambda s: None
    t += [clear(lambda: 0, z, lambda: True), not clear(lambda: 5, z, lambda: True), not clear(lambda: 0, z, lambda: False)]
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "n"); t += [paused(p) == 0, paused(p) == 1, paused(p) == 1]
        os.remove(p); t += [paused(p) == 0]
    print("self-test", "PASS" if all(t) else "FAIL", t); return 0 if all(t) else 1

if __name__ == "__main__":
    if "--self-test" in sys.argv: sys.exit(self_test())
    try: rc = main()
    except Exception as e: log("ERROR %r" % e); rc = 1
    sys.exit(rc)
