#!/bin/zsh
# watchdog.v3.12 - autonomous self-healer for ZOMesh
#
# CHANGELOG vs v3.10 (this change, 2026-08-25, MERGE_AUDIT_2026-08-23 B2):
#   - ADD: _workspace_hygiene, invoked each tick. Asserts the build workspace
#     at $SENTINEL is (a) exactly origin/main and (b) free of untracked files
#     under app/. The 2026-08-14..16 stall was an untracked app/routers/__init__.py
#     shadowing the committed PEP-420 namespace package -- it broke the
#     media_assets spine mount and every local `import app.*` for three days
#     while the checkout also sat 26 commits behind. No gate caught it because
#     no gate looked: CI tests origin/main, the builder runs here. The audit's
#     point is that the tree DRIFTS UNOBSERVED -- a diverged workspace makes
#     every local gate result describe a tree that exists nowhere else. Logic in
#     tools/workspace_hygiene_check.py per the v3.8 janitor precedent.
#
# CHANGELOG vs v3.9 (2026-08-22, GH #3415 prevention 1 / FU-349):
#   - FIX: a restart was recorded as a repair the moment the relaunch command
#     was issued. During the 2026-08-13..16 outage every restarted promoter
#     died at package init in <3s and the watchdog faithfully 'repaired' it
#     for three days -- from outside, a process that never starts looks
#     identical to one that is running. Every restart this tick is now
#     RE-OBSERVED ~10s later (_verify_restarts, one sleep for the whole
#     batch): a daemon with no surviving process, or a service whose /health
#     is still non-200, is logged as <name>_restart_FAILED and flips
#     HEALTHY=false. A restart that yields no surviving process is a
#     FAILURE, not a recovery. Census of same-shape sites in this commit:
#     _svc, _daemon, _daemon_tp, WorldAgent, IntentEngine here, plus
#     ops/host/restart_promoter.sh (which also gains --restart + outcome
#     verification).
#
# CHANGELOG vs v3.8 (this change) -- FORWARD-PORTED into the committed copy
# 2026-07-30; this fix has been LIVE on /home/workspace/zo_mesh/watchdog.sh
# since 2026-06-14 but was never in git: PR #147 (0c05bf30, 2026-07-02) added
# the janitor from a pre-v3.9 base and silently REGRESSED the committed copy
# back past it. The committed artifact was therefore a REGRESSION of the
# running artifact, and the only thing preventing the 2026-06-13/14 tick-freeze
# outage from returning was that this path has no deploy step. Restored so
# `diff ops/zo_mesh/watchdog.sh /home/workspace/zo_mesh/watchdog.sh` is empty.
#   - FIX: the two service health-check curls (_svc, _bw_check) had NO timeout,
#     so when WriteService :8772 /health wedged (its /query kept serving) the
#     un-timed curl blocked FOREVER and froze the ENTIRE tick -> the whole
#     watchdog hung, the promoter cohort it supervises died unrestarted, and the
#     build pipeline went idle (2026-06-13 18:41 and 2026-06-14 07:20). Added
#     `-m 5` (and `--connect-timeout 3`) so a wedged endpoint can never hang the
#     tick again; a non-200/timeout just trips the existing restart branch.
#
# CHANGELOG vs v3.7:
#   - ADD: build->publish pipeline janitor, invoked each tick (see the
#     `sentinel_janitor` hook near the end + tools/sentinel_janitor.sh). It (a)
#     sweeps the GHOST .done graveyard that makes goose_runner skip every
#     directive as "non-eligible" (build side goes idle after ~2-3 days), and (b)
#     heals the publisher/ingestor/governor `python3 -m zo_sentinel.<mod>` loops
#     when they crash-loop on `No module named zo_sentinel.<mod>` (the cwd/
#     module-shadow bug a sourced `zm go` reintroduces on every boot). Both used
#     to require a manual host relaunch each time; now they self-heal here.
#     DELIBERATELY placed here, NOT in go.sh: go.sh's bootstrap is overloaded and
#     hangs the container when extended (harden_go_sh.py / patch_go_sh*.py
#     graveyard). The watchdog tick is the container's standing "scheduled task".
#
# CHANGELOG vs v3.6 (shipped 2026-06-09 via tower MCP bridge):
#   - ADD: proposed_to_pending_promoter to _daemon coverage. It promotes
#     generated directives proposed/ -> pending/; goose_runner builds only what
#     lands in pending/. It is NOT watchdog-covered historically, so when it died
#     (~2026-06-09 02:59, silent, no traceback) it stayed dead, 20h of generated
#     directives piled up unpromoted, and the build pipeline went idle (0 builds).
#     Runs as a module (`python3 -m zo_sentinel.promoters.proposed_to_pending_promoter`)
#     so it needs cwd=$SENTINEL -> launched via `bash -c 'cd .. && exec python3 -m ..'`
#     (exec => the running cmdline is plain python3 -m ..., which the
#     'python.*<script>' pgrep guard matches; no lingering wrapper).
#
# CHANGELOG vs v3.5 (shipped 2026-06-09 via tower MCP bridge):
#   - CHANGE: GooseRunner now relaunches with `env ZO_ESCALATE=1` so the Phase-5
#     escalation edge SURVIVES a watchdog respawn. The watchdog does NOT source
#     $MESH/.zo_env (where go.sh keeps the flag on every `zm go`), so without
#     this a goose_runner crash would bring it back with escalation OFF until the
#     next full boot. The `env VAR=v` prefix is required because
#     `nohup ZO_ESCALATE=1 python3 ...` would try to exec the assignment itself;
#     `nohup env ZO_ESCALATE=1 python3 ...` is the correct form (env then execs
#     python3, so the running cmdline is still `python3 ...goose_runner.py` and
#     the pgrep guard still matches). To DISABLE escalation: revert this one line
#     to plain `python3 $SENTINEL/goose_runner.py` AND drop ZO_ESCALATE from
#     .zo_env.
#
# CHANGELOG vs v3.4 (shipped 2026-06-08 via tower MCP bridge):
#   - ADD: GooseRunner (zo_sentinel/goose_runner.py) to _daemon coverage.
#     It runs directly as `python3 goose_runner.py` (no args, while-True
#     loop, self-manages its OWN PID file; it is NOT wrapped by
#     daemon_wrapper and has no wrapper_goose_runner.log, so it is NOT a
#     TRUST_PIPELINE member). It was entirely unsupervised: after SIGTERM
#     on 2026-06-08 ~11:36Z it removed its PID file and never came back
#     (supervisord under /etc/zo does NOT manage mesh daemons -- this
#     watchdog does). pgrep guard "python.*goose_runner.py" now restarts
#     it each tick when absent. Uses _daemon (no uptime gate); a stale-PID
#     crash-loop would self-limit to at most one relaunch per 15min tick.
#
# CHANGELOG vs v3.3 (shipped 2026-04-29 ~09:30 UTC):
#   - FIX: pgrep -f patterns now anchored to "python.*<script>" so the
#     daemon_wrapper.sh process (which carries the script path as an arg)
#     no longer counts as a duplicate. v3.3 was mass-deduping all 10
#     trust pipeline daemons + WorldAgent every 15min for ~7+ hours.
#   - FIX: every "|| echo 0" replaced with "${var:-0}" pattern so a count
#     variable can never become a multi-line string. Was causing
#     "bad math expression: operator expected at `0'" rc=1 every tick,
#     which prevented _self_heartbeat and the "all healthy" log line
#     from ever firing.
#   - pkill scopes also anchored to "python.*<script>" so we don't kill
#     the daemon_wrapper supervisor when scrubbing duplicates.
#
# CHANGELOG vs v3.2:
#   - Added 10 trust pipeline daemons to coverage via _daemon_tp
#   - Added uptime gate (>5s) in _daemon_tp to catch crash loops
#   - Added log compaction
#   - Added self-heartbeat to mesh_memory each tick
#   - REMOVED defunct cron self-repair block.
#
# RUNS UNDER:
#   /home/workspace/zo_mesh/watchdog_daemon.py supervised by daemon_wrapper.sh.
#   Verify with:
#       pgrep -af watchdog_daemon
#       tail /home/workspace/logs/watchdog.log
#       zo_db_query "SELECT created_at FROM mesh_memory \
#                    WHERE agent_id='watchdog' AND memory_type='watchdog_tick' \
#                    ORDER BY created_at DESC LIMIT 5"
#
# v3.3: trust pipeline coverage + uptime gate + compaction + heartbeat
# v3.2: BuildWatcher health-check only (no restart)
# v3.1: WriteService DEAD sentinel
# v3.0: Original cron self-healer

