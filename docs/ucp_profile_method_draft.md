# UCP merchant profile method -- DRAFT for the rating judge

Track `ucp_profile_method_checks` (spawned by `mcp_corpus_schedule_lane`, goal `SCORING.method_per_protocol`).
Report-only: no rating moved, no DB write, no network. Code: `tools/ucp_profile/checks.py`; tests:
`tests/test_ucp_profile_checks.py`. The reader named by the track is `served_tier.py`; it is NOT edited here --
wiring the result into a tier is the judge's decision.

Checks (each PASS / FAIL / UNKNOWN per saved document, merged per operator: any FAIL -> FAIL, all PASS -> PASS, else UNKNOWN):
schema, version, endpoint_domain, signing_keys. See the module docstring for the exact rules and stated limits.

Read against the published specification on 2027-01-01. Three things the first draft failed are allowed by it and no
longer fail: an empty `services` object, the service shape of release 2026-01-11, and an endpoint on a host other than
the merchant's own (now UNKNOWN). Keys are also read from `keys`, the field the 2026-08-25 release uses.

Input: 64 saved profiles from 52 operators (28 Dec web sweep). The sweep kept only the first 1500 characters of
each profile, so 44 of 64 documents are cut and cannot be fully graded; those answer UNKNOWN, or FAIL only on a
fault visible in the text that is there.

Reproduce: `python tools/ucp_profile/checks.py <ucp_profiles.jsonl> --out-md table.md`

## Totals, 28 December sweep

52 operators: 45 UNKNOWN, 7 FAIL, 0 PASS. These are totals for the method, not a finding about anyone: most documents
were cut, so the sweep has to be repeated with whole documents before any operator is graded. Results per operator are
not published here.
