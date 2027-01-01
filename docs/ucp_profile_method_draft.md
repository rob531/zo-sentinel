# UCP merchant profile method -- DRAFT for the rating judge

Track `ucp_profile_method_checks` (spawned by `mcp_corpus_schedule_lane`, goal `SCORING.method_per_protocol`).
Report-only: no rating moved, no DB write, no network. Code: `tools/ucp_profile/checks.py`; tests:
`tests/test_ucp_profile_checks.py`. The reader named by the track is `served_tier.py`; it is NOT edited here --
wiring the result into a tier is the judge's decision.

Checks (each PASS / FAIL / UNKNOWN per saved document, merged per operator: any FAIL -> FAIL, all PASS -> PASS, else UNKNOWN):
schema, version, endpoint_domain, signing_keys. See the module docstring for the exact rules and stated limits.

Input: 64 saved profiles from 52 operators (28 Dec web sweep). The sweep kept only the first 1500 characters of
each profile, so 44 of 64 documents are cut and cannot be fully graded; those answer UNKNOWN, or FAIL only on a
fault visible in the text that is there.

Reproduce: `python tools/ucp_profile/checks.py <ucp_profiles.jsonl> --out-md table.md`

## Totals, 28 December sweep

52 operators: 43 UNKNOWN, 9 FAIL, 0 PASS. These are totals for the method, not a finding about anyone: most documents
were cut, so the sweep has to be repeated with whole documents before any operator is graded. Results per operator are
not published here.