LOGS=/home/workspace/logs; MESH=/home/workspace/zo_mesh; SENTINEL=/home/workspace/zo_sentinel
mkdir -p $LOGS
TS=$(date '+%Y-%m-%d %H:%M:%S'); HEALTHY=true; ACTIONS=()
RESTART_VERIFY=(); SVC_VERIFY=()
log() { echo "[$TS] $1"; }

TRUST_PIPELINE=(
    candidate_promoter_daemon.py
    candidate_npm_promoter.py
    registry_promoter_daemon.py
    fingerprint_runner_daemon_v3.py
    mcp_scanner.py
    signal_analyser.py
    trust_synthesiser.py
    threat_intel_ingestor.py
    risk_ranker.py
    attestation_engine.py
)

# svc-free-the-port (2026-09-26, GH #5580)
#
# `pkill -f "$script"` cannot kill what is actually wedged. For WriteService
# $script is write_service_wrapper.sh -- the WRAPPER -- while the process
# holding :8772 and the duckdb lock is write_service.py. On 2026-09-26 a hung
# WriteService (TCP accepting, /health never answering) survived every restart
# for ~45 minutes: the watchdog killed the wrapper, relaunched it, and each new
# child died on "address already in use" plus "Conflicting lock is held ...
# (PID 1125)", once a minute, "attempt 9" and climbing -- while
# registration_drift_check filed #5580 reporting the service as not running.
# Killing the launcher is not freeing the port. Ask the PORT who holds it.
#
# Idempotent: rc 0 no-op when nothing is listening. Latched: re-reads the port
# after each signal instead of assuming the kill worked.
_port_holders() {
    local port=$1
    ss -lntp 2>/dev/null | awk -v p=":$port" '$4 ~ (p "$")' \
        | grep -oE 'pid=[0-9]+' | cut -d= -f2 | sort -u
}

