# HELD 2026-12-30: do not promote as built

A name's ledger is meant to lead from a registry name to its server and tool list. Every row of mcp_registry_events has a NULL server_id (33,676 of 33,676 on 2026-12-30), so the server and tools sections are always UNKNOWN, and the 'neighbours' section then lists 200 unrelated names that merely share ecosystem 'none'. The builder's logic also had three defects a session patched while testing (int() on a string server id, a Row read as a model, no router). Unpark when registry events carry server_id and neighbours use a real trait.

Found by the promotion gate plus a read-only probe against production data (twin prototypes intake, third builder round). Parked by a guided session; not session-repaired.
