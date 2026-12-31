"""ORM models for the app tier -- the multi-tenant core (orgs/users) + API keys.
Portable column types only (String/DateTime/ForeignKey) so the same DDL runs on
sqlite (dev/CI) and Postgres (deploy).
"""
from __future__ import annotations
from datetime import datetime

from typing import Optional

from sqlalchemy import (String, Text, Integer, BigInteger, Boolean, Float, JSON,
                        DateTime, ForeignKey, UniqueConstraint, func)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class Org(Base):
    __tablename__ = "orgs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class User(Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("email", name="uq_users_email"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    org_id: Mapped[str] = mapped_column(String(64), ForeignKey("orgs.id"), index=True)
    role: Mapped[str] = mapped_column(String(32), default="member")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    # Clerk identity (migration 0011). Nullable: the password and OAuth-stub
    # paths have no Clerk id and must keep working untouched.
    # clerk_synced_via is a NEGATIVE CONTROL, not a label -- see 0011's
    # docstring. A row the nightly reconcile had to create for a signup that
    # is already hours old is the evidence that the webhook did not deliver.
    clerk_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    clerk_synced_via: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    clerk_created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class ApiKey(Base):
    __tablename__ = "api_keys"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(64), ForeignKey("orgs.id"), index=True)
    key_hash: Mapped[str] = mapped_column(String(255))
    label: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


# --- Threat-intel data tables (the registry + SFT scores the app reads). These are
# the app-data tables migrating off the builder's DuckDB onto this Postgres; columns
# mirror the production DuckDB shape for a clean cutover. ---


class McpServerRegistry(Base):
    __tablename__ = "mcp_server_registry"
    server_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[Optional[str]] = mapped_column(String(512))
    registry_source: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    url: Mapped[Optional[str]] = mapped_column(Text)
    description: Mapped[Optional[str]] = mapped_column(Text)
    trust_score: Mapped[Optional[float]] = mapped_column(Float)
    verdict: Mapped[Optional[str]] = mapped_column(String(64))
    verdict_reasoning: Mapped[Optional[str]] = mapped_column(Text)
    confidence: Mapped[Optional[float]] = mapped_column(Float)
    last_assessed: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    first_seen: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    last_scanned: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    scan_count: Mapped[Optional[int]] = mapped_column(Integer, default=0)
    risk_tier: Mapped[Optional[str]] = mapped_column(String(32))
    meta: Mapped[Optional[str]] = mapped_column("metadata", Text)


