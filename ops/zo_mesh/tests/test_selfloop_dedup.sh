#!/usr/bin/env bash
# Negative control for the self-looping-supervisor dedup ratchet (2026-12-23).
#
# Defect: _daemon's non-wrapper dedup pkill'd only the `^python... <script>`
# children, never the `bash -c 'while true; do python3 <script>; sleep N; done'`
# supervisors, then launched ANOTHER supervisor. Each dedup tick therefore ADDED
# one (measured live: GraphRefresh 2 -> 3 -> 4 supervisors over three ticks).
#
# Loads _daemon from the SHIPPED watchdog.sh, never a copy. Run it against the
# pre-fix file to see the poles go RED:
#
#   bash test_selfloop_dedup.sh [/path/to/watchdog.sh]
#   zsh  test_selfloop_dedup.sh [/path/to/watchdog.sh]   # watchdog_daemon runs zsh
#
# rc 0 = all poles green; 1 = a pole failed; 2 = setup failure.
set -u
WD=${1:-/home/workspace/zo_mesh/watchdog.sh}
TMP=$(mktemp -d)
TAG="wdsl$$"
LOGS=$TMP
HEALTHY=true; ACTIONS=(); RESTART_VERIFY=()
log() { echo "    [watchdog-log] $*"; }

eval "$(sed -n '/^_daemon()/,/^}/p' "$WD")"
if ! type _daemon >/dev/null 2>&1; then
    echo "SETUP FAIL: _daemon not found in $WD"; exit 2
fi
echo "shell under test: $(ps -o comm= -p $$ 2>/dev/null || echo unknown); file: $WD"

cat > "$TMP/${TAG}_long.py" <<'PY'
import time; time.sleep(600)
PY
cat > "$TMP/${TAG}_gap.py" <<'PY'
pass
PY

sup()  { pgrep -c -f "^bash -c while true; do python3 $TMP/$1" 2>/dev/null || true; }
kids() { pgrep -c -f "^python3 $TMP/$1" 2>/dev/null || true; }
cmd_for() { echo "bash -c 'while true; do python3 $TMP/$1; sleep $2; done'"; }
launch() { eval "setsid nohup $(cmd_for "$1" "$2") >/dev/null 2>&1 &"; }
cleanup() {
    pkill -f "^bash -c while true; do python3 $TMP/" 2>/dev/null
    pkill -f "^python3 $TMP/" 2>/dev/null
    sleep 1
}
trap 'cleanup; rm -rf "$TMP"' EXIT
fail=0

# ---- POLE 1 (the defect): 2 supervisors -> one dedup tick -> exactly 1 ----
S=${TAG}_long.py
launch "$S" 3; launch "$S" 3; sleep 2
echo "pole1 setup: sup=$(sup $S) kids=$(kids $S)"
_daemon "$S" x.log P1 "$(cmd_for "$S" 3)"
sleep 6
s=$(sup $S); k=$(kids $S)
if [[ "$s" -eq 1 && "$k" -eq 1 ]]; then echo "ok   pole1 dedup converges: sup=$s kids=$k"
else echo "FAIL pole1 dedup ratchets: sup=$s kids=$k (want 1/1)"; fail=1; fi
cleanup

# ---- POLE 2: supervisor alive in its sleep gap (child absent) is NOT down ----
S=${TAG}_gap.py
launch "$S" 20; sleep 2
echo "pole2 setup: sup=$(sup $S) kids=$(kids $S)"
_daemon "$S" x.log P2 "$(cmd_for "$S" 20)"
sleep 2
s=$(sup $S)
if [[ "$s" -eq 1 ]]; then echo "ok   pole2 sleep-gap not relaunched: sup=$s"
else echo "FAIL pole2 sleep-gap relaunched a duplicate: sup=$s (want 1)"; fail=1; fi
cleanup

# ---- POLE 3 (no regression): nothing running -> restart -> exactly 1 ----
S=${TAG}_long.py
_daemon "$S" x.log P3 "$(cmd_for "$S" 3)"
sleep 3
s=$(sup $S); k=$(kids $S)
if [[ "$s" -eq 1 && "$k" -eq 1 ]]; then echo "ok   pole3 down -> restarted once: sup=$s kids=$k"
else echo "FAIL pole3 restart: sup=$s kids=$k (want 1/1)"; fail=1; fi

# ---- POLE 4 (no regression): one healthy supervisor+child -> untouched ----
p_before=$(pgrep -f "^python3 $TMP/$S")
_daemon "$S" x.log P4 "$(cmd_for "$S" 3)"
sleep 1
p_after=$(pgrep -f "^python3 $TMP/$S")
if [[ "$p_before" == "$p_after" && "$(sup $S)" -eq 1 ]]; then echo "ok   pole4 healthy left alone (pid $p_after)"
else echo "FAIL pole4 healthy disturbed: before=$p_before after=$p_after sup=$(sup $S)"; fail=1; fi

[[ $fail -eq 0 ]] && echo "ALL POLES GREEN" || echo "RED"
exit $fail
