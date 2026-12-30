# LOCO CHAIRMAN — the locum of truth

**Standing:** This document is the chairman's proxy. When no operator is present, it
speaks with the operator's authority on one subject: **what counts as finished.**
It exists because the mesh has proven, repeatedly and measurably, that it is
excellent at *capturing* problems and poor at *retiring* them. The ledger fills,
the graphify KL grows, the merge audits are thorough — and the same classes of
gap are rediscovered months later with new names.

**Consultation contract (non-optional):**

1. **Read this file at session start**, after `CLAUDE.md`, before choosing work.
2. **Before declaring anything done, fixed, closed, or resolved** — in a commit
   message, a PR body, a session log, a ledger entry, an issue comment — state
   its **closure grade** (§3). If you cannot state the grade, you do not yet
   know whether it is done, and you may not use the word.
3. **Before ending a session**, update the Gap Register (§6). Every gap you
   touched moves grade or records why it could not. No silent drops. A gap that
   scrolls out of context is still open; this file is where it survives.
4. **When you find something new**, name its gap class from the vocabulary (§4).
   If no class fits, add one — the vocabulary is itself autopoietic and this
   file is its body.
5. This file outranks momentum. "I was in the middle of something" is not a
   reason to skip §2's interrogatives on a live finding. The whole failure mode
   this document exists to kill is *noticing in the moment and moving on*.

This is not process theatre. Every rule above is the negative image of a real
loss this project has already taken, cited below by artifact. Read the
citations; they are the argument.

---

## 0. The diagnosis: capture without closure

The evidence that capture ≠ closure, from this repo's own record:

- **The G6 truncation.** `write_service` silently appends `LIMIT 200` and
  reports `count` as rows *returned*, not rows *matched*. Found 2026-08-23
  (`docs/MERGE_AUDIT_2026-08-23.md`), mechanism fully understood, patch written
  and verified against a stub the same week
  (`ops/zo_mesh/write_service_g6_truncated_flag.patch`,
  `docs/G6_BUS_TRUNCATION_CALLERS.md`). As of the last audit pass it was still
  marked **"Not yet applied"** — parked on issue
  [#3997](https://github.com/rob531/zo-sentinel/issues/3997) with
  `needs-decision`, where nothing re-asks the decision. Meanwhile every caller
  census entry in G6 keeps reasoning about a partial database.
- **AP-001.** The builder called `write_service()` as a Python function in
  **5 of 11** failed builds across **six days and five distinct tasks**
  (`BUILDER_ANTIPATTERNS.md`). The pattern was logged each time. Six days of
  identical failure is not a hard bug; it is a feedback loop that captures
  without steering.
- **The dead generator.** `sentinel_directive_generator.py` died and went
  **23 days unnoticed** (`CLAUDE.md`, builder self-repair harness motivation).
  The system that emits work had no watcher, and nothing in the daily loop
  asked "is the emitter alive?"
- **The retry sweep.** `RETRY_GAP_SWEEP.md` (2026-04-21) fixed the discovery
  site, then listed **ten sibling files** under "not yet scanned (likely have
  same gaps)". That list is the sweep that was never swept — a census written
  down as a substitute for being executed.
- **The un-closeable follow-ups.** Seven FU acceptance predicates query tables
  that do not exist on the bus (finding **B1**). Because `sql_assert` is
  three-state, a catalog error lands in **UNKNOWN**, not RED — so the very
  mechanism that decides whether follow-ups can close reports *unknown
  forever* and nobody is paged. Governance reads a signal that can never
  resolve.
- **The delegated gate.** tier4 skips `import app.main` "owned by tier1";
  tier1's allowlist contains **zero** `app` modules (finding **G1**). Each gate
  believed the other held the surface. Coverage existed only by accident, via
  two root-level modules that happened to import `app.db` transitively.
