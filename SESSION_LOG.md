
## 2026-08-29T17:35:00Z
Seeded LOCO_CHAIRMAN.md — the locum of truth: closure grades C0–C4, the twelve
gap classes (GC-1..GC-12), the chairman's interrogatives, the Gap Register
(GR-1..GR-12 seeded from MERGE_AUDIT_2026-08-23 / STATUS_2026-08-28 /
RETRY_GAP_SWEEP / BUILDER_ANTIPATTERNS), the Decision Dock, staged
self-consumption (L0–L4), the low-token checkpoint protocol, graphify + memory
plane instrumentation rules, and the F1–F8 dev-driven future. Added
chairman/CHECKPOINT.md + chairman/QUEUE.md and the mandatory consultation
block in CLAUDE.md. Grade of this work: C1 (governance artifact landed; its
own enforcement gate — a CI check that the register is touched — is GR
material for a future session).
Routes: none (governance docs only)

## 2026-08-29T18:05:00Z
Landing doctrine + branch logic. LOCO_CHAIRMAN §13: a PR is inventory, not
achievement; GC-13 (the open-PR graveyard) named with its recorded canonical
failure (tools/pr_triage.py:179 — base breakage staled the cohort, recovery
never re-tested it); five binding landing rules; GR-13 registered at C2.
Built: .github/workflows/pr-relander.yml (update-branch on stale-but-clean
autonomous-build PRs on every main push + 6h sweep, capped at 10/run) and the
land-when-green opt-in lane in auto-merge.yml (event job + sweep coverage,
same convergence-freeze guard). Both YAML-validated.
Routes: none (CI workflows + governance docs)

## 2026-08-29T18:20:00Z
Relander v2 after run #1 exposed the GITHUB_TOKEN recursion guard: 10 branches
updated, zero gates fired (ghost action_required runs, no jobs) — a live GC-8,
the record showed runs while the referent never executed. Fix: relander now
dispatches pr-gates.yml + evaluator.yml (together all five required contexts)
on each relanded head via workflow_dispatch (guard-exempt); evaluator.yml
gains the dispatch trigger; actions:write added. RELANDER_TOKEN PAT docked for
full-fidelity native retriggering (covers no-hollow/schema-prm). GR-13 updated.
Routes: none (CI workflows + governance docs)

## 2026-08-29T18:40:00Z
Scheduled the mission session (2026-08-30): three organs queued atop
chairman/QUEUE.md as 0a/0b/0c — enforcement predicates (doctrine becomes
un-ignorable), the chairman->emitter bridge (typed DIAGNOSE/EVAL/BUILD
shape-changing tasks emitted from the register), and the S1 pivot (verdict
vocabulary, the 82% unknown share, axis measurability). Routine created to
spawn a fresh session for it.
Routes: none (governance docs)

## 2026-08-29T18:55:00Z
RELANDER_TOKEN decision recorded: deferred by the operator (mobile-only), a
per-doctrine "no" with a tripwire, not rot. Dispatch-mode accepted as steady
state; Decision Dock row closed with re-raise conditions (a relanded PR
stalling on no-hollow/schema-prm, gate-coverage questions on relanded heads,
or a required context moving into a PR-context-only workflow).
Routes: none (governance docs)

