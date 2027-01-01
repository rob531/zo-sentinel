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

## Result table (52 operators)

| operator | profiles | cut | schema | version | endpoint_domain | signing_keys | verdict |
|---|---|---|---|---|---|---|---|
| agent-ready.dev | 1 | 0 | PASS | PASS | PASS | UNKNOWN | UNKNOWN |
| agentexchange.work | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| anythingmcp.com | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| apibase.pro | 1 | 1 | UNKNOWN | FAIL | UNKNOWN | UNKNOWN | FAIL |
| areta.ai | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| atom.com | 1 | 0 | PASS | PASS | PASS | UNKNOWN | UNKNOWN |
| awardtravelfinder.com | 2 | 2 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| benmilne.com | 1 | 0 | PASS | PASS | PASS | UNKNOWN | UNKNOWN |
| bizclaw.xyz | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| bzigo.com | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| callingly.com | 1 | 0 | PASS | PASS | FAIL | UNKNOWN | FAIL |
| chaiz.com | 1 | 0 | PASS | PASS | PASS | UNKNOWN | UNKNOWN |
| chikoh.com | 1 | 0 | PASS | PASS | PASS | UNKNOWN | UNKNOWN |
| co.za | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| comos-gateway.com | 2 | 2 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| comos-portal.com | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| conductorrelay.com | 2 | 0 | PASS | PASS | PASS | UNKNOWN | UNKNOWN |
| crinkl.xyz | 1 | 0 | PASS | PASS | UNKNOWN | UNKNOWN | UNKNOWN |
| deepidv.com | 1 | 0 | PASS | PASS | UNKNOWN | UNKNOWN | UNKNOWN |
| estroni.com.au | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| eveoy.com | 2 | 2 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| flightqueue.com | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| flightseatmap.com | 2 | 2 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| forgecascade.org | 1 | 1 | UNKNOWN | FAIL | FAIL | UNKNOWN | FAIL |
| godaddy.com | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| heartly.io | 1 | 0 | PASS | PASS | PASS | UNKNOWN | UNKNOWN |
| hemmabo.com | 2 | 2 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| hireeli.io | 1 | 0 | PASS | PASS | PASS | UNKNOWN | UNKNOWN |
| hirenimbus.com | 1 | 0 | FAIL | FAIL | FAIL | FAIL | FAIL |
| kapruka.com | 2 | 2 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| kifly.ai | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| kifly.io | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| legalfournier.com | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| licium.ai | 2 | 2 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| naia.today | 1 | 0 | PASS | PASS | PASS | UNKNOWN | UNKNOWN |
| namemy.app | 1 | 0 | FAIL | FAIL | FAIL | FAIL | FAIL |
| origineparis.com | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| packrift.com | 2 | 2 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| paidsync.ai | 1 | 1 | UNKNOWN | FAIL | UNKNOWN | UNKNOWN | FAIL |
| paypal.com | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| plaud.ai | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| primitive.dev | 2 | 2 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| realrealgenuine.com | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| shopify.com | 1 | 0 | PASS | PASS | PASS | UNKNOWN | UNKNOWN |
| teppek.com | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| tickadoo.com | 2 | 0 | FAIL | FAIL | UNKNOWN | UNKNOWN | FAIL |
| trustboundarysystems.com | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| trusteed.xyz | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| turva.dev | 1 | 1 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| twzrd.xyz | 2 | 2 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| wordlift.io | 1 | 0 | FAIL | PASS | UNKNOWN | UNKNOWN | FAIL |
| zernio.com | 1 | 0 | FAIL | PASS | UNKNOWN | UNKNOWN | FAIL |