class McpLlmAxisScore(Base):
    __tablename__ = "mcp_llm_axis_scores"
    __table_args__ = (UniqueConstraint("server_id", "axis_name", "model_version",
                                       name="uq_axis_scores_natural"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    server_id: Mapped[str] = mapped_column(String(128), index=True)
    axis_name: Mapped[str] = mapped_column(String(64))
    label: Mapped[Optional[str]] = mapped_column(String(64))
    label_index: Mapped[Optional[int]] = mapped_column(Integer)
    probs: Mapped[Optional[dict]] = mapped_column(JSON)
    p_top: Mapped[Optional[float]] = mapped_column(Float)
    p_critical: Mapped[Optional[float]] = mapped_column(Float)
    p_danger: Mapped[Optional[float]] = mapped_column(Float)
    escalated: Mapped[Optional[bool]] = mapped_column(Boolean)
    escalated_to: Mapped[Optional[str]] = mapped_column(String(32))
    decision_rule_version: Mapped[Optional[str]] = mapped_column(String(32))
    model_version: Mapped[str] = mapped_column(String(64), index=True)
    adapter_sha256: Mapped[Optional[str]] = mapped_column(String(80))
    scored_at: Mapped[Optional[datetime]] = mapped_column(DateTime, server_default=func.now())


class McpScoreDispute(Base):
    """User-submitted dispute / proposed re-score for an MCP server. Admin-gated;
    short-term this is a feedback record (approve/reject only) -- a later job may
    consume approved disputes into score overrides."""
    __tablename__ = "mcp_score_disputes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    server_id: Mapped[str] = mapped_column(String(128), index=True)
    submitted_by: Mapped[str] = mapped_column(String(128), index=True)
    proposed_overall_risk: Mapped[str] = mapped_column(String(16))
    proposed_axes: Mapped[Optional[dict]] = mapped_column(JSON)
    reason_category: Mapped[str] = mapped_column(String(48))
    explanation: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    admin_note: Mapped[Optional[str]] = mapped_column(Text)
    # The reason for the decision, written to be read by anyone (migration 0020). admin_note stays
    # private to reviewers; only this field is shown on the public dispute routes.
    public_reason: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


class Perspective(Base):
    """Admin-built saved facet filter over the scored registry -- the v1.1
    "Perspectives" unit (deterministic, governable discovery + the trust-diff
    attach point). facet_filters example:
    {"risk_tier": ["HIGH"], "axis:auth_strength": ["WEAK"]}."""
    __tablename__ = "perspectives"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    org_id: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    facet_filters: Mapped[dict] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


class PerspectiveSnapshot(Base):
    """Point-in-time membership {server_id: risk_tier} of a perspective --
    the reference set trust-diff compares against."""
    __tablename__ = "perspective_snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    perspective_id: Mapped[str] = mapped_column(String(64), index=True)
    taken_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    membership: Mapped[Optional[dict]] = mapped_column(JSON)


class PerspectiveEvent(Base):
    """In-app trust-diff notification: one row per membership/tier change
    (entered | left | tier_changed). External connectors stay parked; webhooks
    later consume THESE rows."""
    __tablename__ = "perspective_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    perspective_id: Mapped[str] = mapped_column(String(64), index=True)
    server_id: Mapped[str] = mapped_column(String(128), index=True)
    change_type: Mapped[str] = mapped_column(String(16))
    old_tier: Mapped[Optional[str]] = mapped_column(String(32))
    new_tier: Mapped[Optional[str]] = mapped_column(String(32))
    seen: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class AskCorpusDoc(Base):
    """Ask-MCPLookup lexical corpus: one snippet + field-scoped term index per
    scored server. Rebuilt idempotently by ask_corpus_indexer (content_hash
    short-circuits unchanged rows)."""
    __tablename__ = "ask_corpus_index"
    server_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    snippet: Mapped[Optional[str]] = mapped_column(Text)
    terms: Mapped[Optional[dict]] = mapped_column(JSON)
    content_hash: Mapped[Optional[str]] = mapped_column(String(32))
    indexed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


class VulnAdvisory(Base):
    """A vulnerability advisory ingested from a public feed (OSV / GHSA / NVD).
    Provenance is FIRST-CLASS (THE LINE 2026-07-02: no vuln claim without a
    verifiable source): source_url + fetched_at + feed are non-null contracts."""
    __tablename__ = "vuln_advisories"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)   # e.g. CVE-2025-49596 / GHSA-...
    feed: Mapped[str] = mapped_column(String(16))                   # osv | ghsa | nvd
    summary: Mapped[Optional[str]] = mapped_column(Text)
    severity: Mapped[Optional[str]] = mapped_column(String(16))     # CRITICAL/HIGH/MEDIUM/LOW/UNKNOWN
    ecosystem: Mapped[Optional[str]] = mapped_column(String(32), index=True)  # npm/PyPI/GitHub
    package: Mapped[Optional[str]] = mapped_column(String(256), index=True)
    affected_ranges: Mapped[Optional[dict]] = mapped_column(JSON)   # normalized version ranges
    aliases: Mapped[Optional[dict]] = mapped_column(JSON)           # cross-feed ids
    source_url: Mapped[str] = mapped_column(Text)                   # THE provenance anchor
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    identities: Mapped[Optional[dict]] = mapped_column(JSON)  # precomputed canonical keys for deterministic linkage
    content_hash: Mapped[Optional[str]] = mapped_column(String(32))


class VulnLink(Base):
    """A DETERMINISTIC linkage between an advisory and a registry server
    (exact package/repo identity match -- never fuzzy). Carries match_confidence
    + match_basis so every downstream claim can prove HOW it was linked."""
    __tablename__ = "vuln_links"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    advisory_id: Mapped[str] = mapped_column(String(64), index=True)
    server_id: Mapped[str] = mapped_column(String(128), index=True)
    match_basis: Mapped[str] = mapped_column(String(32))           # repo_exact | package_exact
    match_value: Mapped[str] = mapped_column(String(256))          # the identity that matched
    match_confidence: Mapped[float] = mapped_column(Float)         # 1.0 exact only in v1
    linked_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    __table_args__ = (UniqueConstraint("advisory_id", "server_id", name="uq_advisory_server"),)


class ThreatIntelRef(Base):
    """An OTX pulse reference to one of OUR indicators (a linked CVE or a
    hosting domain). CONTEXT layer over exact vuln links -- never a linkage
    source (THE LINE). Provenance first-class: pulse id/name/created +
    source_url + fetched_at. is_aggregator separates bulk CVE-roundup pulses
    from curated reports."""
    __tablename__ = "threat_intel_refs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    indicator_type: Mapped[str] = mapped_column(String(16), index=True)    # cve | domain
    indicator_value: Mapped[str] = mapped_column(String(256), index=True)
    pulse_id: Mapped[str] = mapped_column(String(64))
    pulse_name: Mapped[Optional[str]] = mapped_column(String(512))
    pulse_created: Mapped[Optional[datetime]] = mapped_column(DateTime)
    is_aggregator: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(16))                        # otx
    source_url: Mapped[str] = mapped_column(Text)                          # THE provenance anchor
    fetched_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    __table_args__ = (UniqueConstraint("indicator_type", "indicator_value",
                                       "pulse_id", name="uq_indicator_pulse"),)