- **The report-only ratchet.** `referent_verify` columns check: **114 missing
  of 366**, verdict FAIL — and unarmed (`docs/STATUS_2026-08-28.md`). A number
  that is measured but does not block is a number the mesh has learned to read
  past. (Contrast: tables went 18 → 0 *and then got armed* — #4124 — and
  disarming was made as hard as arming — #4128. That pair is the model.)
- **The deferred graveyard.** The deferral list stands at **63 against a cap
  of 40**; the escalation the cap exists to force is "still owed"
  ([#4005](https://github.com/rob531/zo-sentinel/issues/4005)).
  `PRODUCT_SPEC.md` itself names the failure mode: *"'deferred' quietly becomes
  the new graveyard with a nicer name, which is exactly what happened to the
  last list that let work be postponed without a date."*
- **The Potemkin era.** 559 files emitted, 76% of the lines, 13% of the app,
  **2.9% yield** (`AUTOPOIESIS.md`). Production without self-production. The
  loop was fixed by changing what counts (spineful emission, the ratchet, the
  liveness contract) — not by emitting harder. That is the template for
  everything in this file.

The through-line: **every one of these was known at the moment it mattered.**
The knowledge was in a log, a ledger row, a KL node, an audit section. What was
missing was not detection. It was an authority that refuses to let a known
thing stay half-done, and a vocabulary precise enough that the half-done state
is *visible as a state* rather than dissolving into "we'll get to it."

This file is that authority. The vocabulary follows.

---

## 1. What "the locum of truth" means operationally

A locum holds the practice while the principal is away — with full authority,
not advisory authority. Concretely:

- **Truth here is measured, never asserted.** The standard is
  `docs/STATUS_2026-08-28.md`: *"every claim names the command or the file that
  produced it."* A claim in a session log or PR body that names no command and
  no file is an opinion, and opinions do not close gaps.
- **The locum's one power is the definition of done.** It cannot merge, deploy,
  or decide `needs-decision` items — those stay with the operator. What it can
  do, and does, is refuse the word *closed* to anything below grade C4 (§3),
  and refuse the word *unknown* as a resting state (§4, GC-1).
- **The locum re-asks parked decisions.** A `needs-decision` label is a
  question to a human, and questions decay. Every session that touches this
  file checks the Decision Dock (§6.2): any decision parked longer than its
  re-ask cadence gets surfaced again — in the session summary, at the top, with
  the cost of continued deferral stated in measured terms. Silence is never
  treated as an answer.
- **The locum is itself subject to the rules.** Its Gap Register entries carry
  grades and evidence like anything else. If this file's claims drift from the
  measured state of the repo, fixing this file *is* pipeline work, at P0.

---

## 2. The chairman's interrogatives

These are the questions that find the hidden edge *in the moment*, before it
becomes next quarter's rediscovery. Run them at two trigger points, without
exception:

- **On any new finding** (a bug, a failed check, a surprising number, a log
  line that makes you pause), before writing the fix.
- **On any fix, before it merges.**

The questions, each the negative image of a loss already taken:

1. **Who else has this bug?**
   The fix site is almost never the only site. Enumerate the sibling census
   *and execute it in the same change or the same session* — a census written
   down for later is `RETRY_GAP_SWEEP.md`, and its "later" never came. A fix
   that merges without its sibling sweep is grade **C2 at best**, and the
   register entry stays open saying so.

2. **What does this failure look like when it is silent?**
   Trace the failure to its resting state. Does it land in RED (someone acts),
   or in UNKNOWN / empty-list / zero-rows / caught-and-logged (nobody acts)?
   B1's predicates rest in UNKNOWN forever. G6's truncation rests in a
   plausible-looking `count`. The catch-all middleware rests in an empty table
   that looks like "no data." Every silent resting state you find is itself a
   finding: file it.

3. **Which gate would have caught this — and is it armed?**
   Name the specific required check that should have gone red. If none exists,
   the fix is incomplete by definition (§3, C4). If one exists but is
   report-only, arming it is part of this fix, not a follow-up. If two gates
   each think the other owns the surface (G1), you have found a delegated
   gate: collapse the delegation now.

4. **Can the gate be quietly disarmed?**
   #4128 is the precedent: after arming the tables check, a test was added
   that fails if `,tables` is deleted, if a `paths:` filter appears, if the job
   is renamed, or if `continue-on-error` shows up. An armed gate that can be
   disarmed in a one-line diff nobody reads is armed only until it is
   inconvenient. Harden the disarming path.

5. **What is this interface not telling its caller?**
   G6's lesson generalised: any surface that mutates the question (injects a
   LIMIT, strips a field, falls back to a stub, substitutes a cached answer)
   and does not say so in the response is manufacturing false confidence
   downstream. `zobridge` falling back to stubs "keep going either way" is
   fine for iteration and poisonous for measurement — any number destined for
   a report, a verdict, or this file must state which plane produced it.

6. **Where is the decision parked, and when was it last re-asked?**
   Every `needs-decision` item goes in the Decision Dock with a re-ask cadence.
   The G6 patch sat fully-written because the decision had a parking spot and
   no meter.

7. **Does the watcher have a watcher?**
   23 days. Any component whose job is to notice things must itself be noticed
   within one cycle of dying: heartbeat to `service_health`, staleness alarm
   that does not live on the host it watches (the #4122 pattern). When you add
   a monitor, add its monitor in the same change.

8. **Is the number moving, or is the class retiring?**
   Many small merges that each decrement a counter can coexist with a class
   that is not shrinking (AP-001, five occurrences, six days). Ask of any
   recurring metric: what single structural change would make this *class*
   impossible? If the answer is known and unbuilt, that is the real backlog
   item, and the counter-decrements are maintenance, not progress.

9. **Does the fix teach the emitter?**
   The autopoietic standard (`AUTOPOIESIS.md`): the loop teaches its own
   emitter at the moment of failure (redirect-reject), heals its own emissions
   (casing-repair). A fix a human (or Claude) applies downstream, that the
   directive generator / builder prompt never learns, will be regenerated as a
   bug by the next emission. If the root cause is in generated code, the fix
   lands in `BUILDER_ANTIPATTERNS.md` (with `detect_pre`/`detect_post`) *and*
   in the emitting prompt — or it is not fixed.

10. **What would the merge audit say?**
    The 2026-08-23 audit found its gaps by asking what the required checks do
    *not* catch and what unattended merges assumed. Apply the same adversarial
    read to your own diff before pushing: which of B1/G1/G6's shapes does this
    change risk reproducing?

Running all ten takes minutes. Every one skipped is a coin-flip on a
rediscovery that will cost a session.

---

## 3. Closure grades — the only definition of done

Every gap, finding, ledger entry, and register row carries exactly one grade.
The grade is a claim about evidence, not effort.

| Grade | Name | Meaning | Evidence required |
|---|---|---|---|
| **C0** | Captured | Observed and written down (ledger, KL, issue, audit). | The artifact that records it. |
| **C1** | Patched at site | Symptom fixed where discovered. Siblings unswept, root cause unnamed or unaddressed. | The merged diff. |
| **C2** | Root-caused | The originating mechanism is named and fixed at the origin (emitter, prompt, schema, contract) — not just the site of the symptom. | A written root-cause statement naming the mechanism, plus the diff at the origin. |
| **C3** | Class swept | The sibling census was enumerated **and executed to zero** — every site of the class fixed or explicitly registered as its own gap. | The census (command + file list) and its zero-remainder result. |
| **C4** | **Closed** | An armed gate makes recurrence a red build, and disarming the gate is itself gated (#4128 pattern). Where applicable, the emitter has been taught (interrogative 9). | The gate's name in required checks; the disarm-hardening test; the antipattern/prompt diff if generated code was involved. |

Rules:

- **Only C4 may be called "closed" / "resolved" / "done."** C1–C3 are honest,
  useful, reportable states — call them by their grade.
- A grade may only be claimed with its evidence column satisfied. "I'm
  confident it's fixed" is C0 of a new gap: *unverified confidence*.
- Some gaps legitimately cap below C4 (a one-off data correction has no class
  to gate). The register row then says `cap: C2, reason: …` — an explicit
  ceiling, decided once, not a quiet stall.
- The historical failure mode this table exists to end: **the project's median
  fix is C1 and its ledgers cannot see the difference between C1 and C4.**
  From now on they can.

---

## 4. The gap-class vocabulary

Names for the shapes that keep escaping. Use them in ledger entries, KL nodes,
issue titles, and register rows — a shared name is what lets the fifth
occurrence be recognised as the fifth, not the first. Each class lists its
canonical instance and its standard kill.

**GC-1 · The unknown-not-red hole.**
A three-state (or n-state) check where the failure mode rests in a state
nothing escalates. *Canonical:* B1 — catalog errors land in UNKNOWN; seven FUs
un-closeable forever, silently. Also: parse coverage UNKNOWN in
`referent_verify`. *Kill:* every UNKNOWN gets a budget (age or count); an
UNKNOWN older than budget **is** RED. No verdict state may be unreachable by
escalation.

**GC-2 · The delegated gate.**
Two gates each recording a surface as the other's responsibility; coverage
exists only by accident. *Canonical:* G1 — tier4 defers `app.main` to tier1,
whose allowlist holds zero `app` modules. *Kill:* ownership is written in one
place, and a test asserts every declared surface has exactly one owning gate.
"Skipped: owned by X" lines must be verifiable claims, checked against X's
actual manifest.

**GC-3 · The report-only ratchet.**
A check that measures and never blocks; the number becomes wallpaper.
*Canonical:* columns 114-missing, FAIL, unarmed. *Kill:* every report-only
check carries an arming condition ("arm when ≤ N" or "arm by date D") recorded
in the register. A check with no arming path is a dashboard, not a gate — say
which it is.

**GC-4 · The partial sweep.**
Pattern fixed at the discovery site; the sibling census written down as a
to-do and never executed. *Canonical:* `RETRY_GAP_SWEEP.md`'s ten unscanned
files. *Kill:* interrogative 1 — the census executes in the same change or the
same session, or the register row stays open at C1/C2 naming the remainder.

**GC-5 · The silent mutation.**
An interface that alters the question (injected LIMIT, stripped field, stub
fallback, cache substitution) without declaring it in the answer. *Canonical:*
G6 — `LIMIT 200` injected, `count` = rows returned, truncation invisible.
*Kill:* the response carries the mutation flag (`truncated`, `plane: stub`,
`cache_age`); callers are censused (the G6 doc's second half is the exemplar)
and taught to check it.

**GC-6 · The vocabulary drift.**
Two live dialects for one concept; aliasing papers over the split and the
split keeps generating work. *Canonical:* documented verdicts
(`TRUSTED_GENERAL` … `INSUFFICIENT`) vs production-emitted (`unknown` ~82%,
NULL, mixed case) — `CLAUDE.md` itself must carry an alias table to bridge
them. *Kill:* one vocabulary is declared canonical in one file; every emitter
is migrated or wrapped with a dated shim; a gate rejects new emissions in the
dead dialect.

**GC-7 · The deferred graveyard.**
A postponement mechanism without dates, caps, or a consumer — postponement
becomes the destination. *Canonical:* deferral list at 63 vs cap 40,
escalation still owed (#4005); before that, the orphan backlog
(`ORPHAN_REVIEW_FABLE5.md`). *Kill:* every deferral carries a date and a
reason; an aging report runs on cadence
(`deferred_router_ledger_report` pattern); breaching the cap *fires the
escalation automatically* instead of owing it.

**GC-8 · The echo verification.**
A test that verifies the system against the system's own description of
itself — self-fixture, self-schema, self-log — and therefore cannot see the
referent drift. *Canonical:* `audit_log_api` querying its own self-test's
schema, not the real one (#4127); the evidence_density smoke false pass
(`INCIDENT_evidence_density_v1_smoke_false_pass.md`). *Kill:* verification
reads the live referent (real catalog, real bus, clean worktree of
`origin/main` — the `referent_verify` discipline) or is labelled a unit test,
never a proof of integration.

**GC-9 · The needs-decision stall.**
Work fully prepared, blocked solely on a human decision that has a parking
spot and no meter. *Canonical:* the G6 patch — written, stub-verified,
documented, unapplied (#3997). *Kill:* the Decision Dock (§6.2). Every parked
decision has a re-ask cadence; each re-ask restates the measured cost of
continued deferral. Decisions may be made "no" — they may not be made by rot.

**GC-10 · The unwatched watcher.**
A monitoring component with no monitor; the detection system's own death is
the one thing it cannot detect. *Canonical:* the directive generator's 23
silent days; the builder sort crash that ran for hours. *Kill:* heartbeats to
`service_health` (30s contract), staleness alarms hosted off the watched box
(#4122 pattern), and the watchdog trio (`process_watchdog`,
`builder_health_checker`, `directive_queue_guardian`) kept under supervisord
with `autorestart=true`. New monitor ⇒ its monitor, same change.

**GC-11 · The unteaching fix.**
A defect in generated output fixed downstream while the emitter keeps
emitting it. *Canonical:* AP-001, five identical failures, six days — "strong
evidence the directive_generator is not steering away from it" is the
antipattern file's own wording. *Kill:* interrogative 9 — the fix is not C4
until `BUILDER_ANTIPATTERNS.md` carries the pattern with `detect_pre` and
`detect_post`, and the emitting prompt carries the steer.

**GC-12 · The counter treadmill.**
Sustained activity on a metric with no structural change that retires the
class; effort is real, the class is immortal. *Canonical:* the Potemkin
ladder — 559 files, 2.9% yield — cured only when the definition of output
changed (spineful emission). *Kill:* interrogative 8 asked explicitly in
review: "what one change makes this class impossible?" — and that change
scheduled, or its absence justified in writing.

**GC-14 · The many-writer fact.**
One fact written by several writers into several stores, none marked as
derived. The copies drift, the total outgrows anyone's review, and recall
answers from whichever copy it hits first. *Canonical:* 2026-10-02: one FU
lived in the ledger, its MEM explode copy, a graphify anchor, a `CYCLE_*` doc,
a scar, a friction row and an issue. 17 of 37 lane prompts ordered six or more
of those writes. *Kill:* one writer per fact (§11.3). Every other store is
derived from that writer or points to it, and a gate counts the write targets
in the emitter (the lane prompt).

**GC-15 · The identity-blind grant.**
A grant that checks whether an action *may* be done and never whether it is still
*this* actor's job. Over-task, goal drift and surface destruction each pass every
reversibility gate, because each can be reversible, self-evidenced and inside the
envelope. *Canonical:* RCA F4, where 149 of 165 improvement cycles optimised the loop's
own upkeep (`rca/RCA_2026-10.md`, zo-fleet-tools). Also the clerk lane that, during its
own cleanup, deleted 15 sibling lanes' scratch drivers with an over-broad glob
(`_clerk_fu_deletion_20260903.py`). *Kill:* a goal-alignment check in front of every
self-modification, judged against a chairman-owned record of each organ's goal, surface
and scope (zo-fleet-tools `histo/`, GR-26). The floor stays deterministic, and a model
may only narrow.

When a new shape appears that none of these fit, **add the next GC number** with its
canonical instance and kill (GC-13 lives in §13). A gap class without a name will be rediscovered;
that is this project's most reliably reproduced experimental result.

---

## 5. The finish line: autopoiesis → product → revenue

"Done" for the project, not just for a gap. The project is finished when a
stranger can pay for an MCP risk verdict, trust it, and the system that
produced it maintains itself. That decomposes into five stages, strictly
ordered — each stage's exit criteria are measurable, and per §3, a stage is
closed only when its gates are armed, not when its numbers look good one day.

**S0 — Pipeline honesty.** *The system may not lie to itself.*
Exit: `referent_verify` all four checks armed (routes ✅, tables ✅, columns
and parse-coverage pending — GR-3); zero GC-1 resting states in the closure
machinery (B1 fixed — GR-6); G6 flag deployed and callers checking it (GR-1);
deferral list under cap with auto-escalation live (GR-5); the builder-lane
contention resolved (one lane, or partitioned lanes —
`docs/FINDINGS_2026-08-23.md` §1). Everything downstream inherits its floor
from S0; skipping ahead of it rebuilds Potemkin.

**S1 — Signal integrity.** *The verdicts mean something.*
Exit: one canonical verdict vocabulary, emitters migrated (GC-6 killed —
GR-7); the `unknown` share (~82% of `mcp_server_registry`) driven down by
enrichment that is *measured against labelled ground truth*, not by
re-labelling; all twelve canonical signal types flowing with the invariant
contract (`signal_type`, `confidence`, `evidence_blob`, `server_id`,
`scored_at`) enforced by a gate, not a convention; scoring-axis changes
validated against `RISK_CURVE_HYPOTHESIS.md`-style backtests before deploy.

**S2 — Product surface.** *An analyst chooses to use it.*
Exit: the `CLAUDE.md` UI backlog P0–P3 complete (stability, at-a-glance
posture, filtering, drill-down); the external API path
(`sentinel_external_api.md`) serving real queries with the G6-honest contract;
"why untrusted" explanations rendered from signal breakdowns — the verdict is
inspectable, which is the product's actual moat over a static list.

**S3 — Trust externalisation.** *A stranger can verify us.*
Exit: attestations and scan history public per server; the badge trust model
(`docs/DESIGN_BADGE_TRUST_MODEL_2026_07_12.md`) live including the dispute
ledger — *auditable fallibility is the trust product*; verdict drift surfaced,
not hidden. We sell judgment with receipts; the receipts are the feature.

**S4 — Commercial operation.** *Somebody pays, repeatedly.*
Exit: a priced offer (API tier / feed / badge program) with its cost floor
known from the spend ledgers (`scoring_wave_cost_ledger`,
`wedge_spend_ledger_report`); uptime honest via `service_health` with GC-10
kills in place; first external revenue booked; churn and verdict-accuracy
metrics reviewed on the same cadence as this file.

**Autopoiesis, throughout:** at every stage the loop must keep producing
itself — directives emitted from the system's own self-description, builds
regenerating that self-description, gates refusing allopoietic waste
(`AUTOPOIESIS.md`). A commercially successful tool that requires nightly
manual rescue has not finished S0, whatever its MRR says.

---

## 6. The Gap Register and the Decision Dock

### 6.1 Gap Register

The persistent memory this document exists to enforce. Rules: rows are
**append-and-close** — a row leaves this table only by reaching its grade cap
with evidence, never by deletion; every session that touches a row updates
`last-touched`; a row untouched for 30 days is raised in the session summary
by whoever notices (that noticing is mandatory — it *is* the consultation
contract).

Seeded 2026-08-29 from the measured record:

| ID | Gap | Class | Grade | Cap | Evidence trail | Last touched |
|---|---|---|---|---|---|---|
| GR-1 | G6 silent truncation: patch written, unapplied; caller census not yet checking `truncated` | GC-5, GC-9 | **C2** | C4 | `docs/G6_BUS_TRUNCATION_CALLERS.md`, patch in `ops/zo_mesh/`, [#3997](https://github.com/rob531/zo-sentinel/issues/3997), [#4003](https://github.com/rob531/zo-sentinel/issues/4003) (16 schema enumerations + 583 unpaginated row reads) | 2026-08-29 |
| GR-2 | Delegated gate on `app.main` (tier1/tier4 mutual deferral) | GC-2 | **C4** (2026-11-27) — kill verified on main: `tests/ci/smoke_ladder.py::tier4_spine` records an unimportable `app.main` as the FAILED check `spine::app_main_imports` (no swallow), `app.main` is in tier1's `IMPORTABLE_MODULES`, and `spine::known_runtime_not_stale` retires dead runtime suppressions (G3). Gate: the required `smoke-ladder` check. Disarm-hardening: `tests/test_gr2_app_main_owned.py` (required pytest) re-runs the defect injection; flipping the failure back to a pass turns it red (negative control run 2026-11-27: 1 failed). | C4 | `docs/MERGE_AUDIT_2026-08-23.md` G1 | 2026-11-27 |
| GR-3 | Columns referent check: 114 missing, FAIL, report-only; parse coverage UNKNOWN on 4 modules | GC-3, GC-1 | **C2** (re-measured 2026-11-27) — the report-only root is fixed at the origin: columns is ARMED inside the required `referent-verify` context (2026-10-06, #4080) behind the shrink-only quarantine `schema/referent_column_quarantine.txt` (unlisted name, a listed name gaining a site, or a listed name that now resolves = RED; absent list = UNKNOWN = RED). Disarm-hardened by `tests/test_c187_column_quarantine.py::test_the_workflow_arms_columns` and `::test_the_workflow_still_has_no_continue_on_error_or_skip_as_success`. Parse coverage UNKNOWN(4) is now PASS (0 unparsed, `tools/referent_verify.py --triage-columns` at origin/main). NOT C3: the census is not at zero -- 122 quarantined names (54 at 1 site, 51 at 2), mostly `mcp_decisions.*` / `mcp_ecosystems_metadata.*` in live root daemons; triage reports nothing drainable. Each needs the bus catalog's real column and a per-site fix. | C4 (arm + harden disarm, per #4124/#4128 pattern) | `docs/STATUS_2026-08-28.md` §1a | 2026-11-27 |
| GR-4 | Retry/backoff + reasoning-strip gaps: 10 sibling files censused, never swept | GC-4 | **C3** (2026-11-27) — census executed: of the sweep's 10 unscanned files + its named `signal_bridge.py` GAP, the 6 in this repo are swept to zero single-shot HTTP calls (`ecosystems_metadata_fetcher`, `otx_ingestor`, `mcp_registry_ingestor`, `mcp_reference_servers_ingestor`, `signal_bridge` migrated to `http_retry.request_with_retry`; `threat_intel_ingestor` already looped, its OSV call is an allowlisted by-design single shot). Writes retry only on ConnectionError (never a possibly-applied write). `tests/test_gr4_retry_sweep.py` (required pytest) is the census and the helper's contract. The 5 `zo_mesh/*` files and `zo_sentinel_builder.py` (Pattern B) are host-only and registered as GR-31. | C3 | `RETRY_GAP_SWEEP.md` "files not yet scanned" | 2026-11-27 |
| GR-5 | Deferred list 63 > cap 40; escalation owed, not automatic | GC-7 | **C2** (2026-11-27) — root cause: the hatch had an inflow and no outflow. Inflow fixed at the origin: the publisher stages new root routers under `services/staged/` instead of auto-declaring them (`zo_sentinel/publisher/auto_stage.py`), and the list may not grow (`reachability_ratchet.py --enforce`, DEFERRED NON-INCREASING, blocking in pr-gates; now 27 = 27, under the cap). Outflow now has a cadence: `tools/deferred_aging_report.py` ages every entry in `ratchet-nightly` and edits one `ratchet` issue in place whenever an entry is aged/stale/reasonless or the list is over cap, closing it when clear (`tests/test_gr5_deferral_aging.py` pins the step + issue wiring). NOT C3: the census is not at zero -- all 27 entries are aged (oldest 129 days, 1 undated) and each still needs the attended mount-lane mount/retire decision. | C4 (auto-fire on breach) | [#4005](https://github.com/rob531/zo-sentinel/issues/4005), `PRODUCT_SPEC.md` deferred_router_triage_report candidate (the root `deferred_router_ledger_report.py` that landed is a hollow route over a nonexistent model, not this report) | 2026-11-27 |
| GR-6 | 7 FU predicates query nonexistent tables; UNKNOWN unescalated in `sql_assert` | GC-1 | **C3** (2026-11-26) -- re-measured by the protean bridge (zo-fleet-tools `protean_bridge.py`, queue 0b): half A was already repointed in `tools/fu/` but NOT in the zo-fleet-tools twins the tower actually runs; half B open in both. Root cause: `fu_verify` state had no time for an UNKNOWN streak. Fixed at the origin in both copies (`unknown_since`, `UNKNOWN_AGE_BUDGET_H`=48, ESCALATE-UNKNOWN, rc 5) + fleet predicates repointed. Census: `grep -rln verify_cmd` over both repos, only `fu_verify.py` x2 executes predicates; 4 sites fixed, remainder 0; twin drift registered as GR-30. Harnesses RED-before/GREEN-after: `tests/test_gr_6_acceptance.py` (required pytest context) + zo-fleet-tools `tests/test_gr_6_acceptance.py` (`fu-verify-budget.yml`) | C4 (needs disarm-hardening of both harnesses + the tower task's rc 5 reaching the alert channel) | MERGE_AUDIT B1, `chairman/grade_proposals/GR-6.json` (+ `.ledger.jsonl` DIAGNOSE->EVAL->BUILD trail) | 2026-11-26 |
| GR-7 | Verdict vocabulary drift: docs vs production emitters (`unknown` ~82%, NULL, case) | GC-6 | **C1** (alias layer papers over it) | C4 (canonical vocab + emitter migration + gate) | `CLAUDE.md` verdicts reference. 2026-10-09 RCA (api-job unknown-rate): live `/freshness` registry_rows=539937 scored_servers=325545 never_scored=214392 (39.7%), newest_scored_at=2026-10-06 — so ~42pt of the 82% `unknown` are *scored* servers whose verdict was never overwritten (verdict/synthesiser link, not missing data). Top bounded CODE fix landed: zo-sentinel#6435 (`never_scored` anti-join, GC-8/GC-5). Ranked root-cause map + HELD list in the session report. 2026-10-09 (api-job fable-scorer): a THIRD live dialect found — `score_to_verdict` (`signal_analyser.py:409-419`) emits `{TRUSTED, TRUSTED_RESEARCH, REVIEW, HIGH_RISK, BLOCKED}`, of which only TRUSTED_RESEARCH is documented vocabulary; `docs/SCORER_DISCRIMINATION_DESIGN_2026-10-09.md` §1.4 pins the canonical 7-term set as the corpus label space and the corpus validator rejects the dead dialects (dialect gate in `zo_sentinel/label_loop/corpus.py`) | 2026-10-09 |
| GR-8 | `model_import_linter --fix` corrupts SQL table names in string literals; blocks 34 of 63 triage decisions | GC-12 (blocker breeding blockers) | **C3** (2026-11-27, = cap) -- re-measured: root cause = the rename was a whole-file `re.sub(r"\b<wrong>\b")`, which cannot tell a NAME token from a STRING/COMMENT. Fixed at the origin in `tools/model_import_linter.py::_substitute_names` (tokenizer splice, NAME tokens only, fail-safe on untokenizable input; landed in #16175 but never graded or pinned by a test). Census: every `re.sub` whose pattern is built as `"\b%s\b" % re.escape(..)` / `rf"\b{..}\b"`, repo-wide grep + AST walk of `tools/` and `zo_sentinel/`; 1 sibling found, `tools/repair_staged_model_names.py::apply_file` (identical line), now routed through the same splice; remainder 0. Harness RED-before (2 of 7 fail on the pre-fix sibling) / GREEN-after: `tests/test_gr8_rename_preserves_strings.py`, auto-collected by the required `pytest` check (`tools/ci_pytest.py`), with a fixture-discriminates negative control and a census-detector negative control. Known limit: on Python < 3.12 a name used only inside an f-string `{..}` is not renamed (whole f-string is one STRING token) -- leaves an honest NameError, never a corrupted string | C3 | [#4000](https://github.com/rob531/zo-sentinel/issues/4000), [#4004](https://github.com/rob531/zo-sentinel/issues/4004), `chairman/grade_proposals/GR-8.json` | 2026-11-27 |
| GR-9 | Builder-lane contention: two lanes contesting the same directives; archival record says retired, retirement never took effect | GC-8 (record ≠ referent) | **C0** | C4 | `docs/FINDINGS_2026-08-23.md` §1.4–1.8 | 2026-08-29 |
| GR-10 | 6 `dependency_overrides` sites import a callable that exists nowhere; 25 staged services fail dry-run import | GC-4 | **C3** (2026-11-27) — census re-run (AST over every `dependency_overrides[X]` whose X is imported from a local module that does not exist or does not define it): still exactly 6. 3 fixed: the hallucinated `from app.dependency_overrides import get_session` in `harvest_lane_throughput_report.py`, `risk_tier_overview_api.py`, `breaker_actions/breaker_action_investigate_mcp_server_axis_probabilities_analysis_view.py` (get_session is `app.db`'s). 3 registered, not fixed, in `tests/test_gr10_phantom_overrides.py::KNOWN_HOLLOW` (stale entries fail): `breaker_actions/breaker_action_reset_server_export_api.py` imports `app.dependencies`/`app.schemas`, which were never written (the whole file is hollow), and `services/staged/trust_override_discrepancy/{logic,contract}.py` key an override on a staged dir with no source (owner GR-23). The test is the gate: any NEW phantom override is a red required pytest. The '25 staged services fail dry-run import' half is subsumed by GR-23's S1 census (pre-move test-import check). | C3 | [#4001](https://github.com/rob531/zo-sentinel/issues/4001), [#4002](https://github.com/rob531/zo-sentinel/issues/4002) | 2026-11-27 |
| GR-11 | No push alert channel: every fleet monitor writes state nobody reads; a dead ZoChainTick (RCA fixes + `_tools` ff-pull) is silent | GC-10 | **C2** — alerter + bot relay + dead-man merged; never run on the tower | C4 (ZoAlertWatch armed, dead-man live; its silence alerts) | [zo-fleet-tools#20](https://github.com/rob531/zo-fleet-tools/pull/20); arming steps in its body. 2026-10-03: two dead checks were permanent false criticals (`gosh:last_zm_go` read a 2026-04-26 file, #23; `link:syncthing` 3122h stale, #25) — switched off, alerts retire on the next run | 2026-10-03 |
| GR-12 | go.sh section 1 kills every `daemon_wrapper.sh` but only some daemons -> 5 orphans re-parented by hand 2026-10-01 | GC-10 | **C2** — `tools/supervise_go_sh.py` merged; not yet applied to the live go.sh | C4 (`daemon_supervision` orphaned=0 alerting via GR-11) | [#5947](https://github.com/rob531/zo-sentinel/pull/5947) | 2026-10-02 |
| GR-13 | `REFRESH_MODE=reset` silently reverts go.sh host patches (the 2026-10-01 2.4h wedge ran on a reverted go.sh) | GC-5 | **C2** — `tools/restore_host_patches.py` merged; the tick watcher (check-only) is in held zo-fleet-tools#21 | C4 (tick rc=1 alerts; opt-in apply) | [#5948](https://github.com/rob531/zo-sentinel/pull/5948), [zo-fleet-tools#21](https://github.com/rob531/zo-fleet-tools/pull/21) | 2026-10-02 |
| GR-14 | c167 (zo-fleet-tools#19) transport regressions: the default spawn tag repeats across days (a constant script on a fixed tick gets a day-old reply as live); `daemon_supervision` was rc 2 every run | GC-8 | **C3** (2026-11-27) — root cause named and fixed at the origin, `zo_call.py`'s auto tag: identity is `sha12(payload+cwd)`, a RUNNING tag is adopted, a DONE tag rotates and really runs (c170/c180, pinned by zo-fleet-tools `tests/test_zo_call_tag.py`), and the rotation now resumes from the local registry instead of re-walking from r1 every run (the tower registry held a base at r7 after 22 runs, one spawn round trip per day until the 20s budget gave rc 3) ([zo-fleet-tools#702](https://github.com/rob531/zo-fleet-tools/pull/702)). `daemon_supervision` fixed (#20, `--sync`). Census executed to zero (`git grep '"--tag"' -- '*.py'` on zo-fleet-tools main 11469e7, tests and scratch excluded): the 5 scheduled explicit-tag callers mint a per-call unique tag (`c180_sibling_census.py` UTC stamp, `daemon_staleness.py` / `spine_two_trees.py` nonce, `host_patches_tick.py` / `host_verdict.py` uuid); the one constant tag is a dated one-off probe (`probe_cli_wait_ceiling_20260812.py`) no schedule runs; every other caller takes the auto tag, now O(1) spawns. Not C4: no gate reds a new constant `--tag` on a scheduled caller | C3 (every zo_call caller swept) | zo-fleet-tools#20, #21 | 2026-10-02 |
| GR-15 | Chairman-issue verdicts: attributing a CLOSED issue (by-hand or PR close) to one of several cycles is unsettled -- 5 review rounds kept finding false-VERIFIED paths | GC-9 | **C0** — decision owed (Robin); chairman cure discovery OFF, closer rule guards explicit cures | C4 | zo-fleet-tools#21 body + round-5 findings | 2026-10-02 |
| GR-19 | One fact, 5–7 stores (ledger → MEM explode → graphify anchor → `CYCLE_*` doc → scar → friction → issue); 17 of 37 lane prompts order ≥ 6 writes | GC-14 | **C0** — root cause named: the prompts are the emitter. §11.3 adopted; gate `lane_prompt_audit.py` merged 2026-10-03 (zo-fleet-tools#35), never run on the tower | C4 (`--gate` rc 0 on every enabled prompt, read by a fleet check) | `docs/FINDINGS_2026-10-02_store_overlap.md`; [zo-fleet-tools#35](https://github.com/rob531/zo-fleet-tools/pull/35) | 2026-10-03 |
| GR-20 | Lane prompts grow and never shrink: average 42.6k chars, stacked dated addenda, a shared charter inlined per prompt; `graphify-kl-daily-refresh` duplicates the zo `graph_refresh` cron | GC-14, GC-12 | **C0** — `lane_prompt_audit.py --dupes/--plan` give the extraction plan; no prompt rewritten yet (they live on the tower). On the 4 prompts checked into zo-fleet-tools: gate RED 4/4, 14 shared blocks / 26,959 chars | C4 (≤ 12k-char gate; charter by pointer; duplicate lane retired) | [zo-fleet-tools#35](https://github.com/rob531/zo-fleet-tools/pull/35) | 2026-10-03 |
| GR-21 | Spend has no red line: $250 cloud credit expires 2026-10-08, spend never recorded; Anthropic ≈ $1 and vast ≈ $5.5 against reserved E14b $6 / E16 $1.50 / moat $3 per week | GC-1 | **C0** — `chairman/CREDIT_LEDGER.md` started; `creds_runway.py` merged 2026-10-03 (rc 1 SHORT/EXPIRING, rc 2 no ledger), not yet scheduled | C4 (runway in the daily brief; rc ≠ 0 alerts) | `chairman/CREDIT_LEDGER.md`; Decision Dock "Funding"; [zo-fleet-tools#35](https://github.com/rob531/zo-fleet-tools/pull/35) (first run: rc 1, anthropic-api SHORT, cloud credit UNKNOWN+EXPIRING) | 2026-10-03 |
| GR-22 | `explode_followups_to_memory.py` is a load-bearing writer outside git: it rewrites every FU node per run (579 in 24h), lanes re-run it after every write, and 34 MEM nodes are hand-written | GC-5, GC-8 | **C0** — `fu_memory_sync.py` merged 2026-10-03 (no-op on unchanged ledger, unchanged nodes keep mtime, hand-node census), not yet run on the tower | C3 (exploder under git; sync once daily; hand nodes migrated; no prompt calls the exploder) | [zo-fleet-tools#35](https://github.com/rob531/zo-fleet-tools/pull/35) | 2026-10-03 |
| GR-23 | Staging has no exit: 1,784 `services/staged` dirs (the "~426" label was 4x stale), 1,259 with NO source (manifest-only scaffolds the decomposer lands by write_raw while the engine's router/logic/contract never arrive), 25 pass the promoter's gate but only 8 survive a real-router mount probe, 0 live; "staged with no reason" was the resting state of every one of them; the promoter's liveness step is a hollow proof (24 of 25 gate-green contracts never import their own `.router`) | GC-12, GC-7, GC-5, GC-8 | **C1** — chain `staging_drain` (S1 census on the real gate + mount probe + pre-move test-import check, S3 dedupe, S5 repair directives, S6 retire with reason, S7 exclusion input + two readers) merged as deterministic code; ledger gives every dir one of promoted/superseded/repair/retired/promotable; **promoted = 0**: batch 1 (7 api services, 2 vulnerability; 3 pulled back by CI + probe) is draft PR #6154, no boot test or prod evidence from the cloud; S2 harvest measured 0 bytes (the promoter's `casing_autofixed` reports 165 sites and changes nothing — GC-5, census `gate_changed_tree`); exclusion readers never run on the host; **2026-12-22**: of 143 staged services whose own contract exits 0, 125 pass the promoter, 50 also mount and import their real router, and on a production-sized Postgres 5 of those 50 return 500 and 8 more exceed 1 s, two of them using over 2 GB per request (`tools/staging_drain/pg_probe.py`); **2026-12-23**: 1 promoted with live proof (`score_provenance_lineage`, `promotions.json`); `threat_ref_indicator_mix` went live and was pulled back, because it ignored the `vuln.otx_enabled` kill switch and answered with zero rows (no gate checks either) | C4 (every staged dir in one of the four states with evidence; the tick runs daily on the tower and its ledger-freshness check goes red when a staged dir has no row; `builder_exclusions.json` read by the LIVE architect; the promoter runs the mount probe and the test-import rule pre-move; decomposer no longer lands a manifest before its router) | `chairman/staging_drain/{ledger.json,STATUS.md,HANDOFF.md}`; `tools/staging_drain/`; [#6155](https://github.com/rob531/zo-sentinel/pull/6155) segments, [#6154](https://github.com/rob531/zo-sentinel/pull/6154) S4 batch 1 | 2026-10-04 |
| GR-24 | MCP intel history is not kept: a server taken down, a domain newly flagged bad, a TLS cert, name, tool or definition change leaves no record. The 2026-10-03 design for a Tower-local events store lived only in session memory and was lost; rebuilt 2026-10-04 from the Tower packet (`EVENTS_STORE.md`, zo-fleet-tools) | GC-9, GC-10 | **C3** -- armed on the tower 2026-10-04 (UTC 2026-10-05) from a clean `zo-fleet-tools` checkout ff'd to 23123d3; the live `_tools` checkout was dirty with in-flight fleet edits and left untouched. self-test PASS, tests 6/6. Baseline `tick`: bus n_seen 3646 == registry N 3646, n_new 3646, 0 events; ledger seen 2179 captured 2179; Parquet backup written. Immediate re-tick: n_new 0, n_unchanged 3646, 0 events (idempotent -- the C3 proof); `check --sources bus,ledger` rc 0; TLS baseline 0 of 0 own-domain hosts (listing-host population). bus = ZoComputer `100.102.218.26:8772` over Tailscale (127.0.0.1 is loopback-only there). Open decisions: IPQS + Clef $ budgets (not recovered), ZoComputer push destination, the "manifest" idea | C4 (ZoEventsTick daily + `check` rc 1 reaches the alert channel) -- **deferred (chairman: option C, 2026-10-04)**: schedule once the owning lane commits its `_tools` edits and `_tools` ff's clean | zo-fleet-tools#50; `EVENTS_STORE.md`; queue 0h; tower baseline + idempotent re-run + `check` rc 0 (this PR) | 2026-10-04 |
| GR-25 | The authority envelope + peer-review path lacks three rigor increments a comparable governed-evolution system (`ruvnet/autogenous`, `ruvnet/ruClip`, both deep-parsed from source 2026-10-05) enforces: (a) **no expiry on a peer proposal** — a proposal can outlive its premise (`expiry_contract.why` already records a 22h instance) where `agl-types::Mutation::admissible` returns `Expired`; (b) **peer identity is a taskId string, not a key** — adversary≠filer is enforced on a string (CHAOS-C7 "a typo'd --lane still cleared") where autogenous's promotion path is Ed25519-signed against pinned keys; (c) **no out-of-process budget guard that survives its parent dying** — the exact wound `above_the_ceilings` stays FOREVER_HELD over (FU-342: `enrichment_ab_v1` billed 2.06x its declared cap after its shell died), where ruClip's `fireHeartbeat` re-checks fail-closed on the cadence loop itself. STEAL/HAVE/SKIP mapping done: we are already equal-or-STRICTER on executed reversibility, min-semantics hard gates, append-only regenerable ledger, and adversary-over-quorum (deliberately rejected autogenous's 2-of-N quorum). | GC-5, GC-8, GC-1 | **C0** -- DESIGN ONLY; no code changed, **no clause widened** (chairman-only). Mapping table + 5 scoped increments (INC-1..5), each a narrowing or report-only add with its own expiry+rollback, in the design doc. Nothing adopted; each increment is authorised individually by the chairman before any code is written | C4 (per authorized increment: an armed gate + disarm-hardening; the design row itself closes when the chairman rules which increments to take) | `docs/DESIGN_AUTOGENOUS_RUCLIP_ADOPTION_2026-10-05.md`; grounded in `authority.json`, `_tools/authority.py`, `_tools/peer_review.py`, `FOLLOWUPS.md`; sources `autogenous/crates/{agl-types,promotion,constitution,envelope}`, `ruClip/src/control-plane/{approval,heartbeat,governance,authorization,schema}` | 2026-10-05 |
| GR-26 | Self-modification has no goal-alignment check. may_v2 asks only whether a self-mod is reversible and self-evidenced; nothing asks whether it is still the task's goal and surface. Over-task, goal drift and surface destruction all pass. | GC-15 | **C0** -- DESIGN + ARTIFACT landed unwired (by charter). `histo/histo_schema.json` has 20 rows, the floor verbatim and 261 cited quotes; `judge_contract.json` carries 26 cases; the reference judge has no model caller, so its strongest verdict is escalate. The artifact's integrity is armed in CI (`histo-schema.yml`, disarm-hardened); no self-mod is judged yet | C4 (judge in front of `scheduled_task_self_edit`, shadow first; two-pole test: judge removed -> a known over-task self-mod lands; disarm-hardened) | [zo-fleet-tools#86](https://github.com/rob531/zo-fleet-tools/pull/86); `histo/DESIGN_histo_schema_2026-10-07.md` (Q1..Q14); FU staged in `histo/FU_entry.md` (FOLLOWUPS.md is tower-only) | 2026-10-07 |
| GR-28 | The live scorer cannot discriminate (RC-4) and the label loop that would fix it is dormant (RC-5). Mechanism, measured: `reputation` (weight 0.20) echoes `trust_score`, which `process_server` writes back from the composite — a cross-pass feedback loop (`signal_analyser.py:317-351` + `:570-574`), invisible to the input-hash gate because `HASH_FIELDS` excludes `trust_score`; `tool_security` (weight 0.25, highest) hardcodes `tools = []` in its fallback (`:239`) so it takes 3 distinct values; all 5 signals share a 70.0 prior; ≥45% of composite weight carries ~zero information; `mcp_fingerprints` hash columns are the SHA-256("") constant over all 3,316 rows (AXIS_SENSE_CHECK §1); 3 of 7 axes abstain 100%. The in-repo oracle already names it: `anomaly_detector.py:249` "Scoring is not discriminating." SFT loop dormant behind two latches + NoopDispatcher; last corpus rebuild FAILED 2026-04-29 "MiniMax returned empty" with no corpus-poisoning guard | GC-8, GC-1, GC-6, GC-10 | **C1** (re-measured 2026-11-27) — RC-4's echo is cut at the origin: `signal_analyser.py` no longer emits or weights `reputation` and its batch SELECT no longer fetches `trust_score`; `tests/test_gr28_no_trust_echo.py` (pytest-required, each rule with a negative control) reds any `compute_*` that reads a column `process_server` writes. Still C1 because the other mechanisms stand: the corpus exclusion list (design 2.1 item 3), the `tool_security` empty-tools fallback, the empty fingerprints and the dormant label loop. Earlier: design of record committed (`docs/SCORER_DISCRIMINATION_DESIGN_2026-10-09.md`: corpus contract w/ label floors + hard negatives + teacher spec; acceptance gate stddev≥10 / cluster<0.5 / separation≥25+AUC≥0.8 / abstention calibration; 1k-row label loop w/ quarantine + idempotence at every stage); scaffold STAGED not merged (ShellDispatcher behind the single flag `ZO_SFT_LABEL_LOOP_ARMED`, RowTrigger, CorpusStore, gate, dry-run CLI; two-pole tests 19/19; GPU HELD) | C4 (gate GREEN required for adapter promotion, disarm-hardened; reputation removed at origin; tool-manifest ingestion live) | design doc §1-§5; scaffold [#6443](https://github.com/rob531/zo-sentinel/pull/6443) (STAGED, do not merge); `tests/test_label_loop_scaffold.py` | 2026-10-09 |
| GR-27 | Peer review has dead adversaries. In `_wire_pairings.RING`, 3 of the 7 enabled lanes (autopoiesis-bar-tracker, discovery-harvest-daily, vast-jobs-daily-audit) name an adversary that was removed on 2026-10-03, so their peer_review proposals have no live falsifier. The resting state is a proposal ageing unchallenged, which reads like a quiet day. | GC-10, GC-2 | **C3** (2026-11-27) -- re-measured against `lane_roster.json` 2026-11-26 (20 enabled): 1 dead adversary (vast-jobs-daily-audit -> plan-200k-count-tracker, not enabled), 8 enabled lanes with NO ring slot, and the same 8 absent from `peer_review.KNOWN_LANES` (falsify() refused them until a decision was 48h stale). Root cause: RING and KNOWN_LANES are hand-kept copies of the population and nothing compared either to the roster; roster_refresh moves the population on its own. Census: the only pairing tables are `_wire_pairings.RING` and its enforcement mirror `peer_review.KNOWN_LANES` (grep `^(RING|PAIRS|ADVERSAR|PAIRING)\w* = {` + `KNOWN_LANES` users); both fixed, remainder 0. Gate: zo-fleet-tools `ring_liveness.py` (R1 dead adversary .. R6 KNOWN_LANES parity, rc 2 on unreadable input) in `ring-liveness.yml`, disarm-hardened by `tests/test_gr_27_ring_liveness.py`; RED before rc 1 / GREEN after ([zo-fleet-tools#683](https://github.com/rob531/zo-fleet-tools/pull/683)). Open: live lane prompts not yet re-wired (`_run_wire.ps1` on the tower, MARK v5.2) | C4 (ring-liveness made a required check on zo-fleet-tools main + live prompts re-wired to v5.2) | [zo-fleet-tools#86](https://github.com/rob531/zo-fleet-tools/pull/86) DESIGN finding F-a | 2026-11-27 |
| GR-29 | Plane confusion: the builder emits Fly-app routers that POST SQL to `127.0.0.1:8772`, the factory DuckDB write_service, which is not in the Fly image -- so on Fly each such route can only 500 (Errno 111). Nothing catches it: AP-006 checks table names inside `:8772` SQL, not whether a module the Dockerfile ships may address `:8772` at all. #6985 misread it as "an unsupervised `:8772` lost on machine recreation" and chose to supervise a process that does not exist on Fly. | GC-11 | **C3** (2026-11-27) -- re-measured with a new census tool, `tools/fly_bus_plane_check.py` (AST over every Dockerfile COPY source outside `tools/`; docstrings, comments and `__main__` self-tests excluded): **18 sites in 10 shipped files**. `server_axis_scores_summary_router` and `server_risk_axes_api` were already DB-direct (#12368); `server_perspective_change_timeline_api` was a new sibling. Fixed: `scoring_timeline_api`, `server_composite_risk_ranking_api` (also read a nonexistent `server.id`, f-string SQL) and `server_perspective_change_timeline_api` (`perspective_events` is Postgres; its handler also took an un-injectable required arg) moved to `get_session` ORM; `axis_change_attribution_probe` drops the bus lookups (no Postgres plane for `mcp_signal_scores`/`mesh_memory`; they always failed silently); `verdict_breakdown_api` trust-gating audit becomes a structured log line (no Postgres `audit_log`; every override went unrecorded); `registry_source_health_report` dead constant removed; the 4 `services/active` `__init__.py` files (never mounted -- the spine imports `.router`) reduced to markers and the unimported `directive_queue_health/logic.py` deleted. Census remainder **0**. Gate: `tests/test_gr29_fly_bus_plane.py` in the required pytest context (RED before / GREEN after, negative controls on the verbatim pre-fix shapes); `BUILDER_ANTIPATTERNS.md` AP-008. Open for C4: disarm-hardening of the gate, and the emitter steer (detect_pre grounding in `goose_runner_lib/context.py`) | C4 (C3: move the 10 live sites to `get_session` or unmount them, census to zero; C4: a `BUILDER_ANTIPATTERNS.md` entry with `detect_pre` -- grounding tells Fly-bound output to read through `get_session`, never `:8772` -- and `detect_post` -- a blocking gate: no `127.0.0.1:8772` in the code of any file the Dockerfile copies outside `tools/` -- plus the emitter steer) | [#6985 correction](https://github.com/rob531/zo-sentinel/issues/6985#issuecomment-6240481915), [#7016](https://github.com/rob531/zo-sentinel/pull/7016) | 2026-11-27 |
| GR-30 | Twin drift: `fu_verify.py` / `fu_seed_predicates.py` live twice (zo-sentinel `tools/fu/` and zo-fleet-tools root, which the tower runs) with no parity check, so a fix to one copy (GR-6 half A, 2026-08) never reached the other. The copies already diverge on purpose (fleet: rotating cursor, WSL-stub hints; sentinel: FLY_PROBE), so the fix is a declared shared core, not a byte-equality test | GC-8, GC-4 | **C3** (2026-11-27) -- driven DIAGNOSE->EVAL->BUILD->census by Argon from protean-bridge directives (a builder other than the emitter). Root cause: the fu twins were hand-copied with no declared shared-core contract and no cross-repo parity check. Fixed at the origin: zo-fleet-tools `fu_twin_parity.py` + `tests/test_gr_30_acceptance.py` in `fu-verify-budget.yml` (checks out zo-sentinel main). Census: all 4 duplicated fu_* twins (fu_verify, fu_seed_predicates, fu_ledger, fu_lock) guarded, remainder 0 -- zo-sentinel #16262 (7453e548) + #16278 (cacc9c59), zo-fleet-tools #713 (1776858c) + #716 (da46c774); harness RED-before/GREEN-after. Limit: the guard compares declared SHARED_CORE names + schema/timing constants by AST, not function bodies; body-level drift (FU-653/717, FU-201) is a queued Argon follow-on | C4 (one owner per shared function, or a parity check on the shared core in CI) | `chairman/grade_proposals/GR-30.json` (+ `.ledger.jsonl`), found by the GR-6 census | 2026-11-27 |
| GR-31 | GR-4 remainder on the ZoComputer host (not in any repo): `zo_mesh/{mesh_guardian,data_velocity_engine,wisdom_synthesiser,anti_entropy_daemon,pipeline_bridge}.py` unscanned for single-shot HTTP, and `zo_mesh/zo_sentinel_builder.py` strips only balanced `<think>` tags (Pattern B: unclosed/truncated reasoning fails) with no retry on `minimax_generate`/`ollama_generate`/`ws_*` | GC-4 | **C0** | C3 | `RETRY_GAP_SWEEP.md`; split from GR-4 2026-11-27. Needs a host-side directive: `http_retry.request_with_retry` + `_strip_reasoning_preamble` are the cures. | 2026-11-27 |

Grades above are conservative on purpose: several of these have had work
merged since their source audits, but **per §3 a grade is claimed with
evidence, and re-verification against current `main` has not been done here.**
First session to touch each row: re-measure, then move the grade with the
command that proves it. That re-measurement is itself the model behaviour this
file mandates.

### 6.2 Decision Dock

Where `needs-decision` items wait *with a meter running*. Re-ask cadence
default: **every session that reads this file** mentions any docked decision
older than 14 days in its summary, restating the measured cost of deferral.

| Decision | Docked since | Owner | Cost of deferral (measured) |
|---|---|---|---|
| Apply G6 patch + restart `write_service` ([#3997](https://github.com/rob531/zo-sentinel/issues/3997)) | 2026-08-23 | operator | Every unpaginated caller (583 row-read sites, #4003) keeps reasoning over a silently truncated store; one confirmed instance read 200/25 where truth was 355/44 |
| Fast-forward build workspace — 46 daemon files block ([#3998](https://github.com/rob531/zo-sentinel/issues/3998)) | 2026-08-23 | operator | Build workspace diverges from `main`; referent checks must run in a clean worktree to be honest (STATUS §1a notes exactly this) |
| `app/scoring_consumer.py` — no callers, delete? ([#3999](https://github.com/rob531/zo-sentinel/issues/3999)) | 2026-08-23 | operator | Dead matter accrues; the janitor doctrine (`AUTOPOIESIS.md`) says retire it |
| Triage the 63 deferrals — 12 RETIRE need approval ([#4004](https://github.com/rob531/zo-sentinel/issues/4004), [#4005](https://github.com/rob531/zo-sentinel/issues/4005)) | 2026-08-23 | operator | Cap breached by 23; every week the graveyard normalises further |
| ~~Add a `RELANDER_TOKEN` repo secret~~ — **DECIDED: deferred** (operator, 2026-08-29, mobile-only; a per-doctrine "no", not rot). Dispatch-mode is the accepted steady state: relanded heads report the five required contexts only. **Tripwire — re-raise this decision if:** a relanded PR stalls specifically on `no-hollow`/`schema-prm` (or any non-dispatchable check) being demanded, gate coverage questions arise on relanded heads, or a future required context lives in a PR-context-only workflow. The fix then: fine-grained PAT (this repo only, Contents rw + Pull-requests rw) added as Actions secret `RELANDER_TOKEN` — the relander detects it automatically, no redeploy | 2026-08-29 | operator (re-ask only on tripwire) | Accepted: two non-required checks unreported on relanded heads |
| Funding: top up Anthropic ~$20 and vast ~$25 *only* to finish E14b/E16 and keep the weekly moat wave, or let those chains record STOP (finding 2026-10-02 item 6) | 2026-10-02 | Robin | E14b cannot run (Anthropic ≈ $1 < $6). vast ≈ $5.5 covers E16 plus one wave, then nothing. Cloud credit expires 2026-10-08 with spend unmeasured. Live figure: `python creds_runway.py` |

---

## 7. Session protocol (the loop, amended)

The `CLAUDE.md` improvement loop stands. This file adds three beats to it:

```
SESSION START
  read CLAUDE.md, then LOCO_CHAIRMAN.md
  scan Gap Register: any row stale >30d? any docked decision >14d?  -> queue for summary
WORK (per CLAUDE.md loop)
  on any new finding:            run §2 interrogatives, assign a GC class
  before any "done"/"fixed":     state the closure grade, with evidence
  before any fix merges:         interrogatives 1, 3, 4 answered in the PR body
SESSION END
  update touched Gap Register rows (grade moved, or why not)
  append SESSION_LOG.md per CLAUDE.md
  summary surfaces: stale rows, docked decisions, any new GC class minted
```

Three prohibitions, stated once, flat:

- **Never** report a gap as closed at a grade below C4 — use the grade's name.
- **Never** write a sibling census as a to-do; execute it or register the
  remainder as an open row the same day.
- **Never** let an UNKNOWN rest without an age budget. Unknown is a countdown,
  not a category.

---

## 8. Amendment

This file is amended the way everything else here is: by PR, with evidence.
Add gap classes freely (with canonical instance + kill). Tighten grades and
cadences freely. **Loosening** a rule — a grade requirement, a prohibition, a
re-ask cadence — requires citing the incident record showing the rule is
wrong, not merely inconvenient; §0 is the standing rebuttal to
inconvenience.

*Companions: `AUTOPOIESIS.md` (the loop's naming doctrine and the bar for
spineful emission), `BUILDER_ANTIPATTERNS.md` (the emitter's taught record),
`docs/MERGE_AUDIT_2026-08-23.md` + `docs/STATUS_2026-08-28.md` (the measured
state this register was seeded from), `docs/RISK_REGISTER.md` (server-level
risk, distinct from this process-level register).*


---

## 9. Staged self-consumption — how Claude Code feeds this to itself

This file is long by design; reading all of it every turn is a token tax that
would itself become a reason to skip it. So it is **staged**: read the layer
the moment requires, no more. The layers, cheapest first:

| Layer | File / section | When to read | ~Cost |
|---|---|---|---|
| L0 | `chairman/CHECKPOINT.md` | **First, always.** If non-empty, a prior session ran out of context mid-gap — resume it before anything else. | tiny |
| L1 | `chairman/QUEUE.md` | Session start, and whenever choosing the next unit of work. Each entry is self-contained: one gap, target grade, first command. | small |
| L2 | This file, §2 + §3 only | On any new finding, and before any "done" claim. The interrogatives and the grade table are the working core. | small |
| L3 | This file, §4 | When labelling a finding, or when a shape feels familiar — check the vocabulary before minting a description. | medium |
| L4 | This file, whole | Session start of a *governance* session (register grooming, stage review, amendment), or first contact with the project. | full |

The staging rule in one line: **L0 → L1 → work → L2 at every finding/claim →
checkpoint or register update at the end.** A session that only has budget for
one read reads the checkpoint.

`chairman/QUEUE.md` is the machine-facing feed. Its contract:

- Entries are ordered; the top entry is the default next unit of work.
- Every entry names: register row, current grade, target grade, the **first
  command to run** (so a cold session starts moving inside one tool call), and
  the evidence that will justify the grade move.
- An entry is removed only by a register grade-move with evidence; reordering
  is free, deletion without a grade move is prohibited (§7's "no silent
  drops", mechanised).
- The queue is regenerable from the Gap Register — if they disagree, the
  register wins and the queue is rebuilt from it.

## 10. Context checkpoint protocol — the low-token capture

Sessions die three ways: the context fills and summarises, the token budget
runs low, or a remote container is reclaimed. In all three, *uncommitted
understanding evaporates* — the exact mechanism behind "noticed in the moment,
rediscovered later" (§0). The kill:

**Trigger.** Any of: a context-management/summarisation notice; the visible
token budget dropping below ~10% of what the session started with (in this
harness, watch `<total_tokens>`); the work item in hand clearly outsizing the
remaining budget; or a remote session approaching an ending turn with
unpushed state.

**Action — the capture, in this order:**

1. Write `chairman/CHECKPOINT.md` (template lives in the file itself):
   - which register row / queue entry was in hand,
   - the grade being worked toward and the interrogatives (§2) already
     answered — *with their answers*, not "done",
   - evidence gathered so far: commands run **verbatim** and their key
     numbers (a future session must be able to re-run, not re-derive),
   - the exact next command,
   - anything believed-but-unverified, labelled `UNVERIFIED:` (per §3, that
     is C0 material and must not be laundered into fact by the resume).
2. **Commit and push the checkpoint.** In a remote session an unpushed
   checkpoint dies with the container; the capture *is* the commit. A
   checkpoint commit on the working branch is always in-scope, never noise.
3. Update the touched register row's `last-touched`, then stop starting new
   work — a checkpointed half-gap beats two evaporated ones.

**Resume.** The next session's L0 read finds the checkpoint, re-runs the
recorded commands to re-establish the referent (never trusts the numbers as
still-true — GC-8 applies to your own past self), continues, and **empties the
checkpoint** in the same change that moves the register row. A non-empty
checkpoint older than 7 days is escalated in the session summary like a stale
register row.

## 11. Instruments — graphify and the memory planes

Interrogatives need instruments. Two are mandated; both come with honesty
rules, because an instrument that silently answers from a stale or absent
substrate is GC-5/GC-8 wearing a lab coat.

### 11.1 Graphify — the structural eye

The graphify MCP server (`graph_stats`, `god_nodes`, `query_graph`,
`get_neighbors`, `shortest_path`, `get_community`, `triage_prs`,
`get_pr_impact`, `list_prs`) is the instrument for questions grep answers
badly:

- **Interrogative 1 (who else has this bug?)** — `query_graph` /
  `get_neighbors` around the defective node beats keyword search for finding
  sibling call sites; a sibling census should cite the graph query it ran.
- **Interrogative 3 (which gate owns this surface?)** — `get_community` and
  `god_nodes` expose ownership structure; a surface whose community spans two
  gates' manifests is a GC-2 candidate *before* it fails.
- **Interrogative 10 (what would the audit say?)** — `get_pr_impact` before
  merge: which communities does this diff touch, and were they all considered?
  `triage_prs` orders the open-PR backlog by structural risk instead of
  recency.
- **God nodes are standing risk.** The most-connected nodes are where a C1
  patch has the widest silent blast radius; changes touching them get the full
  §2 treatment by default.

**Honesty rule (measured 2026-08-29):** `graphify-out/graph.json` is a scan
artifact, ignored by git — **it does not exist in a fresh clone**, and every
graphify call errors until the scan is regenerated. So: regenerate the graph
at the start of any session that will make structural claims, or mark those
claims `UNKNOWN (no graph)` with an age budget per GC-1. A graph-derived
claim must state the graph's build time; reasoning over a week-old graph about
today's diff is echo verification. This absent-by-default instrument is
itself registered as **GR-16**.

**Scope (2026-10-03, §11.3):** graphify KL is the builder's code graph
(imports, anchor drift, spine), not a memory. Measured 2026-10-02: 602,970
nodes from builder output, "FU-" occurs 220 times in 636 MB, and 130 of the
194 FU anchors in `_fu_index.json` had drifted. Use it for structure. Do not
ask it what the fleet knows. The `graphify-kl-daily-refresh` lane duplicates
the zo `graph_refresh` cron and is to shrink to it (GR-20).

### 11.2 Memory — three planes, one write-through order

"Remembering" happens on three planes with very different guarantees:

1. **This repository** — the register, queue, and checkpoint under git. The
   only plane guaranteed present in every session. All governance state
   writes here **first**; a memory that isn't committed does not exist.
2. **The bus** (`mesh_memory` via `:8772`, `agent_id='zo_sentinel.chairman'`)
   — the mesh-visible mirror, so host-side daemons and the directive
   generator can read chairman state without a git checkout. Written second,
   best-effort, through `ws_write` like everything else. Subject to G6
   honesty: any read back must check `truncated`.
3. **A memory MCP server, when connected**: a *derived read index* (§11.3).
   It is never written by hand. An observation too granular for the register
   (an odd log line, a hunch, a provider quirk) goes into the ledger as one
   log line, and MEM indexes it from there. **Not connected in this session** (verified against the
   live tool roster 2026-08-29); when it is, it joins as plane 3, never
   plane 1.

The write-through order is a rule, not a preference: repo → bus → mem. And
the read rule is GC-8's: memory of any plane is a *pointer to evidence*, not
evidence. A remembered number gets re-measured before it appears in a grade
claim; the memory tells you which command to re-run, and that is its whole
job.

### 11.3 Store roles: one writer per fact

Adopted 2026-10-03 from `docs/FINDINGS_2026-10-02_store_overlap.md` (GR-19..22,
class GC-14). Each fact has exactly one writer. Every other store is derived
from that writer or points to it.

| Store | Role | Written by | Lanes |
|---|---|---|---|
| Ledger (`FOLLOWUPS.md`) | The only record of fact. Log line ≤ 600 chars. | lanes, through the sanctioned writer (`fu_ledger.append_log`) | write |
| `friction_ledger.jsonl` | Hazards only | lanes, via `friction.py` | write (hazards) |
| MEM MCP | Derived index of ledger + project docs + transcripts | `fu_memory_sync.py`, once daily, incremental | read |
| graphify KL | Builder code graph (§11.1) | zo `graph_refresh` | read |
| Project docs, project memory | Chairman-facing; fed by the daily brief | chairman sessions | read |
| Issues, `AUTOPOIESIS.md`, `peer_decisions` | Their own mechanisms (alerts, doctrine, peer gate), not run records | their tools | read |

1. A lane prompt names one write target (the ledger), plus friction for
   hazards. `lane_prompt_audit.py --gate` (zo-fleet-tools) is the check: write
   targets ⊆ {ledger, friction} and prompt ≤ 12,000 chars. This is K1, and
   it is also the output budget.
2. A cycle narrative is a ledger log line, not a project doc or a scar.
3. Shared lane doctrine lives in one file that prompts point to. Prompts do
   not inline it. A dated CORRECTION appended to a prompt is folded into the
   prompt body or deleted, never stacked.
4. A derived store names its writer. Hand-editing a derived copy is GC-5,
   because the next regeneration erases the edit without a trace.

## 12. Beyond the prosaic past — the dev-driven future of the builder

Everything above disciplines the past. This section commits the builder to a
future, stated as capabilities with the same measurability standard as §5 —
each is where the current frontier of agentic development practice actually
is, mapped onto organs this mesh already grew. Nothing here is speculative
architecture; each item names its existing seed and its next concrete rung.

**F1 — Spec-driven regeneration.** The frontier practice: the spec, not the
file, is the unit of truth; code is a projection that can be re-emitted.
*Seed:* `PRODUCT_SPEC.md`'s directive candidates already carry
acceptance-first contracts ("ACCEPTANCE: ... prints PASS"). *Next rung:* every
new service the builder emits must be regenerable from its directive alone —
directive + acceptance in the repo, emission reproducible, drift between spec
and artifact detectable by re-emission diff. A file that can only be edited,
never regenerated, is legacy the day it lands.

**F2 — Eval-harnessed emitters.** The frontier practice: generation quality
is a measured curve, not an anecdote; emitters ship with eval sets and
regression gates. *Seed:* `BUILDER_ANTIPATTERNS.md` is a hand-grown eval set
— each AP is a failing case with a `detect_post` oracle. *Next rung:* freeze
the APs into a runnable suite the builder's prompt changes are scored
against; a prompt or model change that regresses the AP pass-rate is a red
build, exactly as #4124/#4128 did for table referents. The emitter gets the
same ratchet the code got.

**F3 — Checkpointed long-horizon autonomy.** The frontier practice: agent
work as resumable computation — explicit state capture, idempotent resume,
progress that survives the death of any single context window. *Seed:* §10 of
this file; the `.done.json` directive lifecycle. *Next rung:* the builder's
own cycles adopt the checkpoint contract — a directive interrupted mid-build
records phase + evidence and resumes, instead of restarting or (worse)
half-finishing silently. Long tasks become chains of verified checkpoints,
not marathons of hope.

**F4 — Graph-native self-description.** The frontier practice: agents reason
over a maintained structural model of the system, not over grep output.
*Seed:* the app-surface KL, `schema_kl.json`, the census/spine machinery —
autopoiesis already defines self-description as the loop's first organ.
*Next rung:* the graph is rebuilt by CI on every merge (killing GR-16's
staleness by construction), and directive emission consumes graph deltas —
"what changed structurally since the last emission" becomes an input, so the
architect proposes from the system's *current* body, not its remembered one.

**F5 — Memory-augmented emission.** The frontier practice: retrieval over
past failures and decisions at generation time, not wisdom re-read by humans.
*Seed:* the directive generator already consumes `BUILDER_ANTIPATTERNS.md`;
`mesh_memory` exists. *Next rung:* structure the recall — before emitting,
the generator retrieves the APs, register rows, and prior directives nearest
the task at hand and injects them as steering context. The 23-day blindness
and the six-day AP-001 loop were both *retrieval failures*: the knowledge
existed and was not in the window that needed it. Fix the plumbing, not the
prose.

**F6 — The autonomy ratchet.** The frontier practice: agent permissions are
earned by verification history, not granted by optimism — autonomy widens
exactly where armed gates stand. *Seed:* the liveness contract, the orphan
ratchet, the C4 grade itself. *Next rung:* make it explicit policy — the
builder may self-merge only in lanes whose failure classes are C4-gated;
every new C4 closure is simultaneously a widening of safe autonomy. This
inverts the usual fear-based throttle: **verification budget purchases
autonomy**, so closing gaps stops being hygiene and becomes how the loop buys
its own freedom. That is the incentive structure under which gaps finally
close.

**F7 — Adversarial verification lanes.** The frontier practice: the agent
that builds is never the agent that judges; verification is a separate lane
with a separate incentive (find the flaw), because self-graded work converges
on GC-8. *Seed:* rescue_smoke, the gates, the merge audit's
defect-injection method (G1 was *demonstrated*, not inferred). *Next rung:* a
standing verifier lane that injects defects and probes gates on cadence — the
audit's method, mechanised — so gate coverage is continuously measured
rather than annually discovered.

**F8 — The customer joins the loop.** The frontier practice: production
telemetry is a first-class emitter input; the product's users become sensors.
*Seed:* the dispute ledger in the badge trust model — auditable fallibility
as product. *Next rung:* analyst actions in the UI (disputes, verdict
overrides, watchlist adds) flow back as signals into the directive generator,
so commercial usage *is* self-description and S4 revenue literally feeds S0
honesty. At that point the autopoietic loop closes around the market — the
system produces itself, and the product of that production pays for the next
turn of the loop.

The prosaic past was allopoietic: effort producing artifacts. The future
committed to here is autopoietic all the way up: **specs that regenerate
code, evals that regenerate trust, checkpoints that regenerate sessions,
graphs that regenerate comprehension, gates that regenerate autonomy, and
customers that regenerate the mission.** Every gap closed at C4 is a rung on
that ladder, which is why this file refuses to let one stay half-closed.

---

## 13. The landing doctrine — solid PRs merge, or they are a gap

A pull request is **inventory, not achievement**. Work delivers value at
merge; an open PR is unrealized value that decays (base drift, conflicts,
duplicate re-emissions, reviewer context loss). The 2026-08-23 audit worked
around **117 open PRs** it could not touch; a backlog that size is not a queue,
it is a graveyard with better lighting — the same GC-7 shape wearing a
different label.

**GC-13 · The open-PR graveyard.** Solid, wanted work parked in an open PR
with no mechanism driving it to merge; the landing chain has a link that
requires a human click nobody's cadence owns, or a link that silently stops
re-evaluating. *Canonical:* the recorded 2026-07 failure in
`tools/pr_triage.py:179` — a base-branch breakage turned the whole cohort's
gates red, every PR was labelled `triage:stale`, auto-merge (armed only on
`triage:solid`) never fired, and when main recovered **nothing re-ran their
checks** — no push event ever reaches those heads, so recovery upstream left
the backlog stale forever. *Kill:* every link in the landing chain is owned by
a mechanism, none by an unowned click, and every "wait" state has a
re-evaluation trigger.

The landing chain, each link with its owner:

| Link | Owner | Status |
|---|---|---|
| Emit → PR opened | builder (`auto/build/*`) | live |
| PR judged | `pr-triage` (labels `triage:{solid,dup,scaffold,stale}`, 6h cadence) | live |
| Solid → merged | `auto-merge` (squash on `triage:solid`, freeze-guard on scoring paths) | live |
| **Red-from-base → re-tested after main recovers** | **`pr-relander`** (update-branch on stale-but-clean PRs on every main push + 6h sweep, capped) | **built 2026-08-29** |
| Hand PR, wanted → merged | `land-when-green` label → `auto-merge` opt-in job + sweep | **built 2026-08-29** |
| Conflicting / twice-relanded-still-red / dup / scaffold → closed | operator, via the triage digest | manual by design |

Rules, binding on every session:

1. **A green, mergeable PR you own does not wait for you to remember it.** On
   a PR this project's flow lets you merge (CLAUDE.md pre-approves
   squash-merging your own), merge it when gates pass; otherwise apply
   `land-when-green` so the machinery owns the wait. "I'll merge it later" is
   a GC-9 decision-parked-without-a-meter.
2. **Red inherited from base is never the PR's verdict.** Before judging a
   red PR, ask whether the same check is red on `main` (§2, interrogative 2's
   silent-state discipline applied to CI). The relander automates the retest;
   sessions must not label or close on an inherited red.
3. **The backlog number is a register metric.** Open-PR count and
   oldest-open-age get re-measured at governance sessions; a rising count
   with green throughput means a link broke — find which link, not which PR.
4. **Closing is honest work.** A dup, a scaffold, or a build superseded by a
   better emission is *finished* by closing with a reason, and that is a
   grade-move, not a failure. The graveyard forms from PRs nobody would
   defend but nobody closed.
5. **Never force the chain.** No merging over red required checks, no
   stripping the freeze-hold, no closing another lane's PR to tidy a number.
   The chain's gates are the product's honesty (§5, S0).

*Register addendum, seeded with the sections above.* Renumbered 2026-10-03:
these rows were seeded as GR-11/12/13 on 2026-08-29, and §6.1 reused those IDs
for different gaps on 2026-10-02. Two gaps with one name is GC-8. The 10-02 rows
keep their IDs because in-flight work cites them; these take GR-16/17/18.

| ID | Gap | Class | Grade | Cap | Evidence trail | Last touched |
|---|---|---|---|---|---|---|
| GR-16 (was GR-11) | Graphify graph absent in fresh clones — structural instrument errors until regenerated; no staleness budget on graph-derived claims | GC-1, GC-8 | **C0** | C4 (CI-rebuilt graph per F4 + build-time stamped claims) | `graph_stats` error measured 2026-08-29; `.gitignore:20`, `.graphifyignore`; scope narrowed to builder code graph 2026-10-03 (§11.1) | 2026-10-03 |
| GR-17 (was GR-12) | Chairman state has no bus mirror — host-side daemons cannot read governance state | GC-4 | **C0** | C2 (`mesh_memory` write-through per §11.2) | §11.2; `CLAUDE.md` mesh_memory reference | 2026-08-29 |
| GR-18 (was GR-13) | Open-PR graveyard: stale-from-base PRs never re-tested after main recovers; hand PRs have no landing path | GC-13, GC-7 | **C2** — LOWERED 2026-12-30 from C3 (daily-chairman-review, #20609; row evidence 32d past its 30d budget, re-measured RED on BOTH readings of the C3 bar): (i) `chairman/QUEUE.md` §13 drain bar (open count + oldest-age down across two sessions) — open PRs 2,366 (2026-12-29) → 2,403 (2026-12-30 GraphQL totalCount), oldest open #2178 (2026-07-28) unchanged; (ii) the 2026-11-28 arrival-latency reading (48/49 ≤45m, median 7m) — build PRs created 2026-12-30 00:00–06:00Z: 155, 147 merged (142 github-actions), 79/147 ≤45m, median 41.2m; `triage:solid`-only 6/10 ≤45m, median 42.9m (2026-12-29 window: 0/50, median ~439m; causes measured on #20609: runner queue + serial capped arming sweep). Unattended auto-merge itself still works. Re-raise to C3 when the drain is measured across two sessions (its `chairman/row_predicates.json` entry is kept, dated 2026-11-28, so P4 refuses a re-raise until it is re-measured). Prior C3 basis: drain measured 2026-08-30T00:10Z: 9 fresh builder PRs auto-merged unattended in 5.5h (#4247–#4259, 20:12–23:30Z), all 10 rescued PRs relabeled `triage:solid`, 37 solid total. Two edges found and killed en route: (a) GITHUB_TOKEN recursion guard (run #1: 10 updated, 0 gates fired — ghost `action_required` runs, a GC-8) → v2 dispatches `pr-gates`+`evaluator` per relanded head; (b) `workflow_dispatch` is evaluated against the workflow file ON THE TARGET REF, so pre-v2 heads reject an `evaluator` dispatch until update-branch merges main in — v2's update-then-dispatch order self-heals this; the 10 pre-v2 rescued heads needed one real-user branch update (done 00:13Z, full native suites fired). Remaining to C4: link-ownership test; known design note: relander picks the newest 10 of the stale listing per run — oldest-stale starvation possible while emission outpaces drain (158 stale, 293 open builder PRs at measurement) | C4 | `tools/pr_triage.py:179`; relander run 33266596401; merged set #4247–#4259; measurement queries 2026-08-30T00:10Z | 2026-08-30 |

— the chairman's locum, seeded 2026-08-29
