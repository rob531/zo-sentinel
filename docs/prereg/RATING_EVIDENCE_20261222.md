# When a rating has too little behind it to show

Written 2026-12-22. A change to the rule needs a new file.

## What the scoring reads
Name, source, url and description from the public listing. Two checks of our own can also answer an
axis: a sign-in handshake (`mcp_auth_observations`) and control of the publisher's domain or a place
on the curated publisher list. The scoring does not read code, packages or tool lists.

## Rule (`rating_evidence.py`)
1. Sort the server into a kind from observed facts: open, gated, package, unconfirmed.
2. Take the axes that apply to that kind. Six can be checked. Overall is the seventh label, and it is
   the summary, not a check. Access control does not apply to code or a package alone, because it
   depends on who deploys it.
3. An axis is checked when our own check answered it, or when the scorer gave an answer other than
   "cannot tell" and the listing has a description beyond the server's name.
4. confidence = checked / applicable. Below 0.60, show "Unrated", the reasons, and no tier.
5. An exact match to a CRITICAL advisory keeps the rating visible.

## Limits
- This measures whether each axis has an answer, not how good the answer is. The scorer answers most
  axes from one sentence. Reading code, packages and live tool lists is what would raise confidence.
- An advisory match is on the package or repository, not on the deployed version.

## Switch
`UNRATED_DISPLAY=1`. Off by default: tiers, pages and queries are then unchanged.

Lists, search and exports read the stored tier (`registry.risk_tier`), so the registry sync applies the
same rule and stores `UNRATED`. It runs on the tower and reads `tools/rescore/unrated_display.txt` when
the env var is not set there.

On, in this order:
1. Set the env var on Fly. Pages, badges and the MCP endpoint change at once.
2. Set the file to 1 on main, then run one full pass: `apply_risk_tier_backfill.py --apply`. The hourly
   sync alone is not enough, because it reads only servers whose score or evidence changed.
3. Run the drift guard. Between steps 1 and 2 it reports the difference as drift; after step 2, none.

Off: the same steps with 0. The full pass puts back every tier, because the scores are never changed.

## What a stored UNRATED does elsewhere
- Where one server has several listings, a rated listing is preferred over an unrated one.
- An unrated page leaves the sitemap. Whether search engines may index it does not change.
- It still counts as a scored server, and the dashboard shows the unrated ones as their own number.
- Routes that return raw axis scores leave out its overall label, and keep the six checked axes.
