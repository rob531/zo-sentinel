---
name: check-mcp-server
description: Look up an MCP server (or other agent protocol server) on AssayMark before adding, installing or connecting it. Use when the user asks whether a server is risky, wants to vet a connector, or pastes an MCP server name or repository URL to install.
---

# Check an MCP server on AssayMark

AssayMark publishes automated, evidence-weighed risk estimates for agent
protocol servers (MCP, A2A, x402, AP2, UCP, AG-UI, ANP). This skill uses the
plugin's `assaymark` connector, which is read-only and needs no account.

## Steps

1. Take the server the user named: a name fragment (for example `filesystem`)
   or an exact repository or package URL. An exact URL gives the best match.
2. Call `search_servers` with that query. If there are several matches, list
   them briefly (name, source, URL) and ask which one the user means, unless
   one is an exact URL match.
3. Call `get_assessment` with the chosen `server_id`.
4. Report back:
   - the tier and its one-line summary, and the evidence figure
   - the axis labels that are the highest risk
   - when it was last assessed, and say so if the result is marked stale
   - the link to the server's AssayMark page, and the dispute link
   - the notice from the result, word for word
5. If the status is `unassessed` or `under_recalibration`, say that AssayMark
   has no published label for it yet. Don't guess one.

## How to word it

- Present the tier as AssayMark's heuristic estimate. Don't call a server
  "safe", "unsafe", "malicious" or "verified" on the strength of it.
- A low label isn't a clean bill of health, and a high label isn't proof of
  wrongdoing. The user decides whether to connect.
- If the server isn't found, say so and suggest trying its exact repository URL.