class CadenceJobRun(Base):
    """One row per run of a cadence job (CofC write-path ruling 2026-07-08:
    docs/DECISION_CADENCE_WRITE_PATH_2026_07_08.md). status: running|ok|failed."""
    __tablename__ = "cadence_job_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(16))
    started_at: Mapped[datetime] = mapped_column(DateTime)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    rows_affected: Mapped[Optional[int]] = mapped_column(Integer)
    detail: Mapped[Optional[dict]] = mapped_column(JSON)


class FreshnessStat(Base):
    """One precomputed row per freshness surface (FU-667).

    The heavy corpus aggregates (COUNT over 4.7M scores, the never-scored
    anti-join, the 560k-row registry report) cannot run inside a request budget
    on the 1-vCPU moat PG, and computing them per-worker saturated the PG. A
    single elected worker recomputes each surface on a cadence and writes its
    payload here; every route then reads this one indexed row O(1). `payload` is
    the exact JSON the route serves; `computed_at` makes staleness visible."""
    __tablename__ = "freshness_stats"
    surface: Mapped[str] = mapped_column(String(64), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                  server_default=func.now())
    compute_seconds: Mapped[Optional[float]] = mapped_column(Float)


class McpUnauthAccess(Base):
    """Live-probe EXPOSURE signal, isolated from mcp_llm_axis_scores on purpose: the
    serving overview reads newest-scored_at, so a score row would be a live serving
    change (POSTMORTEM_20261030). This separate table is consumed only via an explicit
    resolver (unauth_access.resolve_unauth_access). unauth_access in
    {OPEN_EXEC, OPEN_BENIGN, OPEN, GATED, UNREACHABLE} (max len 11 -> fits String(16))."""
    __tablename__ = "mcp_unauth_access"
    server_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    url: Mapped[Optional[str]] = mapped_column(Text)
    unauth_access: Mapped[Optional[str]] = mapped_column(String(16))
    source: Mapped[Optional[str]] = mapped_column(String(40))
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),
                                                           server_default=func.now())