_free_port() {
    local port=$1 name=$2 pid sig held i
    for sig in TERM KILL; do
        held=0
        for pid in $(_port_holders "$port"); do
            if [ "$pid" = "1" ] || [ "$pid" = "$$" ]; then continue; fi
            held=1
            log "$name: pid $pid still holds :$port -- SIG$sig"
            kill -"$sig" "$pid" 2>/dev/null || true
        done
        if [ "$held" = "0" ]; then return 0; fi
        i=0
        while [ "$i" -lt 5 ]; do
            if [ -z "$(_port_holders "$port")" ]; then return 0; fi
            sleep 1
            i=$((i+1))
        done
    done
    if [ -z "$(_port_holders "$port")" ]; then return 0; fi
    log "$name: :$port STILL held after SIGKILL -- relaunch will fail"
    return 1
}

_svc() {
    local script=$1 port=$2 name=$3
    local code=$(curl -s -m 5 --connect-timeout 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:$port/health 2>/dev/null)
    code=${code:-000}
    if [[ "$code" != "200" ]]; then
        log "$name down (code=$code) -- restarting"
        pkill -f "$script" 2>/dev/null || true
        _free_port "$port" "$name"
        rm -f $LOGS/write_service_DEAD
        sleep 2
        case $name in
            WriteService) nohup bash $MESH/write_service_wrapper.sh >> $LOGS/write_service.log 2>&1 & ;;
            InfRouter)    nohup python3 $MESH/inference_router_service.py >> $LOGS/inference_router.log 2>&1 & ;;
            # svc-default-relaunch (2026-09-06, GH #4722): every other _svc entry is a
            # $SENTINEL/<script>.py API launched by go.sh 12.10/12.10b. This branch was
            # EMPTY before -- the watchdog pkill'd the service, relaunched nothing, and
            # logged <name>_restart_FAILED every tick while registration_drift_check
            # filed issues. Log names mirror go.sh so one service keeps one log.
            *)  local _lg=${script%.py}
                case $script in
                    forensic_detail_api_v2.py) _lg=forensic_detail ;;
                    bulk_assess_api.py)        _lg=bulk_assess ;;
                    manual_override_api.py)    _lg=manual_override ;;
                    approval_workflow.py)      _lg=approval ;;
                esac
                if [[ "$script" == *.py && -f "$SENTINEL/$script" ]]; then
                    nohup python3 $SENTINEL/$script >> $LOGS/sentinel_${_lg}.log 2>&1 &
                else
                    log "$name: no launch recipe for $script -- NOT relaunched"
                fi ;;
        esac
        sleep 3
        HEALTHY=false; ACTIONS+=("${name}_restart")
        SVC_VERIFY+=("$port|$name")
    fi
}

