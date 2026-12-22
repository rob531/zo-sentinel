# Pre-registration: observed sign-in labels, re-sweep of 2026-12-22

Written 2026-12-22 ~15:25Z, while the sweep was still running and before any label count from it.
Frozen: a change needs a new file. Successor to `AUTH_OBSERVED_LABELS_20261217.md`, which stays frozen
and names only the 2026-12-17 sweep.

## Why
`app/axis_evidence.py` ignores observations older than `OBS_MAX_AGE_DAYS = 60`. All rows in
`mcp_auth_observations` come from sweep `mcpsec_20261217`, so every label they fill would revert to
"Not stated publicly" on about 2027-02-15. This sweep re-observes the same hosts so the labels stay
current with what the servers do now.

## Source
The same passive probe, byte-identical to 12-17 (`mcpsec_probe.py` sha256
`1143573549A5F2043FC164D9AC29E0CDA72DB2CAD7437F4879AB6E6695D454B5`): unauthenticated MCP `initialize`,
then `tools/list`, then RFC 9728 PRM and RFC 8414 / OIDC AS metadata. No login, no token, no tool calls.
Folder on the tower: `D:\zo\protocol_probes\mcp_security_report_resweep_20261222\` (a fresh copy, so it does
not resume from or append to the 12-17 results).
Targets: every URL in the 12-17 results (4,956), plus the hosted legal listings that run lacked
(7 new URLs from `insert_20261216.log`). Loop Returns (https://api.loopreturns.com/mcp) is added in a
second pass of the same probe if its registry id resolves.
Sweep id `mcpsec_20261222`; `observed_at` = sweep start, 2026-12-22T15:20:00Z.

## Rule (unchanged from 12-17, including its 12-17 16:15Z amendment)
- `open`   : initialize succeeded with no credentials -> WEAK
- `oauth`  : 401 and OAuth discovery found, AS advertises PKCE S256 and not plain -> STRONG
- `oauth`  : 401 and OAuth discovery found, otherwise (S256 offered with plain included) -> MODERATE
- `static` : 401/403 with no OAuth discovery -> WEAK
- `unclear`: anything else -> no fill

The rule is the code in `classify_probe` on origin/main at this commit; it is not changed by this file.
Fill-in only (model said UNKNOWN), display only, applied after the tier is fixed. The loader upserts on
endpoint and keeps the newer observation, so a host that is `unclear` now replaces its older outcome.
That is intended: the label reports the latest observation, not the best one.

## Success / failure bar (judged after counting)
- Spot check: 30 random filled endpoints from the NEW results (seed 20261222, one pass, no retries,
  no answer = disagree) re-probed once with the same probe. Load only if >= 27/30 agree on outcome.
- 0 published tier changes (the overlay is display-only; asserted by the existing tests).
- Report counts old (mcpsec_20261217) vs new (mcpsec_20261222) per outcome.

## Rollback
Export `mcp_auth_observations` before loading. To undo: delete rows with `sweep = 'mcpsec_20261222'`
and re-load the export. Kill switch: unset `AXIS_EVIDENCE_OVERLAY` on the app.

## Amendment 2026-12-22 15:40Z (Argon referee QA-20261222T152518Z-19124, before any count from this sweep)
Stricter gates added; the 12-17 rule and its 27/30 bar are unchanged. Load only if ALL hold:
1. Spot check: >= 27/30 agree on outcome AND >= 27/30 agree on (outcome, pkce_s256), since pkce
   switches STRONG vs MODERATE.
2. Wipe guard: count endpoints filled on 12-17 (open/oauth/static) that are `unclear` now. If that
   is more than 10% of the 12-17 filled endpoints, HOLD.
3. Flip re-probe: 15 random endpoints from that filled->unclear set (seed 20261222, one pass) are
   re-probed. If 5 or more of them now classify as filled, the sweep hit a transient stall: HOLD.
4. Every target endpoint has a row (row count == unique normalised target endpoints).
Rollback is one transaction: delete the table and re-insert the pre-load export.
