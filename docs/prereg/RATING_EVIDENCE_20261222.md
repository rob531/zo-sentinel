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
`UNRATED_DISPLAY=1`. Off by default: tiers, pages and queries are then unchanged. Before it is switched
on, `registry.risk_tier` must be synced with the same rule, because lists and search read that column.