_bw_check() {
    local code=$(curl -s -m 5 --connect-timeout 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:8795/health 2>/dev/null)
    code=${code:-000}
    if [[ "$code" != "200" ]]; then
        log "BuildWatcher :8795 down (code=$code) -- use ZoComputer Hosting Restart button"
        HEALTHY=false; ACTIONS+=("bw_down")
    fi
}

# v3.4: pgrep + pkill anchored to "python.*<script>" so wrapper bash
# processes don't count toward the duplicate count or get killed.
# daemon-wrapper-aware (2026-09-06, GH #4722): two fixes, one function.
#  (1) The count pattern is anchored to a python EXECUTABLE ("^python..."), so a
#      `bash -c 'while true; do python3 ...'` launcher no longer counts as a
#      duplicate of its own child (LoopWatch/GraphRefresh were "deduplicated" --
#      i.e. killed and relaunched -- EVERY tick because of this).
#  (2) If go.sh owns the daemon through daemon_wrapper.sh, the wrapper respawns
#      it; this function must never launch a bare copy beside it. Before: kill
#      -> wrapper respawns -> bare relaunch -> 2 copies -> next tick dedup ->
#      forever (registration_drift_check + autopoiesis_bar_tracker SIGTERM'd
#      every 15 min; the drift check filed the bar tracker as "missing" in the
#      gap). Now: strays are killed, the wrapper's own child is kept.
_daemon() {
    local script=$1 logfile=$2 name=$3 start_cmd=$4
    local pat="^python[0-9.]* .*$script"
    local count=$(pgrep -c -f "$pat" 2>/dev/null)
    count=${count:-0}
    local wpid=$(pgrep -f "^bash [^ ]*daemon_wrapper.sh [^ ]* .*$script" 2>/dev/null | head -1)
    if [[ -n "$wpid" ]]; then
        if [[ "$count" -gt 1 ]]; then
            local p
            for p in $(pgrep -f "$pat" 2>/dev/null); do
                [[ "$(ps -o ppid= -p $p 2>/dev/null | tr -d ' ')" == "$wpid" ]] || kill $p 2>/dev/null
            done
            log "$name duplicates ($count) -- killed strays; wrapper $wpid keeps its child"
            HEALTHY=false; ACTIONS+=("${name}_dedup")
        elif [[ "$count" -eq 0 ]]; then
            log "$name down but daemon_wrapper $wpid is alive -- respawn is the wrapper's (backoff <=300s)"
        fi
        return
    fi
    # Self-looping supervisors (2026-12-23, graphify-kl-daily-refresh): a
    # `bash -c 'while true; do python3 <script> ...; sleep 30; done'` start_cmd
    # outlives a pkill of its python child and respawns it after the sleep. The
    # old dedup killed only the children and then launched ANOTHER supervisor,
    # so every dedup tick ADDED one (measured live: 2 -> 3 -> 4 GraphRefresh
    # supervisors at 09:16/09:32/09:47Z, i.e. 4-5 concurrent rebuilds of one
    # graph). Count the supervisors too, kill them FIRST, and never treat the
    # sleep gap between iterations (child absent, supervisor alive) as "down".
    local spat="^bash -c while true; do python[0-9.]* [^ ]*$script"
    local scount=$(pgrep -c -f "$spat" 2>/dev/null)
    scount=${scount:-0}
    if [[ "$count" -eq 0 && "$scount" -eq 0 ]]; then
        log "$name down -- restarting"
        eval "nohup $start_cmd >> $LOGS/$logfile 2>&1 &"
        HEALTHY=false; ACTIONS+=("${name}_restart")
        RESTART_VERIFY+=("$pat|$name")
    elif [[ "$count" -gt 1 || "$scount" -gt 1 ]]; then
        log "$name duplicates ($count procs, $scount self-loop supervisors) -- deduplicating"
        pkill -f "$spat" 2>/dev/null
        pkill -f "$pat" 2>/dev/null; sleep 2
        eval "nohup $start_cmd >> $LOGS/$logfile 2>&1 &"
        HEALTHY=false; ACTIONS+=("${name}_dedup")
        RESTART_VERIFY+=("$pat|$name")
    fi
}

