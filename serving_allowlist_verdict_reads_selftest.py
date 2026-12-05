"""serving_allowlist_verdict_reads_selftest.py -- hermetic two-pole proof that the
six LIVE serving-verdict reads now honor the operator serving allowlist, mirroring
axis_scores_query_api.get_server_axis_summary (the POSTMORTEM_20261030 fix).

The six reads resolve the current model_version through exactly THREE shared helpers:
  * verdict_breakdown_api._latest_model_version   -> /api/verdict/{id} (PAID) + server_compare (imports it)
  * verdict_axis_detail_api._latest_model_version -> /api/verdict/{id}/detail
  * facet_enum_service.latest_global_model_version-> facets + perspective membership/query + config scan

This test calls the REAL helpers against an in-memory sqlite table carrying an OLDER
allowlisted write and a NEWER off-allowlist write.

  Pole B (RED premise): allowlist OFF (env unset / empty) -> every helper returns the
    NEWEST model_version regardless of allowlist = byte-for-byte today's serving read.
    This is what makes the change a safe default-OFF no-op; it is also the hazard the
    fix exists to gate (the newer off-allowlist write wins on timestamp alone).
  Pole A (GREEN):       allowlist ARMED to the old full version -> every helper EXCLUDES
    the newer off-allowlist write and returns the allowlisted version. Arming the flag
    is now a COMPLETE cutover lever across all six reads, not just get_server_axis_summary.

Control-(a): a degenerate allowlist env ("", "   ", ",") -> serving_model_allowlist()
  returns None (OFF), the helpers fall back to today's read -- never an empty allowlist
  that would serve nothing. Hermetic: no DB server, no network.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import McpLlmAxisScore

OLD_MV = "v5_full_2026-09"       # operator-declared full/servable version (allowlisted in Pole A)
NEW_MV = "v6_experimental_live"  # off-allowlist current-timestamp write (the hazard)
ENV = "SERVING_FULL_MODEL_ALLOWLIST"


def _fresh_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    now = datetime(2026, 12, 5, 9, 0, 0)
    # Two servers x two axes so the per-server helpers and the global helper both have data.
    # Explicit ids: sqlite does not autoincrement a BigInteger PK the way Postgres does.
    _id = 0
    for sid in ("srv-alpha", "srv-beta"):
        for axis in ("security", "privacy"):
            _id += 1
            db.add(McpLlmAxisScore(id=_id, server_id=sid, axis_name=axis, model_version=OLD_MV,
                                   label="low", label_index=0, p_top=0.1,
                                   scored_at=now - timedelta(days=3)))
            _id += 1
            db.add(McpLlmAxisScore(id=_id, server_id=sid, axis_name=axis, model_version=NEW_MV,
                                   label="critical", label_index=3, p_top=0.9,
                                   scored_at=now))  # newest -> wins on timestamp alone
    db.commit()
    return db


def _run():
    from verdict_breakdown_api import _latest_model_version as vb_latest
    from verdict_axis_detail_api import _latest_model_version as vad_latest
    from facet_enum_service import latest_global_model_version as fe_latest

    per_server = [("verdict_breakdown_api._latest_model_version", vb_latest),
                  ("verdict_axis_detail_api._latest_model_version", vad_latest)]

    fails = []

    # --- Pole B: allowlist OFF -> newest (off-allowlist) write wins (today's behavior) ---
    os.environ.pop(ENV, None)
    db = _fresh_db()
    for name, fn in per_server:
        got = fn(db, "srv-alpha")
        if got != NEW_MV:
            fails.append(f"POLE B {name}: OFF should return newest {NEW_MV!r}, got {got!r}")
    got = fe_latest(db)
    if got != NEW_MV:
        fails.append(f"POLE B facet_enum.latest_global: OFF should return newest {NEW_MV!r}, got {got!r}")
    db.close()

    # --- Pole A: allowlist ARMED to OLD_MV -> off-allowlist newer write EXCLUDED ---
    os.environ[ENV] = OLD_MV
    db = _fresh_db()
    for name, fn in per_server:
        got = fn(db, "srv-alpha")
        if got != OLD_MV:
            fails.append(f"POLE A {name}: ARMED should EXCLUDE off-allowlist newer, "
                         f"expect {OLD_MV!r}, got {got!r}")
    got = fe_latest(db)
    if got != OLD_MV:
        fails.append(f"POLE A facet_enum.latest_global: ARMED should return {OLD_MV!r}, got {got!r}")
    db.close()

    # --- Control-(a): degenerate allowlist -> OFF (None), fall back to newest, never serve-nothing ---
    for degenerate in ("", "   ", ","):
        os.environ[ENV] = degenerate
        db = _fresh_db()
        got = fe_latest(db)
        if got != NEW_MV:
            fails.append(f"CONTROL-a {degenerate!r}: degenerate must be OFF (newest {NEW_MV!r}), got {got!r}")
        for name, fn in per_server:
            g = fn(db, "srv-alpha")
            if g != NEW_MV:
                fails.append(f"CONTROL-a {degenerate!r} {name}: must be OFF (newest), got {g!r}")
        db.close()
    os.environ.pop(ENV, None)

    return fails


if __name__ == "__main__":
    fails = _run()
    if fails:
        print("SELF-TEST FAIL")
        for f in fails:
            print("  -", f)
        raise SystemExit(1)
    print("SELF-TEST PASS: 6 live serving-verdict reads honor the allowlist across 3 helpers "
          "(Pole B OFF=newest no-op, Pole A ARMED excludes off-allowlist newer, Control-a degenerate=OFF)")
