# Observed sign-in labels: two corrections

Written 2026-12-30. Adds to `AUTH_OBSERVED_LABELS_20261217.md`. The rating judge ruled that these
two flaws be fixed before hosted listings are rescored.

## What was wrong
1. **A block page counted as a credential check.** A 403 from a firewall or CDN in front of the
   server was read as "required a credential without OAuth", which shows as weak access control.
   The server never answered, so we saw nothing about its sign-in.
2. **Answering `initialize` counted as open.** Some servers answer `initialize` for anyone and ask
   for sign-in when tools are listed or called. They were shown as "answered with no sign-in".

## Rule now (`app/axis_evidence.classify_probe`)
- A refusal counts as a credential check only when the server itself challenged: a 401, or a 403
  that carries a `WWW-Authenticate` header. A record the sweep marks `blocked`, or a 403 with no
  challenge, is "unclear" and shows no label. Published OAuth metadata still counts as OAuth.
- When the sweep also asked for the tool list, that answer decides: listed without sign-in is open,
  refused is a sign-in requirement, anything else is unclear.

## What does not change
Records from older sweeps do not carry the new fields and are classified exactly as before, so no
stored observation and no shown label moves with this change. Labels move only when a newer sweep
is loaded, and that load goes to the rating judge as one packet. No tier is set by these labels.

## Undo
Revert this change. Observations loaded from a newer sweep are removed with the loader's own undo (`load_auth_observations.py <results> --sweep <name> --undo --apply`), which deletes that sweep's rows and puts back the rows it overwrote from the file saved at load time. Deleting by sweep name alone does not restore an overwritten row (addition of 2027-01-01). A later probe with no clear answer no longer overwrites an earlier clear observation.
