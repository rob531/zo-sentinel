# HELD 2026-12-30: do not promote as built

The logic does not tie anything out. It returns the stored rows and sets status CHANGED whenever any data exists (its own docstring says it never emits UNCHANGED), and it ignores read_date. Two earlier builds of this unit returned replies of 42 MB and 14.7 MB. Needs a real design for which statements are compared with which evidence.

Found by the promotion gate plus a read-only probe against production data (twin prototypes intake, third builder round). Parked by a guided session; not session-repaired.
