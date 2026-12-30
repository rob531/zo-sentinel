# HELD 2026-12-30: do not promote as built

Gate-green, wrong on real data. For a request with several servers it picks one read date for everyone, then reports any server with no reading on that exact date as NO_ANONYMOUS_TOOL_LIST even when it has a full tool list on another date (seen: a 490-tool server reported as having none), so real collisions are missed. Needs per-server latest readings.

Found by the promotion gate plus a read-only probe against production data (twin prototypes intake, third builder round). Parked by a guided session; not session-repaired.
