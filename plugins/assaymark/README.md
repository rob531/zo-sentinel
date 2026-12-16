# AssayMark plugin for Claude

Adds the public AssayMark lookup to Claude (claude.ai, Cowork and Claude Code):

- **Connector** `assaymark`: the remote MCP server at `https://ai-assaymark.ai/mcp`
  (streamable HTTP, no sign-in). Two read-only tools: `search_servers` and
  `get_assessment`. Source: `app/mcp_endpoint.py`.
- **Skill** `check-mcp-server`: look a server up before connecting it and report
  the result with the heuristics notice.

No scripts, hooks or local servers.

## Install

Claude Code:

```
/plugin marketplace add rob531/zo-sentinel
/plugin install assaymark@assaymark
```

Team or Enterprise organizations: **Organization settings > Plugins & skills > Add >
Sync from GitHub** with this repository, or upload a zip of this folder.

## Notice

Risk labels are automated heuristic estimations, not statements of fact, official
evaluations or security advice. A lower label does not mean a server is free of
vulnerabilities, and a higher label does not mean it is malicious.
