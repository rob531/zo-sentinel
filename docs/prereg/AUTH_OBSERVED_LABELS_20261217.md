# Pre-registration: observed sign-in as evidence for the Access control label

Written 2026-12-17, before any count of labels under this rule. Frozen: a change needs a new file.

## Why
The axis model reads only name/source/url/description and labels access control UNKNOWN for 83%
of servers whose listing states a sign-in method. Listing claims are unreliable: against the
2026-12-17 passive sweep, of 837 hosts whose listing says "api_key", 251 advertise OAuth with PKCE
and 221 answered with no login; fewer than 1 in 10 looked like a static-key gate. So the label is
filled from what the server DID on an unauthenticated handshake, never from what a listing says.

## Source
Passive probe (no login, no tool calls): unauthenticated MCP `initialize`; on 401, RFC 9728
protected-resource metadata and RFC 8414 / OIDC authorization-server metadata. Sweep files on the
tower: D:\zo\protocol_probes\mcp_security_report\mcpsec_results.jsonl (2026-12-17 00:21-00:58Z).
Loaded into table `mcp_auth_observations` (migration 0019) by tools/auth_obs/load_auth_observations.py.
The 2026-12-17 sweep was registered "report only"; this file is the separate registration that
allows its per-endpoint outcome to fill one display label. Its published counts are unchanged.

## Rule (fixed)
outcome per endpoint:
- `open`   : initialize succeeded with no credentials                       -> WEAK
- `oauth`  : 401 and OAuth discovery found, AS advertises PKCE S256 and not plain -> STRONG
- `oauth`  : 401 and OAuth discovery found, otherwise                        -> MODERATE
- `static` : 401/403 with no OAuth discovery (key or other static secret)   -> WEAK
- `unclear`: anything else (404, timeout, TLS, 5xx, non-MCP)                 -> no fill

Fill-in only (model said UNKNOWN), display only, applied after the tier is fixed: 0 published
tiers can change. Matching: probe server_id, else exact normalised endpoint URL from the listing's
remotes. Observations older than 60 days are ignored. The label shows its source and date.
Listing-declared methods are NOT used to fill the label.

## Success / failure bar (judged after counting)
- Spot check 30 random fills by re-probing: >= 27/30 agree with the stored outcome, else switch stays off.
- 0 published tier changes (asserted by test and by count).

## Amendment 2026-12-17 16:15Z (Argon review round 2, before the switch is enabled)
S256 offered alongside `plain` is MODERATE, not STRONG (fallback to plain is possible). Made before
any label was served; counts re-run after the change.