_daemon_tp() {
    local script=$1
    local name="${script%.py}"
    local logfile="${name}.log"
    local pids=$(pgrep -f "python.*$script" 2>/dev/null)
    local count=$(echo "$pids" | grep -c .)
    count=${count:-0}

    if [[ "$count" -eq 0 ]]; then
        log "$name down -- restarting via daemon_wrapper"
        nohup bash $MESH/daemon_wrapper.sh "$name" "$SENTINEL/$script" >> "$LOGS/$logfile" 2>&1 &
        HEALTHY=false; ACTIONS+=("${name}_restart")
        RESTART_VERIFY+=("python.*$script|$name")
        return
    fi

    if [[ "$count" -gt 1 ]]; then
        log "$name duplicates ($count) -- deduplicating"
        pkill -f "python.*$script" 2>/dev/null; sleep 2
        nohup bash $MESH/daemon_wrapper.sh "$name" "$SENTINEL/$script" >> "$LOGS/$logfile" 2>&1 &
        HEALTHY=false; ACTIONS+=("${name}_dedup")
        RESTART_VERIFY+=("python.*$script|$name")
        return
    fi

    local pid=$(echo "$pids" | head -1)
    local etimes=$(ps -o etimes= -p "$pid" 2>/dev/null | tr -d ' ')
    etimes=${etimes:-0}

    if [[ "$etimes" -lt 5 ]]; then
        log "$name running but uptime ${etimes}s <5s -- possible crash loop, will recheck next tick"
        HEALTHY=false; ACTIONS+=("${name}_unstable")
    fi
}