class McpListingHistory(Base):
    """A later harvest saw this server's listing differ from the registry row (migration 0021).
    The registry row is never updated by the importer, so it stays the listing that was scored;
    a row here is how a page can say "the listing has changed since this was rated". Append-only.
    Writer: harvest/sprint_import.py. Reader: app/public_pages.load_public_view. Display only."""
    __tablename__ = "mcp_listing_history"
    __table_args__ = (UniqueConstraint("server_id", "listing_sha256", name="uq_listing_history_state"),)
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True,
                                    autoincrement=True)
    server_id: Mapped[str] = mapped_column(String(128), index=True)
    listing_sha256: Mapped[str] = mapped_column(String(64))
    name: Mapped[Optional[str]] = mapped_column(String(512))
    registry_source: Mapped[Optional[str]] = mapped_column(String(64))
    url: Mapped[Optional[str]] = mapped_column(Text)
    description: Mapped[Optional[str]] = mapped_column(Text)
    changed_fields: Mapped[Optional[str]] = mapped_column(String(64))
    lane: Mapped[Optional[str]] = mapped_column(String(32))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class McpVerdictEditLog(Base):
    """One row per change made through PUT /servers/{id}/verdict (migration 0024): who, when, and
    the fields before and after. Append-only. Written in the same transaction as the change, so a
    change that cannot be recorded is not made. Writer: server_verdict_router. No page reads it."""
    __tablename__ = "mcp_verdict_edit_log"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True,
                                    autoincrement=True)
    server_id: Mapped[str] = mapped_column(String(128), index=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    org_id: Mapped[Optional[str]] = mapped_column(String(64))
    old_values: Mapped[Optional[dict]] = mapped_column(JSON)
    new_values: Mapped[Optional[dict]] = mapped_column(JSON)
    edited_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class McpToolListSnapshot(Base):
    """One tool as read from a server on one date (migration 0022). Append-only, starts empty.
    Writer: the twin-source loader (owner DSN, separate change). Readers: twin services. No tier
    or score reads it."""
    __tablename__ = "mcp_tool_list_snapshots"
    __table_args__ = (UniqueConstraint("server_id", "read_date", "tool_name", name="uq_tool_list_snapshot"),)
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True,
                                    autoincrement=True)
    server_id: Mapped[str] = mapped_column(String(128), index=True)
    read_date: Mapped[str] = mapped_column(String(10), index=True)
    tool_name: Mapped[str] = mapped_column(String(256))
    title: Mapped[Optional[str]] = mapped_column(String(512))
    description: Mapped[Optional[str]] = mapped_column(Text)
    param_names: Mapped[Optional[list]] = mapped_column(JSON)
    annotations: Mapped[Optional[dict]] = mapped_column(JSON)
    tool_sha256: Mapped[Optional[str]] = mapped_column(String(64))
    source: Mapped[Optional[str]] = mapped_column(String(64))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class McpHandshakeReading(Base):
    """A server's initialize and tools/list answer on one date (migration 0022). Starts empty."""
    __tablename__ = "mcp_handshake_readings"
    __table_args__ = (UniqueConstraint("server_id", "read_date", name="uq_handshake_reading"),)
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True,
                                    autoincrement=True)
    server_id: Mapped[str] = mapped_column(String(128), index=True)
    read_date: Mapped[str] = mapped_column(String(10), index=True)
    init_status: Mapped[Optional[int]] = mapped_column(Integer)
    tools_status: Mapped[Optional[int]] = mapped_column(Integer)
    protocol_version: Mapped[Optional[str]] = mapped_column(String(32))
    server_name: Mapped[Optional[str]] = mapped_column(String(256))
    server_version: Mapped[Optional[str]] = mapped_column(String(128))
    instructions: Mapped[Optional[str]] = mapped_column(Text)
    capabilities: Mapped[Optional[dict]] = mapped_column(JSON)
    www_auth: Mapped[Optional[str]] = mapped_column(Text)
    tool_count: Mapped[Optional[int]] = mapped_column(Integer)
    tools_sha256: Mapped[Optional[str]] = mapped_column(String(64))
    source: Mapped[Optional[str]] = mapped_column(String(64))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class McpRegistryEvent(Base):
    """A publish seen in a registry: one row per (registry_name, version) (migration 0022).
    Not the same as mcp_listing_history, which records a changed listing of a rated server."""
    __tablename__ = "mcp_registry_events"
    __table_args__ = (UniqueConstraint("registry_name", "version", name="uq_registry_event"),)
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True,
                                    autoincrement=True)
    registry_name: Mapped[str] = mapped_column(String(512))
    version: Mapped[str] = mapped_column(String(128), server_default="")
    server_id: Mapped[Optional[str]] = mapped_column(String(128), index=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), index=True)
    remote_host: Mapped[Optional[str]] = mapped_column(String(255), index=True)
    remote_path: Mapped[Optional[str]] = mapped_column(Text)
    registry_type: Mapped[Optional[str]] = mapped_column(String(32))
    ecosystem: Mapped[Optional[str]] = mapped_column(String(32))
    package: Mapped[Optional[str]] = mapped_column(String(512))
    source: Mapped[Optional[str]] = mapped_column(String(64))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class McpPackageProvenance(Base):
    """Listing -> repository -> package trail for one server's package (migration 0022)."""
    __tablename__ = "mcp_package_provenance"
    __table_args__ = (UniqueConstraint("server_id", "ecosystem", "package", name="uq_package_provenance"),)
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True,
                                    autoincrement=True)
    server_id: Mapped[str] = mapped_column(String(128), index=True)
    ecosystem: Mapped[str] = mapped_column(String(32), server_default="")
    package: Mapped[str] = mapped_column(String(512), server_default="")
    package_version: Mapped[Optional[str]] = mapped_column(String(128))
    listing_url: Mapped[Optional[str]] = mapped_column(Text)
    repo_url: Mapped[Optional[str]] = mapped_column(Text)
    attestation: Mapped[Optional[str]] = mapped_column(String(32))
    trail: Mapped[Optional[dict]] = mapped_column(JSON)
    source: Mapped[Optional[str]] = mapped_column(String(64))
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ServerIdentity(Base):
    """One canonical identity per server across directory listings (0018).
    Written by tools/canonical/identity_sync.py; read by app/identity.py."""
    __tablename__ = "server_identity"
    server_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    base_key: Mapped[str] = mapped_column(String(700), index=True)
    identity_key: Mapped[str] = mapped_column(String(900), index=True)
    identity_class: Mapped[str] = mapped_column(String(32))
    canonical_server_id: Mapped[str] = mapped_column(String(128), index=True)
    rule: Mapped[str] = mapped_column(String(32))
    set_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), server_default=func.now())
