# Unrated: which listings always keep their rating

Written 2026-12-28. Adds to `RATING_EVIDENCE_20261222.md`; steps 1 to 4 of that rule are unchanged.
The switch is still off.

## Why
A switch that changes many shown ratings at once is now decided by the rating judge (switch rule S1).
S1 does not let a switch move a listing to Unrated when something specific is known about it, because
"we could not check enough" would then hide what we do know.

## Rule 5, replaced
A server keeps its rating, however few axes could be checked, when any listing of that server:
- is named in a public report, a version floor or a judge decision;
- is flagged as a possible impersonation of a known brand;
- has a linked advisory of any severity (before: only an exact match to a critical one);
- has a threat reference to its host.

All listings of one server show one rating, so these are looked for on every listing of the server.

## Where
`app/rating_view.py` (`never_withheld`, `known_record`), the registry sync
(`tools/rescore/apply_risk_tier_backfill.py`, `on_file`) and the offline recompute
(`tools/recompute_tier.py`, fact `advisory_or_threat_record`).

## Dry run for the judge
`tools/evidence/unrated_switch_dry_run.py` reads the live register, read-only, and writes the packet
and the list of every listing whose shown rating would change. It works out the protected flags a
second time on its own; a correct run finds none.

## Limit
A new threat reference reaches the stored tier at the next full pass, not the hourly one.

## Added the same day, after the rating judge read the first dry run
- **Only a Low or Medium rating can be shown as Unrated.** A High or Critical rating is the one
  warning a visitor sees. "We could not check enough" is a reason to say less, not a reason to take
  a warning away. Such a listing keeps its rating and its "Rated from its public listing" label.
- **A listing the rating judge has ruled on keeps its rating**, whether or not that ruling is
  published yet (`decided_rating_changes.decision_for`, which does not read the switches). The first
  version looked only at published rulings and missed the judge's unpublished raises.
- The dry run now also states how many thin listings kept their rating for a record on file, by
  reason, so a reader can see those checks ran on real rows.

## Added 2026-12-29, after the rating judge refused the Low and Medium switch
Readers objected to 7 of 50 sampled rows. Three causes, three changes:
- **The page and the count now say the same thing.** A listing whose description only repeats its
  name has nothing to read, so its axes count as not checked. The page's basis line used to say
  "Rests on: read from the public listing text" for those labels while the Unrated display was off.
  It now says "Read from the listing's name alone: it has no description, so we do not count this as
  checked", with the Unrated display on or off. We chose to change the page, not the count: a label
  guessed from a name is not evidence, and counting it would let a bare name pass for a check.
- **A capped High is still a warning.** When the model's own overall label is High or Critical and
  the publisher cap shows Medium, the rating is never withheld.
- **A listing that says of itself that it is built to be vulnerable or to attack keeps its rating**
  (`rating_evidence.self_declared_risk`; narrow wording match on name and description, on every
  listing of the server). Its rating may be the only caution a visitor gets.

## Added 2026-12-30: a hold list
`rating_evidence.HELD_AT_RATING` names listings the rating judge holds at their rating because its
readers confirmed "Unrated" would be wrong for them and no wording rule catches them. It is checked
on every listing of the server. One entry today. Entries change only on the judge's say.

## Addition, 2026-12-31: public advisories about the listing itself

The rating judge's readers found listings with public advisories that our stored advisory links
did not hold. The exception "an advisory on file keeps the rating" now also reads
`rating_advisories.json` (module `rating_advisories.py`), built on the tower from three public
sources: the OSV export by package, the OSV export by the package name in the repository's root
manifest, and GitHub repository advisories.

Ruled by the rating judge on 2026-12-31:

- Keeps its rating, fixed or not: an advisory about the listing's own package or its own
  repository. Each record carries whether the current release is fixed (true, false, or unknown).
- Keeps its rating until identity has been looked at: a listing with the name of a package its
  registry removed. Where the public record cannot tie the listing to the package, it is then
  treated as a name clash (the builder's `SETTLED_AS_NAME_CLASH`).
- Does not keep it: an advisory about another package from the same repository, or a name clash
  with a package that points elsewhere. These stay in the file as "related" so a reader can see
  they were considered.

The file feeds only this exception (page rule, registry sync, dry run). It does not feed any
advisory answer shown to visitors, because those have no notion of "fixed". A listing absent from
the file was not necessarily looked up; the dry run says per row whether advisories were found,
none were found, or could not be looked up. Known limits: "none found" can rest on the package
alone when the repository could not be read, and monorepo subfolders are not read.

Refresh: re-run the tower's advisory join over the rows of a fresh dry run, then
`tools/evidence/build_rating_advisories.py --hits ... --status ... --made-at ...`, before each
dry run sent to the judge. Rule id `unrated-0.60-low-medium-4`. Undo: revert the commit.


## Addition of 2027-01-01: rule version 5 (fault packets of 2026-12-31)

Rule id `unrated-0.60-low-medium-5`. Each change answers one fault packet the rating judge sent
back (ruling FAULT_PACKETS_20261231, section B). None takes effect before the judge has decided
a dry run of all of them together.

* **FL001** `rating_evidence.has_description`: both sides are compared on letters and digits only,
  and the name also without its owner. "Acme Notes." is not a description of `acme-notes`.
* **FL002** `rating_evidence.self_declared_risk`: the loose phrases ("malicious MCP", "MCP attack")
  count only when nothing in the text reads as defence. The strict phrases (damn vulnerable,
  deliberately/intentionally vulnerable, attack demo ...) are unchanged. Not solved, and said to the
  judge: a publisher who writes "deliberately vulnerable" keeps a Low or Medium rating showing.
* **FL003** `rating_evidence.kind_of`, `axis_evidence.listing_urls`: the kind of server is decided
  from the listing's addresses as written. A websocket address, or one without a scheme, is a running
  endpoint we have not reached. Probing still uses only http addresses.
* **FB004** `rating_evidence.kind_of`: a newest handshake with no clear answer makes the server
  "not reached", whatever an older probe said.
* **FB002** `rating_view.package_advisory`: a listing that links to a package page whose version
  record (app/version_ratings.json) names an advisory on any release keeps its rating. Read from the
  shipped file, with or without the Versions section switched on.
* **FE002** `code_signin.py`, `code_signin_observed.json`: for a repository on the reviewed list,
  access control applies and counts as checked by us. The list ships empty; entries are added only
  after a reader confirmed them from the pinned line.
* **FK006** `tools/auth_obs/load_auth_observations.py`: a later probe with no clear answer does not
  overwrite an earlier clear observation; every load saves the rows it overwrites, and `--undo`
  deletes the sweep and puts them back.