# GH #3415 prevention 1 / FU-349: re-observe every restart ~10s later. A
# restart that yields no surviving process (or a service still non-200) is
# logged as a FAILURE, never as a repair. One sleep covers the whole batch,
# so a healthy tick costs nothing and a repair tick costs 10s.
_verify_restarts() {
    [[ ${#RESTART_VERIFY[@]} -eq 0 && ${#SVC_VERIFY[@]} -eq 0 ]] && return
    sleep 10
    local entry pat name port count code
    for entry in "${RESTART_VERIFY[@]}"; do
        pat="${entry%|*}"; name="${entry##*|}"
        count=$(pgrep -c -f "$pat" 2>/dev/null)
        count=${count:-0}
        if [[ "$count" -eq 0 ]]; then
            log "$name RESTART FAILED -- no surviving process 10s after relaunch (check its log for an import traceback)"
            HEALTHY=false; ACTIONS+=("${name}_restart_FAILED")
        fi
    done
    for entry in "${SVC_VERIFY[@]}"; do
        port="${entry%|*}"; name="${entry##*|}"
        code=$(curl -s -m 5 --connect-timeout 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:$port/health 2>/dev/null)
        code=${code:-000}
        if [[ "$code" != "200" ]]; then
            log "$name RESTART FAILED -- /health $code 10s after relaunch"
            HEALTHY=false; ACTIONS+=("${name}_restart_FAILED")
        fi
    done
}

# MERGE_AUDIT_2026-08-23 B2: the build workspace is a mutable tree that no gate
# observes. On 2026-08-14 it was 26 commits behind main and carried an untracked
# app/routers/__init__.py that shadowed the committed namespace package, breaking
# the media_assets spine mount and every local `import app.*` for three days. CI
# never saw it -- CI tests origin/main; the builder and its self-tests run HERE.
# A diverged workspace does not just carry defects, it makes every local gate
# result describe a tree that exists nowhere else. Observed every tick now.
# Logic lives in tools/ (the v3.8 janitor precedent) so this file stays minimal.
_workspace_hygiene() {
    local out
    out=$(cd $SENTINEL && timeout 60 python3 tools/workspace_hygiene_check.py --quiet 2>&1)
    if [[ $? -ne 0 ]]; then
        log "build workspace hygiene FAIL -- ${out//$'\n'/ | }"
        HEALTHY=false; ACTIONS+=("workspace_hygiene_FAIL")
    fi
}

_compact_logs() {
    local max_bytes=$((5 * 1024 * 1024))   # 5 MB
    local keep_lines=10000
    local count=0
    for f in $LOGS/*.log; do
        [[ -f "$f" ]] || continue
        local size=$(stat -c %s "$f" 2>/dev/null)
        size=${size:-0}
        if [[ "$size" -gt "$max_bytes" ]]; then
            tail -n "$keep_lines" "$f" > "${f}.tmp" 2>/dev/null && mv "${f}.tmp" "$f"
            count=$((count + 1))
        fi
    done
    if [[ "$count" -gt 0 ]]; then
        log "compacted $count log(s) >5MB to last $keep_lines lines"
        ACTIONS+=("compacted_${count}_logs")
    fi
}

_self_heartbeat() {
    local actions_json
    # Join ACTIONS array elements with commas (POSIX compatible)
    local joined=""
    for act in "${ACTIONS[@]}"; do
        [[ -n "$joined" ]] && joined="$joined,$act" || joined="$act"
    done
    local payload="{\"ts\":\"$TS\",\"healthy\":$HEALTHY,\"actions\":\"$joined\"}"
    curl -s -m 5 -X POST http://127.0.0.1:8772/write \
        -H 'Content-Type: application/json' \
        -d "{\"table\":\"mesh_memory\",\"rows\":[{\"agent_id\":\"watchdog\",\"memory_type\":\"watchdog_tick\",\"content\":$(echo "$payload" | python3 -c 'import sys,json; print(json.dumps(sys.stdin.read()))'),\"importance\":0.4}]}" \
        > /dev/null 2>&1 || true
}

# === MAIN ==================================================================

[[ -f "$LOGS/write_service_DEAD" ]] && { log "WriteService DEAD sentinel -- forcing restart"; pkill -f 'write_service' 2>/dev/null; sleep 2; rm -f $LOGS/write_service_DEAD; }

_svc write_service_wrapper.sh   8772 WriteService
_svc inference_router_service.py 8773 InfRouter
_bw_check

_daemon pipeline_bridge.py       pipeline_bridge.log      PipelineBridge  "python3 $MESH/pipeline_bridge.py"
_daemon t2_consumer_agents.py    t2_consumer.log          T2Consumer      "python3 $MESH/t2_consumer_agents.py"
_daemon anti_entropy_daemon.py   anti_entropy_daemon.log  AntiEntropy     "python3 $MESH/anti_entropy_daemon.py"
_daemon mesh_self_diagnostics.py self_diagnostics.log     SelfDiag        "python3 $MESH/mesh_self_diagnostics.py"
_daemon data_velocity_engine.py  data_velocity.log        DataVelocity    "python3 $MESH/data_velocity_engine.py"
_daemon wisdom_synthesiser.py    wisdom_synthesiser.log   Wisdom          "python3 $MESH/wisdom_synthesiser.py"
_daemon run_manager.py           manager.log              Manager         "python3 $MESH/run_manager.py daemon"
_daemon goose_runner.py          goose_runner.log         GooseRunner     "env ZO_ESCALATE=1 python3 $SENTINEL/goose_runner.py"
_daemon proposed_to_pending_promoter proposed_to_pending_promoter.log PromoterP2P "bash -c 'cd $SENTINEL && exec python3 -m zo_sentinel.promoters.proposed_to_pending_promoter'"
# Rotator: owns intent_engine_daemon (06:00-21:59 ET) and he_who_comes_next
# the other eight hours. It was UNDECLARED until 2026-09-15, so the 05:59Z
# reboot killed it and nothing restarted it -- orphaning BOTH children and
# filing chairman issue #5103. _daemon defers to the wrapper when one is
# alive, so this never races the running copy.
_daemon intent_rotation_service.py intent_rotation_service.log IntentRotation "bash $MESH/daemon_wrapper.sh intent_rotation_service $MESH/intent_rotation_service.py"

# gh5601-supervise-go-sh-only-daemons (2026-09-27, GH #5601): four daemons were declared in go.sh
# ONLY. The 2026-09-26T22:16Z host restart took them out and NOTHING retried
# them: measured 8h later, pgrep found 0 children and 0 `while true` wrappers,
# and 32 watchdog ticks had passed without a single restart line for any of
# them, because this file had never been told they exist. go.sh:574 calls the
# first two "self-looping, crash-respawn" -- but the respawner is a bash
# wrapper that does not survive the event recovery is for. Identity here is the
# script PATH inside the cmd (registration_drift_check._key), so these join
# go.sh's declarations instead of creating phantom CamelCase halves, and
# one_sided falls by 4 on the instrument that already reports it.
# _daemon defers to a live daemon_wrapper, so this never races go.sh's copy.
_daemon loop_watch.py             loop_watch.log            LoopWatch      "bash -c 'while true; do python3 $SENTINEL/loop_watch.py --interval 1800; sleep 30; done'"
_daemon graph_refresh.py          graph_refresh.log         GraphRefresh   "bash -c 'while true; do python3 $SENTINEL/tools/graph_refresh.py --interval 900; sleep 30; done'"
_daemon world_article_feeder.py   world_article_feeder.log  WorldArticles  "python3 $MESH/world_article_feeder.py"
_daemon autopoiesis_bar_tracker.py autopoiesis_bar_tracker.log AutopoiesisBar "env ZO_DAEMON=1 bash $MESH/daemon_wrapper.sh autopoiesis_bar_tracker $SENTINEL/tools/autopoiesis_bar_tracker.py"

# gh5601-restore-22-dropped-supervisor-entries (2026-09-27, GH #5601, cycle-0147)
#
# MEASURED, not inferred: watchdog.sh.bak-20260915-063106 carries 33 supervisor
# entries; the live file as of mtime 2026-09-26T18:41:33Z carried 12. ONE edit
# dropped 22 of them (33 baseline + IntentRotation added since, minus the 12 that survived), and left their justification comments behind (the
# RegistrationDriftCheck block below still explains an entry that was gone),
# which is how we know it was a rewrite accident and not a pruning decision.
# The 22:16Z reboot then killed the four that nothing else kept alive (#5601);
# the other 17 survived only by not having crashed yet. registration_drift_check
# -- the instrument that FILES these findings -- was among the dropped and was
# measured DEAD (pgrep 0) for the whole window, so the surface that would have
# reported this loss was itself part of it.
#
# Restored verbatim from that backup, deduplicated by script token, so this is
# idempotent: every entry whose daemon is already running is a no-op on the very
# first tick (_daemon returns when count==1), and only the genuinely-down ones
# are relaunched. Every script path was confirmed to exist before restoring.
_daemon registration_drift_check.py registration_drift_check.log RegistrationDrift "env ZO_DAEMON=1 python3 $SENTINEL/tools/registration_drift_check.py"
_svc registry_api.py            8781 RegistryApi
_svc approval_workflow.py       8780 ApprovalWorkflow
_svc forensic_detail_api_v2.py  8779 ForensicDetail
_svc bulk_assess_api.py         8784 BulkAssess
_svc search_api.py              8782 SearchApi
_svc manual_override_api.py     8776 ManualOverride
_daemon ladder_shim.py                        ladder_shim.log                        LadderShim      "python3 $SENTINEL/ladder_shim.py"
_daemon gate_scheduler.py                     gate_scheduler.log                     GateScheduler   "python3 $SENTINEL/gate_scheduler.py"
_daemon sentinel_directive_generator_goose.py sentinel_directive_generator_goose.log DirectiveGen    "python3 $SENTINEL/sentinel_directive_generator_goose.py"
_daemon signal_bridge.py                      signal_bridge.log                      SignalBridge    "python3 $SENTINEL/signal_bridge.py"
_daemon ecosystems_metadata_fetcher.py        ecosystems_metadata_fetcher.log        EcosystemsMeta  "python3 $SENTINEL/ecosystems_metadata_fetcher.py"
_daemon candidate_github_promoter.py          candidate_github_promoter.log          CandGithubProm  "python3 $SENTINEL/candidate_github_promoter.py"
_daemon discovery_npm_paginator.py            discovery_npm_paginator.log            DiscNpmPage     "python3 $SENTINEL/discovery_npm_paginator.py"
_daemon discovery_github_paginator.py         discovery_github_paginator.log         DiscGhPage      "python3 $SENTINEL/discovery_github_paginator.py"
_daemon liveness_probe.py                     liveness_probe.log                     LivenessProbe   "python3 $MESH/liveness_probe.py"
_daemon trigger_watcher.py                    trigger_watcher.log                    TriggerWatcher  "python3 $MESH/trigger_watcher.py"
_daemon zo_sentinel_builder.py                zo_sentinel_builder.log                SentinelBuilder "python3 $MESH/zo_sentinel_builder.py"

# v3.8: build->publish pipeline janitor -- ghost .done sweep + heal the
# publisher/ingestor/governor `python3 -m` loops when they crash-loop on the
# module-shadow import bug. Self-contained in tools/sentinel_janitor.sh so this
# precious file stays minimal and go.sh stays out of it entirely. Idempotent and
# non-thrashing (only acts on a broken/absent loop), so safe every tick.
bash $SENTINEL/tools/sentinel_janitor.sh >> $LOGS/sentinel_janitor.log 2>&1 || true

for sc in "${TRUST_PIPELINE[@]}"; do
    _daemon_tp "$sc"
done

# v3.4: pgrep pattern includes "python" prefix to skip wrapper scripts.
WD=$(pgrep -c -f 'python.*run.py --daemon' 2>/dev/null)
WD=${WD:-0}
if [[ "$WD" -gt 2 ]]; then
    log "WorldAgent duplicates ($WD) -- deduplicating"
    pkill -9 -f 'python.*run.py --daemon' 2>/dev/null; sleep 3
    cd /home/workspace/world_agent && nohup python run.py --daemon >> $LOGS/world_agent.log 2>&1 &
    HEALTHY=false; ACTIONS+=("wa_dedup")
    RESTART_VERIFY+=("python.*run.py --daemon|WorldAgent")
elif [[ "$WD" -eq 0 ]]; then
    log "WorldAgent down -- restarting"
    cd /home/workspace/world_agent && nohup python run.py --daemon >> $LOGS/world_agent.log 2>&1 &
    HEALTHY=false; ACTIONS+=("wa_restart")
    RESTART_VERIFY+=("python.*run.py --daemon|WorldAgent")
fi

IE=$(pgrep -c -f 'python.*intent_engine_daemon.py' 2>/dev/null)
IE=${IE:-0}
[[ "$IE" -gt 1 ]] && { log "IntentEngine dedup ($IE)"; pkill -f 'python.*intent_engine_daemon.py' 2>/dev/null; sleep 2
    nohup python3 /home/workspace/Skills/childofintent-intent-engine/scripts/intent_engine_daemon.py >> $LOGS/intent_engine.log 2>&1 &
    HEALTHY=false; ACTIONS+=("ie_dedup")
    RESTART_VERIFY+=("python.*intent_engine_daemon.py|IntentEngine"); }

BYOK=$(grep -rl 'model_name.*byok:' /home/workspace/Skills/ --include='*.ts' --include='*.py' 2>/dev/null | grep -v '.bak.' | head -5)
[[ -n "$BYOK" ]] && { log "BYOK ALERT: $BYOK"; HEALTHY=false; ACTIONS+=("byok_alert"); }

_verify_restarts
_workspace_hygiene
_compact_logs
_self_heartbeat

$HEALTHY && log "all healthy" || log "repaired: ${ACTIONS[*]}"
echo ""
