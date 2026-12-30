# HELD 2026-12-30: do not promote as built

Gate-green, wrong on real data. The tool rows returned for a requested date come from the previous date; a date before any reading existed returns later readings; and it reports tools added and removed between two detailed readings that are both cut off at the 300-tool cap. Needs the as-of selection and the cap rule fixed in logic.

Found by the promotion gate plus a read-only probe against production data (twin prototypes intake, third builder round). Parked by a guided session; not session-repaired.