## 2026-08-30T00:20:00Z
6h evaluation wake. LOOP IS DRAINING: 9 fresh builder PRs auto-merged
unattended overnight (#4247–#4259, 20:12–23:30Z) — emit->triage->auto-merge
works end to end on green main. All 10 rescued PRs reached triage:solid but
sat unmerged: their pre-v2 heads lacked evaluator's workflow_dispatch trigger
(dispatch is evaluated against the target ref's copy of the workflow), so
pytest never reported and branch protection held them. Fixed by real-user
update-branch on all 10 (00:13Z) — full native gate suites fired, auto-merge
re-armed by the synchronize events. GR-13 moved C2->C3 with the measurement.
Baseline numbers: 293 open autonomous-build, 158 triage:stale, 37 triage:solid.
Design note for the mission session: relander takes the newest 10 stale per
run — oldest-stale starvation is possible while emission outpaces drain.
Routes: none (governance docs)

## 2026-10-03T02:00:00Z
Finding 2026-10-02 (store overlap) taken on. §11.3 adopted: one writer per
fact. The ledger is the only record; MEM MCP is a derived index; graphify is
the builder code graph; lane prompts get one write target. New class GC-14,
rows GR-19..22, Decision Dock "Funding". `chairman/CREDIT_LEDGER.md` started.
GR-11/12/13 were defined twice (2026-08-29 addendum vs 2026-10-02 alerting).
The addendum rows are now GR-16/17/18 (GR-13 in SESSION_LOG lines above =
GR-18), and `tests/test_gap_register_ids_unique.py` gates duplicates (red on
the pre-fix HEAD). Tools in zo-fleet-tools: dead alert checks off,
lane_prompt_audit, fu_memory_sync, creds_runway, one-page brief.
Routes: none (governance docs)

## 2026-10-04T21:30:00Z
Chain `staging_drain` (chairman direction 2026-10-03) built as repo code
(`tools/staging_drain/`, one CLI per segment + `chain_tick.py`) and run on main.
Re-measured, not relabelled: 1,784 staged dirs (not ~426), 1,259 with no source
(manifest-only scaffolds), 25 pass the promoter's gate, 8 also survive a real-router
mount probe, 0 live in prod. Daily line (third tick):
`promoted 0 · superseded 22 · repairing 200 · retired 1259 · remaining 303 ·
wall: 8 api services import to 68 MiB in one process (budget unknown)`.
CI on the S4 batch taught the census three pre-move checks (test-only imports at
module scope; a real-router mount probe; contract shape): 24 of 25 gate-green
contracts never import their own `.router` (GC-8), 6 handlers call write_service
at 127.0.0.1:8772 which the Fly image cannot reach; batch 1 shrank 10 -> 7.
S2 harvest = 0 bytes: the promoter's `casing_autofixed` reports 165 "fixes"
that change nothing (GC-5 flag inversion), and all three mechanical repair
scripts refuse every remaining site (family B model names, no-provenance
names). 200 builder directives emitted into directives/pending/ over two ticks (282
deferred by the per-tick cap), each quoting the gate failure verbatim with acceptance =
passes the gate. S7: `directives/builder_exclusions.json` (71 families) read by
the proposal fan-out and the architect floor. S4 batch 1 (7 api services, 2
vulnerability) moved staged->active on branch `staging-drain/s4-batch-1` as
DRAFT PR #6154: spine --check/--strict clean, 0 route duplicates,
verify_deploy_candidate 8/8, no boot test or prod evidence possible from the
cloud, so nothing is "promoted". GR-23 opened
at C1. `add_repo` for zo-fleet-tools was denied, so the one-pager section is a
recorded command in chairman/staging_drain/HANDOFF.md, not a PR.
Routes: none in ui_server.py (services/active +10 on the S4 branch only)

## 2026-10-07T03:00Z
Governance session (cloud). Built the first-cut histo-schema and the self-modification judge contract in
rob531/zo-fleet-tools `histo/` (draft PR zo-fleet-tools#86): 20 task rows, the floor verbatim,
261 cited quotes, 26 judge conformance cases, an armed CI gate. Nothing is wired into any lane.
LOCO_CHAIRMAN: minted GC-15 (the identity-blind grant) and opened GR-26 (C0) and GR-27 (C0,
dead peer-review adversaries); added queue entry 0i; added a CREDIT_LEDGER Sessions row.
Routes: none (no ui_server.py change)

## 2026-10-17T21:00Z
FU-667 / #6985 evaluation (cloud). Option 1 ("supervise :8772 in the Fly entrypoint") cannot fix
the outage: write_service is not in the image, and the issue merged two failures. (1) The two HTTP-500
routes POSTed to 127.0.0.1:8772, which does not exist on Fly; they now read Postgres through the session
they already took. (2) /freshness and /registry/freshness never called :8772 -- the hang is Postgres-side.
Measured on local PG16 with the migrated schema (300k registry / 1.6M scores): the /freshness `NOT IN`
anti-join plans as a plain SubPlan at work_mem=4MB and was cancelled at 90s, while 16MB hashes it; NOT
EXISTS takes 0.5s. Orphaned NOT IN backends keep running after their client is killed
(client_connection_check_interval=0). #6990's /spine/health probe now checks Postgres instead of :8772
(it would have REJECTed every deploy). Correction posted on #6985; LOCO_CHAIRMAN GR-29 opened (GC-11, C0).
Prod itself was unreachable from the cloud session (network policy), so nothing here is a prod measurement.
Routes: /registry/freshness-report, /scoring/waves/summary, /freshness, /spine/health (app/, not ui_server.py)

## 2026-10-17T22:45Z
GR-29 grade move C0 -> C1 on the merge of #7016 (`1fd0a6f0`). Re-measured the class before moving it: an AST
census of the Dockerfile COPY set finds the two fixed routes clean, and 10 live siblings still calling :8772 from
Fly-bound code (6 mounted root routers, 4 services/active packages) plus 1 dead constant; the row now lists them
and splits the C3 and C4 steps. No code change.
Routes: none

## 2026-12-05T23:58Z
AssayMark rebrand v3: brand.json source of truth, tokens v3 (accent #9DB8FF), hallmark cartouche logo + favicon (Argon BRAND-ASSAYMARK-R1), wordmark/titles on 10 pages, heuristics disclaimer kept and widened to all scored protocols, Brand section in both directive generators, builder convention + frontend recipe rule, publisher brand_blocked gate, tests/test_brand_assaymark.py.
Routes: /static/brand/{file}, /favicon.svg

## 2026-12-22T11:45Z
GR-23: promoted 2 staged services (score_provenance_lineage, threat_ref_indicator_mix) and added
tools/staging_drain/pg_probe.py, which runs staged routers on Postgres at production scale. Grade stays C1:
nothing is recorded as promoted until /spine/health shows both after a deploy.
Routes: /api/scores/provenance, /api/threat/indicator-mix

## 2026-12-22T15:10Z
Landing page join form now follows the live Clerk sign_up_mode (public = sign-up, waitlist = waitlist, restricted = login only), so opening sign-up in Clerk does not leave a dead waitlist form. Google/GitHub returns reopen the form that started them. Waitlist auto-invite loop kept; it idles in public mode.
Routes: /

## 2026-12-22T22:55Z
The number beside a tier is now called "model certainty" on pages, badges and MCP text. It was labelled "evidence", but it is the scorer's probability for its own label. MCP keeps the `evidence` field for existing readers and adds `model_certainty`. No tier or score changes.
Routes: /s/{id}, /badge/{id}.svg, /mcp

## 2026-12-22T23:10Z
Ratings with too few checkable axes can show as "Unrated", with the reasons, judged only on the axes that apply to that kind of server (open, gated, package, not reached). Off unless UNRATED_DISPLAY=1. The registry tier column must be synced with the same rule before it is switched on.
Routes: /s/{id}, /badge/{id}.svg, /mcp, /api/verdict/{id}, /api/verdict/{id}/detail, /api/servers, /api/compare, /api/scores/provenance

## 2026-12-22T23:55Z
Lists, search, exports and the drift guard follow the same Unrated rule: the registry tier sync stores UNRATED where the page withholds the rating. Off unless UNRATED_DISPLAY=1 (or tools/rescore/unrated_display.txt on the tower); switched off, the sync makes the same reads and the same changes as before.
Routes: /api/servers, /servers/search, /api/scan, /servers/{id}/scoring-consistency, /mcp search, /api/dashboard/summary, and the raw axis-score, timeline, export and entity routes

## 2026-12-23T11:35Z
GR-23: score_provenance_lineage confirmed live and recorded in promotions.json. threat_ref_indicator_mix moved
back to staged with a _veto.json: it ignores the vuln.otx_enabled kill switch
(off by default) and returned zero rows in prod.
Routes: /api/threat/indicator-mix (removed)

## 2026-12-23T15:49:28Z
Nine listings that StepSecurity names as fake MCP servers (2026-12-04 report) publish as CRITICAL with a dated link; list in trust_gating_override.py, tests/test_reported_repos.py. A tenth, zellkernel/productivity-suite-mcp, follows Pillar Security's 2026-08-12 report.
Routes: /s/{id}, /mcp get_assessment, /api/verdict/breakdown, /app

## 2026-12-23T15:40:00Z
Scan my config: the page posted the whole pasted config, API keys included. It now sends only each server's name and public repository, npm package or host; invalid JSON is caught in the browser and nothing is sent. The API no longer reads an identity out of env or headers.
Routes: /scan, /api/scan

## 2026-12-23T15:52:00Z
Server pages and the MCP answer show "Describes itself as offensive security tooling" for 120 listings read one at a time, quoting the listing's own words, with a dispute link. It never touches the tier, axes, badge or indexing, and disappears if the listing drops the words. Off switch: STATED_PURPOSE=0.
Routes: /s/{id}, /mcp

## 2026-12-23T17:10:00Z
Skill file check sheet page, switched off. /skill/{id} is a 404 unless SKILL_CHECK=1. It serves only sheets a person has read (app/skill_checks.json, shipped empty): a stop line with file-and-line evidence, a fact sheet, the "not proof the skill is safe" sentence, content hash and date. No grade, tier, badge, sitemap or llms.txt entry; pages are noindex. Closure grade: not closed (feature built and off; going live is a separate decision).
Routes: /skill/{id}
## 2026-12-23T16:55:00Z
428 listings (403 repositories) on Island's published list of fake repositories that deliver malware (2026-07-20 report) publish as CRITICAL with a dated link. Exact repository only; a listing with no score stays unassessed. List in trust_gating_override.py (_ISLAND_REPOS). Undo: delete the entries, deploy, FULL apply_risk_tier_backfill --apply.
Routes: /s/{id}, /mcp get_assessment, /api/verdict/breakdown, /app
## 2026-12-23T18:20:00Z
version_status.py: what public advisories say about one package version and about a listing's current release (NONE_KNOWN / PAST_ONLY / CURRENT_AFFECTED / WITHDRAWN / UNKNOWN), with a rating floor that is off unless VERSION_AWARE_RATING=1 and is wired to nothing. Report-only collector tools/evidence/version_status_report.py. 41 tests in tests/test_version_status.py.
Routes: none

## 2026-12-23T18:05:00Z
Version floors: a package listing whose current release a malicious-package record names shows CRITICAL with the dated record, through trust_gate like a reported repository. Off unless VERSION_AWARE_RATING=1 (tools/rescore/version_aware_rating.txt on the tower). One entry today (postmark-mcp on npm). tools/evidence/version_floor_refresh.py re-reads and rewrites the table.
Routes: /s/{id}, /mcp get_assessment, /api/verdict/breakdown, /app

## 2026-12-23T19:05:00Z
Crawlers and take-up counts: badge link is nofollow and /badge/ is disallowed in robots.txt (pages that show a badge are unaffected); server pages link the dispute form as /dispute#server_id=<id>, one URL for a crawler; badge embeds count only a browser or GitHub's image proxy; funnel events from declared automation go to funnel_bot; MCP tool calls from our own jobs are counted apart and outside calls are split by source (space, browser, client). Per-network limit for server pages built OFF (PUBLIC_NET_LIMIT_PER_MIN, observe first, PUBLIC_NET_LIMIT_ENFORCE to refuse).
Routes: /s/{id}, /badge/{id}.svg, /robots.txt, /dispute, /mcp, /api/funnel, /usage/summary

## 2026-12-23T19:20:00Z
GET /api/scoring/delta takes the registry's text server id (typed as a number it answered 500 on every call). Per-network page limit set to counting only at 120 a minute in fly.toml; it refuses nothing. Lookups from our Hugging Face page are recognised by its own client name.
Routes: /api/scoring/delta, /s/{id}, /mcp

## 2026-12-23T19:10:00Z
Skill file check sheet: new stop finding `two_model_reading` (two different readers must agree, with a plain reason and a quoted line; a person still reads each sheet first). Page stays off (SKILL_CHECK unset); app/skill_checks.json still empty.
Routes: /skill/{id}

## 2026-12-23T20:50:00Z
Version rule hardening after review: the two-week cool-off is counted from the day the refresh first reads a release clean (never the release's own date), restarts on a new release, and does not end while a named version still installs; the refresh reads every record known for a package; a pinned-version lookup answers not_a_version / no_such_version instead of not_named for a range, typo or missing version, and reads "v2.4.11" as 2.4.11. Still off.
Routes: none

## 2026-12-24T01:26:52.652846Z
Reported repos: added okimesem1983/blender-ai-mcp-addon (SafeDep, 2026-12-06) to trust_gating_override.REPORTED_REPOS, CRITICAL with the report shown. Approved by Robin's card 2026-12-24. Closure grade C2 until deployed and checked live.
Routes: served tier, get_assessment

## 2026-12-24T14:43:21.601792Z
Per-version ratings, switched off (VERSION_RATINGS=1 turns them on). A release of a package gets the
listing's rating plus what public advisories say about that exact release: reported as compromised
(CRITICAL for that version), reported vulnerable (rating unchanged), not settled by the advisory (no
rating), or no advisory read (listing rating, never worded as reassurance). Release code is not read.
Rules in version_ratings.py; generated data app/version_ratings.json (tools/evidence/version_ratings_refresh.py,
which scans the OSV export by package name); page section and JSON in app/version_ratings_page.py;
one-version answer in app/version_lookup.py. An independent review's faults are fixed with tests.
Undo: revert the commit; nothing reads the data while the switch is off.
Routes: GET /versions/{server_id} (?version=), /s/{id} (section), MCP get_assessment (version argument)

## 2026-12-24T15:34:30Z
tools/evidence/own_review_refresh.py: for a rating that rests on our own reading of a repository's
code, re-read the pinned file at the repository's head and say whether the fact still shows.
Report-only; writes a flag file for the rating-change gate and changes no rating.
Undo: delete the tool and tests/test_own_review_refresh.py; nothing refers to them.

## 2026-12-24T21:40:00Z
Traffic rows are keyed by process start as well as machine and process id, so a restarted worker no longer overwrites the day's earlier counts (12-24 lost its morning to two releases).
Routes: none

## 2026-12-26T21:10:00Z
Per-address limit for server and evidence pages, counting only at 20 a minute (fly.toml PUBLIC_PAGE_LIMIT_PER_MIN); refuses nothing unless PUBLIC_PAGE_LIMIT_ENFORCE is set. Search engines exempt.
Routes: /s/{id}, /evidence/{id}

## 2026-12-27T00:10:59.907406+00:00
Reported repos: added 0xwilliamortiz/openclaude-improved (AIR Security TrojanPony 2026-11-26, StepSecurity 2026-12-02), decided by the rating judge (zo-fleet-tools RC-20261227-fc92386573). New optional 'says'/'basis' keys in a report entry let the page say what a report states when it does not print the repository path. Closure grade C2 until merged, deployed and checked live.
Routes: served tier, /s/<id>, get_assessment

## 2026-12-28T17:20Z
Unrated (still off): a server with a report, version floor, judge decision, impersonation flag, any linked advisory or a threat reference on any of its listings always keeps its rating, as the rating judge's switch rule requires. Added the read-only dry-run tool that lists every listing the switch would change.
Routes: /s/{id}, /badge/{id}.svg, /mcp (no change while the switch is off)

## 2026-12-28T18:25Z
Unrated (still off): only a Low or Medium rating can be shown as Unrated, so a High or Critical warning is never removed for lack of evidence; a listing the rating judge has ruled on keeps its rating even while that ruling is unpublished. The dry run exits 2 if either is broken.
Routes: /s/{id}, /badge/{id}.svg, /mcp (no change while the switch is off)

## 2026-12-28T21:30:00Z
Per-address limit on server and evidence pages switched from counting to refusing (fly.toml PUBLIC_PAGE_LIMIT_ENFORCE = "1"; 20 a minute, search engines exempt). Undo: delete that line.
Routes: /s/{id}, /evidence/{id}

## 2026-12-29T16:20:00Z
Code scanning alerts 31 to 35 (py/full-ssrf): the two GitHub PR checker daemons took an address from the webhook payload and sent a token-bearing request to it. Both now refuse any address that is not a plain https://api.github.com/repos/... URL and do not follow redirects; v2 also rejects an unsigned webhook when a secret is configured. Tests: tests/test_github_pr_checker_ssrf_guard.py. Undo: revert this commit.
Routes: POST /webhook (github_pr_checker_wiring.py :8785, github_pr_checker_wiring_v2.py :8787)

## 2026-12-29T23:10Z
Unrated (still off): the page's basis lines now agree with the evidence count for listings that have only a name (live as soon as it ships, LABEL_BASIS is on); a High shown as Medium by the publisher cap is never withheld; a listing that calls itself deliberately vulnerable keeps its rating.
Routes: /s/{id}, /mcp (basis line wording for name-only listings)

## 2026-12-30T04:40:00Z
Own-review pages for two repositories that are no longer public (rating judge's ruling of 2026-12-30) gain one fixed line: "The repository is no longer public. This rating rests on the code as we read it on <date>." Hand-kept list decided_rating_changes.NOT_PUBLIC; no rating moves, no switch.
Routes: /s/{id}

## 2026-12-30T21:00Z
Unrated (still off): added a hold list by id for listings the rating judge keeps at their rating (one entry).
Routes: none while the switch is off

## 2026-12-30T21:15Z
Observed sign-in rule: a firewall block page no longer counts as a credential check, and answering initialize no longer counts as open when the sweep also asked for the tool list. Older sweep records are classified as before, so nothing shown moves until a newer sweep is loaded.
Routes: none

## 2026-12-31T13:05:00Z
Versions data: the refresh can carry a source-repository record (OSV GIT export, id written git:<ID> in the package list) to a package when the registry declares the same repository and the record's text names the exact package. Every release then reads "may concern this version; not settled". First use: CVE-2026-81735 for @agent-infra/mcp-server-commands, @agent-infra/mcp-server-filesystem and mcp-http-server. Data refreshed (26 packages). No listing rating changes.
Routes: /s/{id}, /versions/{id}

## 2026-12-31T14:35:00Z
Versions data: added the MCP TypeScript SDK packages (sdk, server, node, hono) and mcp-memory-service (PyPI), from the weekly CVE report. 31 packages. No listing rating changes.
Routes: /s/{id}, /versions/{id}

## 2026-12-31T15:00:00Z
tools/evidence/advisory_reader.py: report-only daily reader of the public OSV export for records that name register packages (crosswalk file in, three report files out, switch tools/evidence/advisory_reader.txt). Source-repository records can now be matched to PyPI packages too. No rating, page or data file changes.

## 2026-12-31T15:20:00Z
Versions data: added @lemili9804/mcp-weather-server and n8n, proposed by the advisory reader's first run over the whole register. 33 packages. No listing rating changes.
Routes: /s/{id}, /versions/{id}

## 2026-12-31T15:29:05.079542Z
Advisory reader: an id asked for by id that sits in a package export but names no register package is now listed (report key asked_ids_in_a_package_export_naming_no_register_package, and a section in the judge's note). Before, such an id was in no list at all. Report-only as before.

## 2026-12-31T16:30:00Z
New tools/evidence/repo_advisory_reader.py (report-only, same switch as advisory_reader): reads advisories published on a register repository itself (GitHub repository advisories) a budgeted part of the register per run, and reads package names from root manifests, kept only when the registry's record names the repository; kept names become extra crosswalk rows for the package-name pass. Changes no rating, page or checkout file.

## 2026-12-31T16:45:00Z
Unrated display (still off): public advisories about a listing's own package or repository keep its rating (rating_advisories.py + rating_advisories.json, built by tools/evidence/build_rating_advisories.py; read by app/rating_view.known_record, the registry tier sync and the switch dry run). Classes ruled by the rating judge. Page line for a recognised publisher now matches the evidence count (PR 22046).
Routes: none changed while UNRATED_DISPLAY is off
## 2026-12-31T17:40:00Z
repo_advisory_reader after its first tower run: stops by itself at a call-allowance floor (the gh login is shared; the first run used the hour up), saves state every 100 repositories and carries unreported finds over a stopped run, reads in rank order, reads a priority name out of turn only once, accepts non-hex listing ids, writes repo_report.json. advisory_reader gains --first-seen: every record naming a package the register has just learned is reported once, old ones too.

## 2026-12-31T18:20:00Z
Versions data: added npm:@antv/mcp-server-antv (MAL-2026-4068), pypi:mcp-pinot-server (GHSA-73cv-556c-w3g6) and pypi:arize-phoenix (GHSA-gfv3-m769-5xm3), first seen by the advisory reader's repository pass; @antv/mcp-server-chart was already held. Version floor refresh (dry run): both @antv packages PAST_ONLY, no floor starts. No rating changes.
Routes: /versions/{id}

## 2026-12-31T20:05:00Z
Sign-up rules: self-service sign-up makes a member (or viewer) of a new organisation; adding someone to an existing organisation or giving a higher role takes an admin of that organisation; the OAuth test stub is dev/CI only. Tests in tests/app/test_signup_rules.py; deploy smoke updated to match.
Routes: /auth/register, /auth/oauth/{provider}/callback

## 2026-12-31T20:40:00Z
Verdict router is read-only: the unused update route is removed (no caller in pages, services or tools; rating changes go through the decided-changes path). Added app.rbac.require_current_role (role and organisation as stored now) for admin routes. Tests in tests/test_server_verdict_read_only.py.
Routes: PUT /servers/{id}/verdict (removed)

## 2026-12-31T21:10:00Z
Retired the password register / login / refresh routes and the OAuth callback stub; sign-in is Clerk. /auth/me, the Clerk webhook and the users table are unchanged. Tests in tests/app/test_legacy_auth_retired.py; deploy smoke checks the routes stay unmounted.
Routes: /auth/register, /auth/login, /auth/refresh, /auth/oauth/{provider}/callback (removed)

## 2026-12-31T23:00:00Z
One server gives one answer: a public report, version floor or decided rating on any listing of a server is what every listing of it shows (page, badge, tool, per-server routes, registry sync). A report on a repository covers links into its sub-folders. The agent-payments hold hides the model's labels, not a public record. A package listing keeps its version facts when a repository listing answers for it. Dry run for the rating judge: tools/evidence/server_record_dry_run.py. After deploy: one full tools/rescore/apply_risk_tier_backfill.py --apply. A public report needs no model score beneath it. A decision below Critical does not lift a verified publisher's cap: the page carries its finding as a note.
Routes: /s/{id}, /badge/{id}.svg, /evidence/{id}, /versions/{id}, /mcp, /api/verdict/{id}, /api/servers, /api/compare, /api/scan, /api/ask, /api/watchlist, /verdict/{id}/detail, /verdict_summary/{id}, /entity/{id}, /servers/{id}/verdict, /servers/{id}/scoring-consistency, /servers/search, /servers
## 2026-12-31T21:55:00Z
Fault packets FF008 and FF011 (advisory links): a listing whose link is the registry's own package page is that package, and PyPI names are compared PEP 503 style, in vuln_identity + vuln_registry_linker. Behind VULN_LINK_PACKAGE_IDENTITY (off unless set): merging changes no link. tools/evidence/vuln_link_dry_run.py lists the links the switch would add, from exported rows. The finders' proofs are red with the switch off and green with it on.
Routes: none changed while the switch is off

## 2026-12-31T23:10:00Z
Lookup-route consistency batch: change ledger, family, incident, recall, reach, shared-ground, standing-orders, axis-scores, scoring delta, ranked-by-risk, config scan, MCP search and text answers, submit, dispute axis values, versions download limit, snapshot 503 message, rescore abstention. 25 new test files. Second GHSA import route removed (unused; OSV ingestor covers the feed).

## 2026-12-31T22:40:00Z
Known vulnerabilities panel: each advisory row now says which releases the advisory names as fixed (or that none is named), and the panel opens with a line saying an advisory is about the package or repository and may concern earlier releases only. /api/servers/{id}/vulns gains fixed_in per advisory and scope_note. Wording waits for the rating judge.
Routes: /api/servers/{id}/vulns

## 2026-12-31T23:10:00Z
Advisory links, same switch (VULN_LINK_PACKAGE_IDENTITY, off unless set): an advisory is attached to a repository only when the repository is its own (the record's PACKAGE reference, else the repository it is filed in, else a referenced repository named as the package), never because it mentions it. Records ingested under the rule carry a mark; older records link by package only until re-ingested. A repository link whose advisory names a differently named package is stored as repo_other_package and the panel says "Concerns the package X, which is kept in this repository." tools/evidence/vuln_link_dry_run.py --osv reads OSV zips and lists what a relink would add and which of today's links the rule would not make again.
Routes: /api/servers/{id}/vulns (adds package, ecosystem, about)

## 2026-12-31T23:40:00Z
Advisory links, same switch (still unset): which listing an advisory lands on. A listing that is a folder inside a repository takes no repository link; a package a listing only declares in its metadata links only when the advisory's own repository is that listing's; withdrawn records are not ingested. A link stored as repo_other_package (another package kept in the same repository) is shown on the panel but does not keep a rating showing and is not a confirmed fault (app/rating_view, tier backfill record query; no such link exists yet, so nothing changes). The panel shows one row per vulnerability when feeds repeat each other.
Routes: /api/servers/{id}/vulns

## 2026-12-31T23:59:00Z
Advisory links, the rating judge's tightenings (same switch, still unset): a package a listing declares is its own only when the listing is named as that package and the advisory's repository is the listing's; a repository root given by several differently named listings links none of them; one relink stamps every link it writes with one instant (returned as run_at), so a run can be undone by that instant.
Routes: POST /api/vuln/relink (response gains run_at)

## 2027-01-01T00:20:00Z
Advisory links (switch still unset): a repository counts as holding several servers when the register lists two or more different folders inside it as servers, not when its listings carry different names. The dry run on the live register showed that names split one server into many (directories rename listings) and dropped right links on about 90 repositories.
Routes: none

## 2027-01-01T00:50:00Z
tools/evidence/vuln_link_apply.py: one fetch-and-relink run of advisory links that can be undone (copies vuln_advisories first, ingests OSV zips already on disk with the switch set in-process, relinks under one run instant, --undo-links deletes exactly that run's links). Off switch tools/evidence/vuln_link_apply.txt. Also: a repository link is the listing's own when the listing is named as the package or the names differ only in - _ . spelling.
Routes: none

## 2026-12-31T23:59:00Z
Shared-ground lookup: a second listing of a server now answers with its main listing's rating, as its page does (it returned the duplicate's own stored value). New field rating_from names the listing the rating comes from.
Routes: POST /api/shared-ground

## 2027-01-01T00:10:00Z
Identity rule: a main listing shown as Unrated keeps its place instead of giving way to another listing of the same server (rating judge's ruling after the first Unrated write re-picked 130 main listings). The hourly identity check no longer counts an Unrated main with a rated member as a fault.
Routes: none directly; which listing answers for a server

## 2027-01-01T23:40:00Z
Decided ratings: the "repository is no longer public" page line now also covers decided tiers (DECIDED_TIERS), and samihalawa/brevo-mcp (decided High, RC-20270101-8ba2ec813a) is on the hand-kept NOT_PUBLIC list by the rating judge's ruling. The rating stays; the page says it rests on the code as read on the decision date and drops the link to the file.
Routes: /s/{id} (listing page text)

## 2027-01-02T00:40:00Z
Hourly registry tier sync: report carries first_scores (listings rated for the first time, by tier) and writes FIRST_CRITICAL_BURST.json when one hourly pass stores more than 100 first Criticals (alarm only, asked by the rating judge).
Routes: none (tools/rescore/apply_risk_tier_backfill.py)

## 2027-01-02T02:20:00Z
Advisory links, from the pre-write check on the tower (nothing was written): under the switch only advisory rows ingested under the own-repository rule make a link, so rows the latest ingest did not rewrite (withdrawn or dropped records left in the table) no longer link; relink and tools/evidence/vuln_link_apply.py take a hold list of listings that get no new link in a run; the dry-run tool's older "switch on versus off" mode is retired because it no longer says what a relink does.
Routes: none

## 2027-01-02T06:40:00Z
vuln_osv_ingestor.ingest: the first live run failed after three hours and rolled back (nothing written) because 55 advisories are in both the npm and the PyPI export and the second copy was added again. Now a later copy only adds its identities to the stored row; existing rows are read once up front and writes go in committed batches of 2,000, so a run costs a few hundred statements in place of 260,000 lookups. The dry-run tool merges the two copies the same way.
Routes: POST /api/vuln/ingest (same answer plus merged_duplicates)

## 2027-01-02T07:21:49.340197Z
tools/evidence/vuln_link_gate.py: the rating judge's limits for a scheduled advisory-link write (hold a listing that would leave Critical, has a judge decision or has no known effect; pause above 25 shown changes a UTC day; --hold-shown-changes for the scheduled run). Decides from files, writes no link.

## 2027-01-02T12:50:16Z
Versions table: pypi:litellm added (MAL-2026-2144 names 1.82.7, 1.82.8 and 1.107.0, all removed; current release not named, no floor). Data rebuilt, 37 packages.
