#!/usr/bin/env python3
"""
escalation.py v0.9 -- unified inference ladder for ZO-Sentinel.

v0.9 (2026-05-30): Complexity-routed start tiers + model->task mapping.
  Until now every TASK_START_TIER entry was 0 and the ladder_shim flattened
  every request to task_type="builder", so EVERY goose build started (and,
  since MiniMax always returns non-empty, ended) at rung 0 -- the 16-rung
  ladder was dead weight. Added builder_{low,medium,high,critical} start tiers
  (0 / 1 / 10 / 14) and MODEL_TASK_MAP + task_for_model() so goose_runner can
  route a harder directive to a HIGHER rung via its recipe's GOOSE_MODEL alias
  (zo-ladder-{low,medium,high,critical}). Fully back-compatible: unknown/legacy
  model ids -> "builder" -> rung 0, so existing callers are unchanged. The
  escalation success test (text or tool_calls) is unchanged -- this only moves
  the START rung, it does not add a quality gate (see ladder_quality follow-on).

v0.8 (2026-04-30): Gemma 3 rungs added.
  Empirical evidence from gemma_probe v1.1 (gemma_20260430T155105Z.json):
    - 4 Gemma 3 models REACHABLE via Pixel RcGeminiAPIKey, free tier:
      gemma-3-4b-it (2.1s), gemma-3-12b-it (1.7s), gemma-3-27b-it (2.9s),
      gemma-4-31b-it (32s but produces non-code reasoning output -- skipped)
    - Gemma 4 26b-a4b times out reliably -- skipped
    - Gemma 4 31b produces 'Role: ... Constraint 1: ...' reasoning text
      instead of code despite system prompt -- skipped
    - Critical payload format gap: Gemma REJECTS systemInstruction field
      (HTTP 400 across the board); requires system inlined into user
      prompt. Existing Gemini adapter sends systemInstruction.

  CHANGES vs v0.7:
    1. _call_gemini_direct now branches on model_id prefix. If 'gemma-',
       inlines system into user prompt (no systemInstruction field).
       Gemini models behave exactly as before.
    2. LADDER inserts 3 Gemma 3 rungs at positions 7-9, between the last
       Gemini-direct rung and the first Zo-routed rung. Order: 12B (fastest),
       4B (smallest), 27B (largest reliable). Position chosen so Gemma
       acts as a free fallback breadth between Gemini direct and Zo paid.
    3. Other rungs renumbered: Zo-free now 10-11, Zo-subscriber 12-15.
    4. Gemma rungs use rpm_limit=15 conservatively. Google AI Studio's
       documented Gemma rate limits are higher (15-30 RPM depending on
       model) but conservative is correct on first deployment.

  WHY GEMMA AT POSITION 7-9 (NOT EARLIER):
    - Gemma is small (4B-27B params) compared to Gemini Flash (~70B
      effective). Lower quality on hard prompts.
    - But Gemma is FAST (1.7-2.9s) and FREE.
    - Right place: when MiniMax + 6 Gemini variants ALL fail, Gemma is the
      next-cheapest option before burning Zo paid credit.

  WHAT IS NOT CHANGED:
    - TASK_START_TIER unchanged (all start at rung 0 = MiniMax)
    - Rate limiter, budget tracker, _log_call unchanged
    - ask() signature unchanged
    - max_tokens defaulting -- still 4096
    - All existing strippers (_strip_reasoning_preamble, _strip_code_fences)
      apply uniformly to Gemma output

  VALIDATION PATH:
    - In production: builder/wisdom_synth typically land on rung 0 (MiniMax)
      and never reach Gemma. To force-test, drop a request that exhausts
      MiniMax + Gemini (e.g. set TASK_START_TIER for some test task to 7).
    - The escalation logger writes per-call telemetry to mesh_memory; first
      Gemma call surfaces there if it ever happens. The Gemma rungs are
      INSURANCE, not primary traffic.

v0.7 (2026-04-30): Lifted fence-strip from zo_sentinel_builder.py to
  complete the parity story.
v0.6 (2026-04-29): Lifted reasoning-strip apparatus from builder.py.
  MiniMax adapter restored reasoning_split=True. Gemini adapter
  added responseMimeType='text/plain'.
v0.5 (2026-04-28): wisdom_synthesis start tier 9 -> 0 to dodge Zo
  paid-tier 402 Payment Required and use free MiniMax direct first.
v0.4 (2026-04-23): MiniMax adapter removed reasoning_split (regression
  fixed in v0.6). Inline <think> stripping kept as belt-and-suspenders.
v0.3 (2026-04-23): Corrected Gemini model IDs from live models endpoint.
v0.2 (2026-04-23): Fixed MiniMax URL (minimaxi.com -> minimax.io).
v0.1 (2026-04-22): Initial build.
"""

import os
import sys
import json
import re
import ast
import logging
import textwrap
import time
import uuid
from collections import deque
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Optional
import rung_quota


# FU-123 (2026-07-27): this logger did not exist, and NOTHING in this module
# defined or imported one -- while `log.warning(...)` was called from all three
# tool-call salvage branches of _call_openai_compatible, inside that function's
# blanket `except Exception`. So the salvages inverted: the moment one SUCCEEDED
# in recovering the architect's proposal, the log line raised
# NameError: name 'log' is not defined, the handler swallowed it, and the turn
# returned an ERROR -- which the ladder reads as a dead rung and rotates.
# A salvage that fails is a dropped call; a salvage that fails ONLY WHEN IT
# WORKS is a rung rotation, a NON-CONVERGENCE line, and eventually a STARVATION
# FLOOR asking a human to extend the spec. PR #1635 shipped three working
# parsers behind an exception that guaranteed none of them could ever deliver.
log = logging.getLogger("escalation")


# ---------------------------------------------------------------------------
# REASONING-MODE STRIPPER (lifted verbatim from zo_sentinel_builder.py
# 2026-04-21). Same docstring/code as v0.7.
# ---------------------------------------------------------------------------

# LLM-payload sanitizers now live in minimax_utils.py (the canonical, consolidated
# copy -- byte-identical logic). Imported under the existing private names so every
# call site in this module is unchanged. minimax_utils is stdlib-only and ships in
# the same package, so this import is safe even on the build-critical ladder path.
from minimax_utils import (  # noqa: E402
    strip_reasoning as _strip_reasoning_preamble,
    strip_code_fences as _strip_code_fences,
    normalize as _normalize_response,
    _REASONING_CLOSED_RX, _REASONING_OPEN_RX, _CODE_START_MARKERS,
)


# ---------------------------------------------------------------------------
# Ladder spec
# ---------------------------------------------------------------------------

@dataclass
class ModelSpec:
    backend: str
    model_id: str
    context_window: int
    rpm_limit: int
    cost_priority: float
    label: str
    base_url: str = ""        # for openai_compatible rungs
    key_env: str = ""         # env var holding the API key
    extra_params: dict = field(default_factory=dict)  # provider-specific tuning
    enabled: bool = True       # False = pruned (skipped at runtime, index-safe)
    tool_capable: bool = True  # False = text-only; skipped when caller passes tools
                                                       # (e.g. gpt-oss reasoning_effort)
    key_optional: bool = False # True = a local/keyless rung (e.g. tower Ollama);
                               # a missing key_env is NOT fatal -- the adapter sends a
                               # dummy bearer (Ollama ignores Authorization). Cloud rungs
                               # keep the default False so their key guard is unchanged.


LADDER = [
    # Tier 0 -- MiniMax direct, flat $10/mo
    # NOTE (checked 2026-12-31): MiniMax retired M2.7/M2.5. On the subscription key
    # the old NAME still works and the response echoes "MiniMax-M2.7", but the model
    # answering identifies itself as MiniMax-M3.1-Flash (plan-side reroute since
    # 2026-10-19 per public reports). The id is kept so logs, quota keys and the
    # shadow corpus stay continuous; read "MiniMax-M2.7" in them as M3.1 Flash.
    ModelSpec("minimax_direct", "MiniMax-M2.7",                   205_000, 60, 0.0,
              "MiniMax-M2.7 name, served by M3.1 Flash (direct, flat $10/mo)", key_env="MINIMAX_API_KEY"),

    # Tier 0b -- MiniMax M3 direct (stronger coder; same key, 200 RPM). The pinned
    # builder for complexity=medium (builder_medium starts HERE) -- a MiniMax
    # primary so it returns non-empty and does NOT escalate mid-build (#73); 429s
    # back off + retry the same rung (see _call_minimax_direct).
    ModelSpec("minimax_direct", "MiniMax-M3",                     205_000, 200, 0.0,
              "MiniMax M3 (direct, stronger coder, 200 RPM)", key_env="MINIMAX_API_KEY"),

    # Tier 1a -- Gemini stable free-tier (confirmed RPM allocations)
    ModelSpec("gemini_direct",  "gemini-2.5-flash-lite",        1_000_000, 10, 0.0,
              "Gemini 2.5 Flash Lite (free, ~10 RPM) -- CONFIRMED"),
    ModelSpec("gemini_direct",  "gemini-2.0-flash-lite",        1_000_000, 30, 0.0,
              "Gemini 2.0 Flash Lite (free, ~30 RPM)", enabled=False),  # EOL/instant-429
    ModelSpec("gemini_direct",  "gemini-2.5-flash",             1_000_000, 10, 0.0,
              "Gemini 2.5 Flash (free, ~10 RPM)"),
    ModelSpec("gemini_direct",  "gemini-2.0-flash",             1_000_000, 15, 0.0,
              "Gemini 2.0 Flash (free, ~15 RPM)", enabled=False),  # EOL/instant-429

    # Tier 1b -- Gemini preview (may be 0 RPM on free tier, fall through gracefully)
    ModelSpec("gemini_direct",  "gemini-3.1-flash-lite-preview", 1_000_000, 15, 0.0,
              "Gemini 3.1 Flash Lite Preview (15 RPM if quota granted)"),
    ModelSpec("gemini_direct",  "gemini-3-flash-preview",        1_000_000,  5, 0.0,
              "Gemini 3 Flash Preview (5 RPM if quota granted)"),

    # Tier 1c -- Gemma 3 direct via same Pixel key (NEW v0.8)
    # Confirmed reachable via gemma_probe v1.1 2026-04-30. Each requires
    # gemma-format payload (no systemInstruction); adapter detects by prefix.
    # Order: 12B fastest, 4B smallest, 27B largest reliable.
    ModelSpec("gemini_direct",  "gemma-3-12b-it",                  128_000, 15, 0.0,
              "Gemma 3 12B Instruct (free, 1.7s, 128K ctx)", tool_capable=False, enabled=False),  # 404 2026-09-06
    ModelSpec("gemini_direct",  "gemma-3-4b-it",                   128_000, 15, 0.0,
              "Gemma 3 4B Instruct (free, 2.1s, 128K ctx)", tool_capable=False, enabled=False),  # 404 2026-09-06
    ModelSpec("gemini_direct",  "gemma-3-27b-it",                  128_000, 15, 0.0,
              "Gemma 3 27B Instruct (free, 2.9s, 128K ctx)", tool_capable=False, enabled=False),  # 404 2026-09-06

    # Tier 2 -- Zo free models
    ModelSpec("zo_routed", "zo:openai/gpt-5.4-mini",             400_000, 60, 0.0,
              "GPT-5.4 mini (Zo free, 400K ctx)", tool_capable=False),
    ModelSpec("zo_routed", "zo:zai/glm-5",                       203_000, 60, 0.0,
              "GLM-5 (Zo free)", tool_capable=False),

    # Tier 3 -- Zo subscriber (burns Zo credits)
    ModelSpec("zo_routed", "zo:google/gemini-3.1-pro-preview",   1_000_000, 60, 1.0,
              "Gemini 3.1 Pro (Zo sub, 1.0x)", tool_capable=False),
    ModelSpec("zo_routed", "zo:openai/gpt-5.4",                  1_000_000, 60, 1.1,
              "GPT-5.4 (Zo sub, 1.1x)", tool_capable=False),
    ModelSpec("zo_routed", "zo:anthropic/claude-sonnet-4-5",     1_000_000, 60, 2.1,
              "Sonnet 4.5 (Zo sub, 2.1x)", tool_capable=False),
    ModelSpec("zo_routed", "zo:anthropic/claude-opus-4-7",       1_000_000, 60, 3.0,
              "Opus 4.7 (Zo sub, 3.0x)", tool_capable=False),

    # Tier 4 -- NVIDIA NIM (free dev credits; OpenAI SDK-compatible; tool-capable).
    # APPENDED LAST so it never shifts the index-based TASK_START_TIER map. Reached
    # on demand via GOOSE_MODEL=zo-ladder-nvidia (task "builder_nvidia"); NOT in the
    # default builder path until promoted. Model overridable via NVIDIA_BUILD_MODEL.
    # Uses the generic openai_compatible adapter (base_url + key_env on the spec).
    ModelSpec("openai_compatible",
              os.environ.get("NVIDIA_BUILD_MODEL", "mistralai/mistral-nemotron"),
              131_000, 40, 0.0,
              "NVIDIA NIM (free credits, OpenAI-compat, tool-calling)",
              base_url="https://integrate.api.nvidia.com/v1", key_env="NVIDIA_API_KEY"),

    # Tier 4b -- Cerebras (free ~14.4k req/day, no card; OpenAI-compatible; very
    # high tok/s). gpt-oss-120b supports function/parallel tool calling -> can drive
    # goose. Opt-in via GOOSE_MODEL=zo-ladder-cerebras (task builder_cerebras); NOT
    # in the default path until promoted. Model overridable via CEREBRAS_BUILD_MODEL.
    ModelSpec("openai_compatible",
              os.environ.get("CEREBRAS_BUILD_MODEL", "gpt-oss-120b"),
              131_072, 30, 0.0,
              "Cerebras gpt-oss-120b (free ~14.4k rpd, OpenAI-compat, tool-calling)",
              base_url="https://api.cerebras.ai/v1", key_env="CEREBRAS_API_KEY",
              extra_params={"reasoning_effort": "medium"}),

    # Tier 4c -- Mistral La Plateforme (free tier; OpenAI-compatible; Codestral is a
    # coding-specialist with tool-calling). Opt-in via GOOSE_MODEL=zo-ladder-mistral
    # (task builder_mistral). Model overridable via MISTRAL_BUILD_MODEL.
    ModelSpec("openai_compatible",
              os.environ.get("MISTRAL_BUILD_MODEL", "codestral-latest"),
              256_000, 30, 0.0,
              "Mistral Codestral (free tier, OpenAI-compat, tool-calling)",
              base_url="https://api.mistral.ai/v1", key_env="MISTRAL_API_KEY"),

    # Tier 4d -- Groq (free tier ~14.4k req/day; OpenAI-compatible; extreme tok/s;
    # tool-calling). Opt-in via GOOSE_MODEL=zo-ladder-groq (task builder_groq).
    # Model overridable via GROQ_BUILD_MODEL (Groq also serves openai/gpt-oss-120b).
    ModelSpec("openai_compatible",
              os.environ.get("GROQ_BUILD_MODEL", "openai/gpt-oss-120b"),
              131_000, 30, 0.0,
              "Groq gpt-oss-120b (free ~14.4k rpd, OpenAI-compat, tool-calling; llama-3.3-70b 404 2026-09-06)",
              base_url="https://api.groq.com/openai/v1", key_env="GROQ_API_KEY"),

    # ============================= TWO-TIER ROUTING =========================
    # The ladder now has an explicit FREE FLOOR (the tower RTX 3060, local
    # Ollama) and an ADVANCED CEILING (a capable cloud synthesizer via the
    # already-stored OpenRouter key). Both use the generic openai_compatible
    # adapter -- base_url + key_env on the spec, no adapter change (the adapter
    # already honours arbitrary base_url + key_env, see _call_openai_compatible).
    # APPENDED LAST so they never shift the index-based TASK_START_TIER map.

    # Tier 5 -- FREE FLOOR: tower RTX 3060, local Ollama (OpenAI-compatible).
    # The cheapest routine/low-complexity rung (cost_priority 0.0). GATED OFF by
    # default (TOWER_OLLAMA_ENABLED unset) because the endpoint is firewall-
    # blocked until a separate Tailscale admin step -- so this PR is INERT until
    # the flag is set AND the endpoint is reachable. With the flag unset the rung
    # is enabled=False (pruned at runtime, index-safe) and behaviour is identical
    # to today: the ladder's existing fallthrough already gives tower-down ->
    # cloud. Ollama ignores Authorization; key_env defaults to a dummy so the
    # adapter's `if not key` guard passes.
    #
    # PROXY (2026-10-23): zocompute (the Modal container the ladder runs in) runs
    # Tailscale in USERSPACE-NETWORKING mode -- it reaches tailnet peers (the tower
    # 3060 at 100.95.8.71) ONLY through a local SOCKS5/HTTP proxy, NOT by dialing the
    # tailnet IP directly. So THIS rung's HTTP call must go through that proxy;
    # VERIFIED working: curl --socks5-hostname localhost:1055 http://100.95.8.71:11434
    # returns a real hermes3:8b completion. Carried on extra_params["proxy"] (env
    # TOWER_OLLAMA_PROXY, default socks5h://localhost:1055 -- the h variant resolves
    # DNS proxy-side, harmless for a bare IP). _call_openai_compatible applies it
    # ONLY when a rung specifies it, so CLOUD rungs (no proxy) are unaffected --
    # they still go direct to the internet. socks5h:// needs PySocks (declared in
    # app/requirements.txt as requests[socks]).
    ModelSpec("openai_compatible",
              "hermes3:8b",
              8_192, 60, 0.0,
              "Tower RTX 3060 Ollama hermes3:8b (FREE floor, local; flag-gated)",
              base_url=os.environ.get("TOWER_OLLAMA_BASE_URL",
                                      "http://100.95.8.71:11434/v1"),
              key_env="TOWER_OLLAMA_API_KEY",
              key_optional=True,   # local Ollama: no real key needed (see adapter)
              extra_params={"num_ctx": 8192,
                            "proxy": os.environ.get("TOWER_OLLAMA_PROXY",
                                                    "socks5h://localhost:1055")},
              enabled=(os.environ.get("TOWER_OLLAMA_ENABLED", "") not in
                       ("", "0", "false", "False", "no", "NO"))),

    # Tier 6 -- ADVANCED CEILING: BEAM / Reflection, the capable cloud
    # synthesizer, via OpenRouter (OPENROUTER_API_KEY already in the native
    # store, hydrated by ladder_shim). Ranked ABOVE the floor for HARD synthesis:
    # hard/synthesis task types START here (see TASK_START_TIER builder_high /
    # builder_critical / wisdom_synthesis). cost_priority 2.5 marks it a paid
    # rung so only PAID_OK_TASKS reach it via the normal failover tail; the
    # start-tier map is what actually routes hard work here first.
    ModelSpec("openai_compatible",
              "reflection/Beam-1.0-501B-A23B",
              256_000, 60, 2.5,
              "BEAM/Reflection 501B-A23B (advanced ceiling, OpenRouter, capable synthesizer)",
              base_url="https://openrouter.ai/api/v1", key_env="OPENROUTER_API_KEY"),

    # Tier 7 -- LOCAL $0 CODING rung: tower RTX 3060, local Ollama serving
    # qwen2.5-coder:14b (OpenAI-compatible). A code-specialist $0 option for
    # LIGHTER coding task types (the new `code_local` task type starts HERE and
    # the ladder falls THROUGH to MiniMax/cloud if the local rung is off or the
    # tower is unreachable/busy). It does NOT touch where builder/builder_high/
    # builder_critical start -- MiniMax remains the default builder start tier.
    # APPENDED LAST so it never shifts the index-based TASK_START_TIER map
    # (0..20) or the floor/ceiling indices (21/22).
    #
    # GATED OFF by default (TOWER_CODER_ENABLED unset) -> enabled=False -> pruned
    # at runtime (index-safe), behaviour byte-identical to today.
    #
    # PROXY: reaches the tower 3060 (100.95.8.71) over zocompute's userspace
    # Tailscale SOCKS proxy, same as the hermes floor rung. Carried on
    # extra_params["proxy"]; _call_openai_compatible applies it ONLY for a rung
    # that sets one, so cloud rungs are unaffected.
    #
    # FAIL-GRACEFUL TIMEOUT: a SHORT per-request timeout (extra_params["timeout"],
    # env TOWER_CODER_TIMEOUT, default 50s) so if the tower is unreachable, busy
    # with scoring, or the model is loading/hung, the adapter returns promptly
    # (ConnectionError / ReadTimeout) and the ladder ESCALATES to the next rung
    # (MiniMax -> cloud). The local rung must NEVER block the builder. Cloud rungs
    # keep their existing 240s timeout (they do not set extra_params["timeout"]).
    #
    # CLEAN SYNTAX OUTPUT: the builder consumes CODE, not prose. extra_params
    # carries code_only=True (+ a system directive prepended in the adapter) so
    # the response is reduced to just the fenced code block(s): any
    # reasoning_content / <think> block + surrounding prose is stripped. This
    # post-processing is rung-local (keyed off extra_params["code_only"]) -- it
    # never alters cloud rungs' outputs.
    ModelSpec("openai_compatible",
              "qwen2.5-coder:14b",
              32_768, 60, 0.0,
              "Tower RTX 3060 Ollama qwen2.5-coder:14b (LOCAL $0 coder, flag-gated)",
              base_url=os.environ.get("TOWER_CODER_BASE_URL",
                                      "http://100.95.8.71:11434/v1"),
              key_env="TOWER_CODER_API_KEY",
              key_optional=True,   # local Ollama: no real key needed (see adapter)
              extra_params={"num_ctx": 32768,
                            "code_only": True,
                            "timeout": float(os.environ.get(
                                "TOWER_CODER_TIMEOUT", "50")),
                            "proxy": os.environ.get("TOWER_OLLAMA_PROXY",
                                                    "socks5h://localhost:1055")},
              enabled=(os.environ.get("TOWER_CODER_ENABLED", "") not in
                       ("", "0", "false", "False", "no", "NO"))),
]

TASK_START_TIER = {
    "directive_gen":     0,
    "builder":           0,
    "generate":          0,
    "signal_enrichment": 0,
    "classification":    0,
    "wisdom_synthesis":  0,
    "default":           0,
    "embedding":        -1,
    # --- Complexity-routed builder tiers --------------------------------------
    # goose_runner picks a recipe / model alias per directive complexity; the
    # ladder_shim maps that alias to one of these task types so a HARDER
    # directive STARTS higher up the ladder instead of every build flattening
    # to rung 0 (MiniMax). Cost-ordered: prefer free rungs, escalate on failure.
    #   rung 0  = MiniMax M2.7 (free, flat)
    #   rung 1  = MiniMax M3 (free, flat, 200 RPM -- stronger coder)
    #   rung 2  = Gemini 2.5 flash-lite (free, 1M ctx)
    #   rung 11 = zo:openai/gpt-5.4-mini (free, strong)
    #   rung 15 = zo:anthropic/claude-sonnet-4-5 (PAID; explicit opt-in only)
    "builder_low":       0,
    "builder_medium":    1,
    "builder_high":     11,
    "builder_critical": 15,
    "builder_nvidia":   17,   # NVIDIA NIM rung; opt-in capacity/quality
    "builder_cerebras": 18,   # Cerebras gpt-oss-120b rung; opt-in capacity (free, fast)
    "builder_mistral":  19,   # Mistral Codestral rung; opt-in capacity (free, coder)
    "builder_groq":     20,   # Groq llama-3.3-70b rung; opt-in capacity (free, fastest)
    # rung 21 = FREE FLOOR  (tower RTX 3060 Ollama hermes3:8b; flag-gated below)
    # rung 22 = ADVANCED CEILING (BEAM/Reflection via OpenRouter; keyed)
    # rung 23 = LOCAL $0 CODER (tower RTX 3060 qwen2.5-coder:14b; flag-gated below)
    #
    # LIGHTER CODING tasks start on the local $0 coder when it is enabled, and
    # fall THROUGH to MiniMax/cloud otherwise (additive -- does NOT displace the
    # MiniMax builder start tiers above). Baseline (coder off) = rung 0 (MiniMax),
    # so with the flag unset `code_local` behaves exactly like a plain builder.
    "code_local":        0,
}

# Index of the three appended rungs in LADDER (APPENDED LAST, so these are stable
# and the existing index-based TASK_START_TIER entries 0..20 never shift).
_FLOOR_RUNG = 21     # tower RTX 3060 Ollama hermes3:8b (FREE floor)
_CEILING_RUNG = 22   # BEAM/Reflection via OpenRouter (ADVANCED ceiling)
_CODER_RUNG = 23     # tower RTX 3060 qwen2.5-coder:14b (LOCAL $0 coder)

# Baseline (today's) start tiers for the task types the two-tier routing may
# rewrite -- so apply_two_tier_routing() is idempotent and can RESTORE the
# baseline when a flag/key is cleared (important for tests + re-hydration).
_BASELINE_START = {t: TASK_START_TIER[t] for t in
                   ("builder_low", "generate", "signal_enrichment",
                    "classification", "builder_high", "builder_critical",
                    "wisdom_synthesis", "code_local")}

# Cost gate: which task types may spend on PAID rungs (cost_priority > 0).
# Everything else is HARD-capped to the free rungs (0-11) -- a non-critical build
# never burns paid Zo credit even if all its free rungs fail (it just exhausts
# and the caller falls back), instead of cascading into gpt-5.4 / sonnet / opus.
# Env-tunable (comma-separated task types). Default: only builder_critical.
PAID_OK_TASKS = {t.strip() for t in
                 os.environ.get("LADDER_PAID_OK_TASKS", "builder_critical").split(",")
                 if t.strip()}
_PAID_OK_BASELINE = frozenset(PAID_OK_TASKS)


def _tower_floor_enabled() -> bool:
    """True iff TOWER_OLLAMA_ENABLED is set to a truthy value. Read at call time
    so re-hydration (ladder_shim) and tests see the current env."""
    return os.environ.get("TOWER_OLLAMA_ENABLED", "") not in (
        "", "0", "false", "False", "no", "NO")


def _tower_coder_enabled() -> bool:
    """True iff TOWER_CODER_ENABLED is set to a truthy value. Read at call time
    so re-hydration (ladder_shim) and tests see the current env. The local $0
    qwen coder rung is pruned off (fail-graceful) whenever this is false."""
    return os.environ.get("TOWER_CODER_ENABLED", "") not in (
        "", "0", "false", "False", "no", "NO")


def apply_two_tier_routing():
    """(Re)apply the fail-graceful two-tier routing from the CURRENT env.

    Idempotent and reversible: with the FLOOR flag unset AND no OpenRouter key,
    TASK_START_TIER + PAID_OK_TASKS + the floor rung's `enabled` are RESTORED to
    today's baseline -> behaviour is byte-identical to before this change. Called
    at import (direct callers that set env first) and again by ladder_shim after
    key hydration (OPENROUTER_API_KEY is hydrated AFTER escalation is imported).

      FLOOR  (tower 3060): when enabled, routine/low-complexity build + judge
      work STARTS on the free local floor (rung 21). The rung itself is only
      enabled when the flag is set, so ask() prunes it and falls through to
      cloud whenever the endpoint is not meant to be live.

      CEILING (BEAM/Reflection): when OPENROUTER_API_KEY is present, HARD
      synthesis task types START at/above the ceiling (rung 22), and are allowed
      to spend there. The existing frontier rungs are KEPT -- failover still
      cascades through them.
    """
    floor_on = _tower_floor_enabled()
    ceiling_on = bool(os.environ.get("OPENROUTER_API_KEY"))
    coder_on = _tower_coder_enabled()

    # Floor + coder rungs are live only while their flag is on (fail-graceful:
    # pruned off -> ask() falls through to MiniMax/cloud exactly as today).
    LADDER[_FLOOR_RUNG].enabled = floor_on
    LADDER[_CODER_RUNG].enabled = coder_on

    # Start-tier rewrites, always from the frozen baseline so this is reversible.
    for _t, _base in _BASELINE_START.items():
        TASK_START_TIER[_t] = _base
    if floor_on:
        for _t in ("builder_low", "generate", "signal_enrichment", "classification"):
            TASK_START_TIER[_t] = _FLOOR_RUNG
    if ceiling_on:
        for _t in ("builder_high", "builder_critical", "wisdom_synthesis"):
            TASK_START_TIER[_t] = _CEILING_RUNG
    # LIGHTER coding work starts on the local $0 coder when enabled; ADDITIVE --
    # this only moves the dedicated `code_local` task type, NOT the MiniMax
    # builder start tiers (builder/builder_low/_medium/_high/_critical untouched).
    # With the flag off, `code_local` stays at its baseline (rung 0 = MiniMax),
    # and the failover tail still reaches the coder rung IF it were ever enabled.
    if coder_on:
        TASK_START_TIER["code_local"] = _CODER_RUNG

    # Paid-spend gate: when the ceiling is keyed, the hard-synthesis tasks routed
    # there must be allowed to spend (else the ceiling start-tier is cost-gated
    # dead). Always rebuilt from the frozen baseline so clearing the key restores
    # it. An explicit LADDER_PAID_OK_TASKS override is preserved by union.
    PAID_OK_TASKS.clear()
    PAID_OK_TASKS.update(_PAID_OK_BASELINE)
    if ceiling_on:
        PAID_OK_TASKS.update({"builder_high", "wisdom_synthesis"})


# Apply once at import for callers that set env BEFORE importing escalation.
apply_two_tier_routing()

# Maps the OpenAI `model` field a caller (Goose, via GOOSE_MODEL per recipe)
# sends through the ladder_shim to one of the task types above. Lives here, with
# the ladder, so it is testable without importing the shim's fastapi/uvicorn
# stack. Unknown/legacy ids -> "builder" -> rung 0, so existing callers that
# send "zo-ladder-v1" / "MiniMax-Text-01" are unaffected.
MODEL_TASK_MAP = {
    "zo-ladder-v1":       "builder",
    "zo-ladder-low":      "builder_low",
    "zo-ladder-medium":   "builder_medium",
    "zo-ladder-high":     "builder_high",
    "zo-ladder-critical": "builder_critical",
    "zo-ladder-nvidia":   "builder_nvidia",
    "zo-ladder-cerebras": "builder_cerebras",
    "zo-ladder-mistral":  "builder_mistral",
    "zo-ladder-groq":     "builder_groq",
    # Lighter coding / low-complexity codegen / code-review: starts on the local
    # $0 qwen coder (tower 3060) when TOWER_CODER_ENABLED, else falls through to
    # MiniMax. Opt-in via GOOSE_MODEL=zo-ladder-code-local.
    "zo-ladder-code-local": "code_local",
}


def task_for_model(model_id: Optional[str]) -> str:
    """Resolve the escalation task_type for an incoming model id."""
    return MODEL_TASK_MAP.get((model_id or "").strip(), "builder")

DAILY_PRIORITY_BUDGET = 5.0


class _RateLimiter:
    def __init__(self):
        self._windows: dict[str, deque] = {}

    def _prune(self, dq, now):
        cutoff = now - 60.0
        while dq and dq[0] < cutoff:
            dq.popleft()

    def available(self, model_id, rpm_limit):
        now = time.monotonic()
        dq = self._windows.get(model_id)
        if dq is None: return True
        self._prune(dq, now)
        return len(dq) < rpm_limit

    def record(self, model_id):
        now = time.monotonic()
        dq = self._windows.setdefault(model_id, deque())
        self._prune(dq, now)
        dq.append(now)

_limiter = _RateLimiter()


class _BudgetTracker:
    def __init__(self, cap):
        self._cap = cap
        self._day = ""
        self._spent = 0.0

    def _refresh(self):
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != self._day:
            self._day = today
            self._spent = 0.0

    def can_spend(self, p):
        self._refresh()
        return (self._spent + p) <= self._cap

    def record(self, p):
        self._refresh()
        self._spent += p

    def status(self):
        self._refresh()
        return {"day": self._day, "spent": round(self._spent, 3),
                "cap": self._cap, "remaining": round(self._cap - self._spent, 3)}

_budget = _BudgetTracker(DAILY_PRIORITY_BUDGET)


# ---------------------------------------------------------------------------
# Backend adapters (v0.8: gemini adapter branches on gemma- prefix)
# ---------------------------------------------------------------------------

_MINIMAX_429_RETRIES = 4


def _retry_after_secs(resp, default: float) -> float:
    """Backoff seconds for a 429: prefer the Retry-After header, else `default`."""
    ra = resp.headers.get("Retry-After") or resp.headers.get("retry-after")
    if ra:
        try:
            return max(0.0, float(ra))
        except (TypeError, ValueError):
            pass
    return float(default)


# MiniMax sometimes emits tool calls as its native <minimax:tool_call> XML
# envelope inside message.content instead of the OpenAI tool_calls field. Goose
# acts only on structured tool_calls, so we convert the envelope (used by
# _call_minimax_direct). Regexes compiled once at module load.
_MMX_BLOCK_RX = re.compile(r"<minimax:tool_call>(.*?)</minimax:tool_call>", re.DOTALL)
_MMX_INVOKE_RX = re.compile(r'<invoke\s+name="([^"]+)"\s*>(.*?)</invoke>', re.DOTALL)
_MMX_PARAM_RX = re.compile(r'<parameter\s+name="([^"]+)"\s*>(.*?)</parameter>', re.DOTALL)


def _parse_minimax_tool_calls(content):
    """Parse MiniMax's native <minimax:tool_call> envelope from `content` into
    OpenAI tool_calls. Returns (tool_calls | None, residual_text) where
    residual_text is `content` with the envelope(s) stripped (surrounding prose
    preserved). Never raises: on any miss it returns (None, content), so the
    adapter behaves exactly as before when there is no envelope."""
    if not content or "<minimax:tool_call>" not in content:
        return None, content
    tool_calls = []
    for block in _MMX_BLOCK_RX.findall(content):
        for name, body in _MMX_INVOKE_RX.findall(block):
            args = {k: v.strip() for k, v in _MMX_PARAM_RX.findall(body)}
            tool_calls.append({
                "id": f"call_{uuid.uuid4().hex[:24]}",
                "type": "function",
                "function": {"name": name.strip(), "arguments": json.dumps(args)},
            })
    residual = _MMX_BLOCK_RX.sub("", content).strip()
    return (tool_calls or None), residual


# Mistral-lineage models (NVIDIA NIM, Cerebras, Groq, Mistral) emit tool calls as
# LITERAL TEXT with a [TOOL_CALLS] marker instead of the structured OpenAI
# tool_calls array. goose acts ONLY on structured tool_calls, so the call is
# silently DROPPED and the cycle scores +0.
#
# Caught live 2026-07-14 17:09 -- the architect proposed a directive as its first
# action (exactly as the propose-first recipe demands) and it evaporated:
#   [TOOL_CALLS]zo_directive_bridge__propose_directive{"task": "...", ...}
#
# Same class as the MiniMax bug fixed in #251 -- but that salvage lives inside
# _call_minimax_direct and only speaks <minimax:tool_call> XML. This is the
# OpenAI-compatible equivalent, covering the two shapes these models emit:
#   [TOOL_CALLS]name{json-args}                     (one or more, concatenated)
#   [TOOL_CALLS][{"name": ..., "arguments": {...}}] (a JSON array)
_TC_MARKER = "[TOOL_CALLS]"
_TC_NAMED_RX = re.compile(r"\[TOOL_CALLS\]\s*([A-Za-z_][\w.\-]*)\s*(\{)")


def _scan_balanced_json(text, start):
    """Return (obj_str, end_idx) for the JSON object beginning at `start`.

    Brace-counting, string- and escape-aware -- the arguments routinely contain
    braces and quotes inside description strings, so a naive regex mis-terminates
    and silently truncates the call.
    """
    depth, i, in_str, esc = 0, start, False, False
    while i < len(text):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return text[start:i + 1], i + 1
        i += 1
    return None, len(text)


def _parse_text_tool_calls(content):
    """Salvage [TOOL_CALLS]-marked calls from `content` into OpenAI tool_calls.

    Returns (tool_calls | None, residual_text). Never raises: on any miss it
    returns (None, content), so a rung with no marker behaves exactly as before.
    """
    if not content or _TC_MARKER not in content:
        return None, content

    calls, spans = [], []

    # shape A: [TOOL_CALLS]name{...}
    for m in _TC_NAMED_RX.finditer(content):
        name = m.group(1)
        obj, end = _scan_balanced_json(content, m.start(2))
        if not obj:
            continue
        try:
            json.loads(obj)                      # must be real JSON to be a call
        except Exception:
            continue
        calls.append({
            "id": f"call_{uuid.uuid4().hex[:24]}",
            "type": "function",
            "function": {"name": name, "arguments": obj},
        })
        spans.append((m.start(), end))

    # shape B: [TOOL_CALLS][{"name": ..., "arguments": {...}}, ...]
    if not calls:
        idx = content.find(_TC_MARKER)
        tail = content[idx + len(_TC_MARKER):].lstrip()
        if tail.startswith("["):
            depth, in_str, esc, end = 0, False, False, None
            for i, c in enumerate(tail):
                if in_str:
                    if esc:
                        esc = False
                    elif c == "\\":
                        esc = True
                    elif c == '"':
                        in_str = False
                elif c == '"':
                    in_str = True
                elif c == "[":
                    depth += 1
                elif c == "]":
                    depth -= 1
                    if depth == 0:
                        end = i + 1
                        break
            if end:
                try:
                    for item in json.loads(tail[:end]):
                        name = item.get("name") or item.get("function", {}).get("name")
                        args = item.get("arguments")
                        if args is None:
                            args = item.get("function", {}).get("arguments", {})
                        if not name:
                            continue
                        calls.append({
                            "id": f"call_{uuid.uuid4().hex[:24]}",
                            "type": "function",
                            "function": {
                                "name": name,
                                "arguments": args if isinstance(args, str)
                                else json.dumps(args),
                            },
                        })
                    spans.append((idx, idx + len(_TC_MARKER) +
                                  (len(content[idx + len(_TC_MARKER):]) - len(tail)) + end))
                except Exception:
                    return None, content

    if not calls:
        return None, content

    residual = content
    for a, b in sorted(spans, reverse=True):     # strip back-to-front
        residual = residual[:a] + residual[b:]
    return calls, residual.strip()


def _call_minimax_direct(spec, prompt, system, max_tokens, temperature, tools=None):
    import requests
    key = os.environ.get("MINIMAX_API_KEY")
    if not key:
        return None, "MINIMAX_API_KEY not set", None
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    payload = {"model": spec.model_id,
               "messages": messages,
               "max_tokens": max_tokens,
               "temperature": temperature,
               "reasoning_split": True}
    if tools:
        payload["tools"] = tools
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    url = "https://api.minimax.io/v1/chat/completions"
    # M3 (200 RPM) returns 429 + a backoff header when rate-limited. Back off and
    # retry the SAME model rather than letting the ladder escalate goose's builder
    # mid-build (the #73 coherence guarantee). Bounded; on exhaustion, surface the
    # error so the ladder can fall through as a last resort. (Helps M2.7 too.)
    for attempt in range(_MINIMAX_429_RETRIES + 1):
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=240)
        except Exception as e:
            return None, f"{type(e).__name__}: {e}", None
        if r.status_code == 429:
            if attempt < _MINIMAX_429_RETRIES:
                time.sleep(min(_retry_after_secs(r, 2.0 * (attempt + 1)), 30.0))
                continue
            return None, "429 rate-limited (backoff exhausted)", None
        try:
            r.raise_for_status()
            choices = r.json().get("choices", [])
            if not choices:
                return None, "empty choices", None
            msg  = choices[0].get("message", {})
            raw  = (msg.get("content", "") or "").strip()
            tool_calls = msg.get("tool_calls")
            content = _normalize_response(raw) if raw else ""
            # MiniMax may put the call in content as <minimax:tool_call>
            # XML rather than the structured tool_calls field. Goose acts
            # only on structured tool_calls, so convert; prefer a real
            # structured field if MiniMax already provided one.
            if not tool_calls and content and "<minimax:tool_call>" in content:
                _parsed, _residual = _parse_minimax_tool_calls(content)
                if _parsed:
                    tool_calls = _parsed
                    content = _residual
            if not content and not tool_calls:
                return None, "empty content and no tools", None
            return (content or None), None, tool_calls
        except Exception as e:
            return None, f"{type(e).__name__}: {e}", None
    return None, "429 retries exhausted", None


def _openai_tools_to_gemini(tools):
    """Translate OpenAI `tools` (the function specs goose sends) into Gemini
    functionDeclarations. None if there are no usable tools. Lets a Gemini rung
    DRIVE goose's developer extension instead of returning prose (the gap that
    pinned tool-calling to MiniMax only)."""
    decls = []
    for t in tools or []:
        fn = (t or {}).get("function") if isinstance(t, dict) else None
        if not fn or not fn.get("name"):
            continue
        d = {"name": fn["name"]}
        if fn.get("description"):
            d["description"] = fn["description"]
        if isinstance(fn.get("parameters"), dict):
            d["parameters"] = fn["parameters"]
        decls.append(d)
    return [{"functionDeclarations": decls}] if decls else None


def _gemini_parts_to_result(parts):
    """Parse Gemini response `parts` -> (text, tool_calls|None): functionCall
    parts become OpenAI tool_calls; text parts are concatenated."""
    tool_calls = []
    text_chunks = []
    for p in parts or []:
        if not isinstance(p, dict):
            continue
        if p.get("functionCall"):
            fc = p["functionCall"] or {}
            tool_calls.append({
                "id": f"call_{uuid.uuid4().hex[:24]}",
                "type": "function",
                "function": {"name": fc.get("name", ""),
                             "arguments": json.dumps(fc.get("args") or {})},
            })
        elif isinstance(p.get("text"), str):
            text_chunks.append(p["text"])
    return "".join(text_chunks).strip(), (tool_calls or None)


def _call_gemini_direct(spec, prompt, system, max_tokens, temperature, tools=None):
    """v0.8: branches on model_id prefix.

    Gemini models accept systemInstruction. Gemma models REJECT it (HTTP 400)
    and require system inlined into the user prompt. The branch is at the
    payload-construction level so the rest of the call (URL, headers, response
    parsing, normalize) is unified.
    """
    import requests
    # Native-key alignment: read the canonical GEMINI_API_KEY first, with the
    # legacy Pixel RcGeminiAPIKey as a fallback ALIAS (not hardcoded), so a key
    # dropped under either name resolves. ladder_shim mirrors GEMINI_API_KEY ->
    # RcGeminiAPIKey at hydrate, so both paths stay in sync.
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("RcGeminiAPIKey")
    if not key:
        return None, "GEMINI_API_KEY / RcGeminiAPIKey not set", None
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
           f"{spec.model_id}:generateContent")

    is_gemma = spec.model_id.startswith("gemma-")
    # Tool-calling: forward goose's tools as Gemini functionDeclarations (gemini
    # models only; gemma function-calling is not reliably supported -> text-only).
    gem_tools = None if is_gemma else _openai_tools_to_gemini(tools)
    gen_cfg = {"maxOutputTokens": max_tokens, "temperature": temperature}
    if not gem_tools:
        # responseMimeType text/plain SUPPRESSES functionCall parts -> only set it
        # when we are NOT function-calling.
        gen_cfg["responseMimeType"] = "text/plain"
    if is_gemma:
        combined_prompt = f"{system}\n\n{prompt}" if system else prompt
        payload = {"contents": [{"parts": [{"text": combined_prompt}]}],
                   "generationConfig": gen_cfg}
    else:
        payload = {"contents": [{"parts": [{"text": prompt}]}],
                   "generationConfig": gen_cfg}
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        if gem_tools:
            payload["tools"] = gem_tools

    try:
        # Gemma can be a touch slower than Gemini on cold-start; use 90s
        # for Gemma, 60s for Gemini (matches v0.7 default).
        timeout = 90 if is_gemma else 60
        r = requests.post(url,
            headers={"Content-Type": "application/json",
                     "X-Goog-Api-Key": key},
            json=payload, timeout=timeout)
        r.raise_for_status()
        cands = r.json().get("candidates") or []
        if not cands:
            return None, "no candidates", None
        parts = ((cands[0].get("content") or {}).get("parts")) or []
        text, tool_calls = _gemini_parts_to_result(parts)
        text = _normalize_response(text) if text else ""
        if tool_calls:                      # NATIVE Gemini function-calling -> drives goose
            return (text or None), None, tool_calls
        return (text or None), (None if text else "empty"), None
    except Exception as e:
        return None, f"{type(e).__name__}: {e}", None


def _call_zo_routed(spec, prompt, system, max_tokens, temperature, tools=None):
    import requests
    token = os.environ.get("ZO_CLIENT_IDENTITY_TOKEN")
    if not token:
        return None, "ZO_CLIENT_IDENTITY_TOKEN not set", None
    full_prompt = f"{system}\n\n{prompt}" if system else prompt
    try:
        r = requests.post(
            "https://api.zo.computer/zo/ask",
            headers={"Authorization": token,
                     "Content-Type": "application/json"},
            json={"input": full_prompt, "model_name": spec.model_id,
                  "stream": False},
            timeout=120)
        r.raise_for_status()
        text = (r.json().get("output", "") or "").strip()
        text = _normalize_response(text)
        return (text or None), (None if text else "empty"), None
    except Exception as e:
        return None, f"{type(e).__name__}: {e}", None


_OAI_USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")


# --- code-only post-processing (LOCAL qwen coder rung, FU-coder) -------------
# The builder consumes CODE, not prose. A local reasoning-capable coder
# (qwen2.5-coder) can emit a <think>...</think> block and chatty prose around
# the actual code. The system directive below tells it to output only code, and
# _extract_code_only() reduces the response to just the fenced code block(s):
#   1. strip any <think>/<reasoning>/<thinking>/<analysis> block (closed or a
#      dangling-open leader) via the shared strip_reasoning apparatus;
#   2. if the result contains ```lang fenced block(s), concatenate ONLY their
#      bodies (dropping the prose between/around them);
#   3. otherwise return the reasoning-stripped text (never destroy a payload).
# This is applied ONLY to a rung whose extra_params sets code_only=True, so
# cloud/other rungs' outputs are byte-identical to before.
_CODE_ONLY_SYSTEM = ("Output ONLY code. No explanation, no reasoning, no prose, "
                     "no markdown commentary. Return the code itself.")
# Fenced block bodies: ```[lang]\n <body> ```  (lang optional; body non-greedy).
_FENCE_BLOCK_RX = re.compile(r"```[ \t]*[\w.+-]*[ \t]*\r?\n?(.*?)```", re.S)


def _extract_code_only(text: str) -> str:
    """Reduce a coder rung's response to just code. Reasoning + prose out; the
    fenced code block body/bodies in. Conservative: if nothing is fenced, returns
    the reasoning-stripped text; if that is empty, returns the original."""
    if not text:
        return text
    original = text
    stripped = _strip_reasoning_preamble(text)        # drop <think>/<reasoning>...
    blocks = [b.strip("\n") for b in _FENCE_BLOCK_RX.findall(stripped)]
    blocks = [b for b in blocks if b.strip()]
    if blocks:
        return "\n\n".join(blocks).strip()
    cleaned = (stripped or "").strip()
    return cleaned if cleaned else original


def _call_openai_compatible(spec, prompt, system, max_tokens, temperature, tools=None):
    """Generic OpenAI SDK-compatible chat/completions rung. base_url + key_env come
    from the ModelSpec, so adding an OpenAI-compatible provider (NVIDIA NIM, Cerebras,
    Groq, GitHub Models, ...) is a LADDER config row, NOT new code. Forwards goose's
    `tools` and reads back structured `tool_calls` (the proven minimax_direct pattern).
    Returns (text, error, tool_calls)."""
    import requests
    key = os.environ.get(spec.key_env) if spec.key_env else None
    if not key:
        if spec.key_optional:
            # Local/keyless rung (tower Ollama): Ollama ignores Authorization, but a
            # non-empty bearer is still sent so the header is well-formed. This is what
            # the floor/coder rung comments always intended; without it the rung died
            # instantly with "<key_env> not set" and the ladder fell through to cloud.
            key = "ollama"
        else:
            return None, f"{spec.key_env or 'key'} not set", None
    base = (spec.base_url or "").rstrip("/")
    if not base:
        return None, "no base_url on spec", None
    # `proxy`, `timeout`, `code_only` are per-rung TRANSPORT/post-processing hints,
    # NOT model parameters -- pull them out before spreading extra_params into the
    # request body so they never leak into the JSON payload.
    #   proxy    -- only the tower rungs set it (reach the 3060 over zocompute's
    #               userspace Tailscale SOCKS proxy). `proxies=` passed ONLY when
    #               set, so cloud rungs' calls are byte-identical (DIRECT).
    #   timeout  -- per-rung request timeout; defaults to 240s (cloud rungs keep
    #               their existing 240s -- they do not set it). The local coder
    #               rung sets a SHORT timeout (~50s) so an unreachable/busy/hung
    #               tower returns promptly and the ladder ESCALATES to the next
    #               rung rather than blocking the builder.
    #   code_only -- post-process the response down to just code (coder rung).
    # socks5h:// requires PySocks (declared as requests[socks] in requirements).
    extra = dict(spec.extra_params or {})
    proxy = extra.pop("proxy", None)
    req_timeout = extra.pop("timeout", 240)
    code_only = bool(extra.pop("code_only", False))
    req_kwargs = {"proxies": {"http": proxy, "https": proxy}} if proxy else {}
    messages = []
    # code_only: prepend an "output only code" directive. Merge with any caller
    # system prompt so the builder's own instructions are preserved.
    sys_prompt = system
    if code_only:
        sys_prompt = (f"{_CODE_ONLY_SYSTEM}\n\n{system}" if system
                      else _CODE_ONLY_SYSTEM)
    if sys_prompt:
        messages.append({"role": "system", "content": sys_prompt})
    messages.append({"role": "user", "content": prompt})
    payload = {"model": spec.model_id, "messages": messages,
               "max_tokens": max_tokens, "temperature": temperature}
    if extra:                                  # provider-specific tuning (reasoning_effort, ...)
        payload.update(extra)
    if tools:
        payload["tools"] = tools
    try:
        r = requests.post(f"{base}/chat/completions",
                          headers={"Authorization": f"Bearer {key}",
                                   "Content-Type": "application/json",
                                   # browser UA: Cerebras (Cloudflare) 403s the
                                   # default python-requests UA with error 1010.
                                   "User-Agent": _OAI_USER_AGENT},
                          json=payload, timeout=req_timeout, **req_kwargs)
        try:  # best-effort quota capture (remaining-headers / 429 park)
            rung_quota.record(spec.model_id, dict(r.headers), r.status_code,
                              r.headers.get("retry-after") or r.headers.get("Retry-After"))
        except Exception:
            pass
        if r.status_code == 429:
            return None, "429 rate-limited", None
        r.raise_for_status()
        choices = r.json().get("choices", [])
        if not choices:
            return None, "empty choices", None
        msg = choices[0].get("message", {}) or {}
        raw = (msg.get("content", "") or "").strip()
        tool_calls = msg.get("tool_calls")
        content = _normalize_response(raw) if raw else ""
        # code_only (local coder rung): the builder consumes CODE, not prose.
        # Some reasoning-capable servers also return a separate reasoning_content
        # field -- ignore it entirely (we take ONLY message.content). Then reduce
        # content to just the fenced code block(s), dropping any <think> block and
        # surrounding prose. Rung-local: cloud/other rungs never hit this branch.
        if code_only and content:
            content = _extract_code_only(content)
        # Mistral-lineage rungs (NVIDIA NIM / Cerebras / Groq / Mistral) emit the
        # call as [TOOL_CALLS]-marked TEXT rather than the structured field. goose
        # acts only on structured tool_calls, so without this the call is silently
        # dropped and the cycle scores +0 (architect starvation, 2026-07-14).
        # Prefer a real structured field if the provider gave us one.
        if not tool_calls and content and _TC_MARKER in content:
            _parsed, _residual = _parse_text_tool_calls(content)
            if _parsed:
                log.warning("[shim] salvaged %d text-form tool call(s) from %s "
                            "(model emitted %s as text, not tool_calls)",
                            len(_parsed), spec.model_id, _TC_MARKER)
                tool_calls = _parsed
                content = _residual
        # TOOL:-as-prose (phase-8): nvidia/groq/cerebras/mistral rungs emit
        # `TOOL: name` as prose -- and, worse, fabricate tool RESULTS as
        # `TOOL: {json}`. Salvage real calls; strip fabrications; if ONLY
        # fabrications remain, fail the turn so the rung rotates instead of
        # wedging on roleplayed results.
        if not tool_calls and content and _PROSE_TOOL_MARKER in content:
            _pcalls, _presidual, _nfake = _parse_prose_tool_calls(content)
            if _pcalls:
                log.warning("[shim] salvaged %d prose-form TOOL: call(s) from "
                            "%s (%d fabricated result block(s) stripped)",
                            len(_pcalls), spec.model_id, _nfake)
                tool_calls = _pcalls
                content = _presidual
            elif _nfake:
                log.warning("[shim] %s fabricated %d TOOL: result block(s) "
                            "with no actionable call -- failing turn for "
                            "rung rotation", spec.model_id, _nfake)
                return None, f"hallucinated TOOL: results x{_nfake}, no actionable call", None
        # Fenced ```python CALL BLOCK (FU-122, 4th shape): goose 1.43 rungs
        # emit a complete, valid propose_directive(...) inside a code fence.
        # Discarding it logged NON-CONVERGENCE and rotated the rung -- i.e.
        # treated a harness bug as a capacity problem -- while the architect
        # had in fact converged. Gated on the tools actually offered, so
        # illustrative code in a fence can never execute.
        if not tool_calls and content and "```" in content:
            _fcalls, _fresidual = _parse_pycall_tool_calls(content, tools)
            if _fcalls:
                log.warning("[shim] salvaged %d fenced-python tool call(s) from "
                            "%s (model emitted a valid call as a ```python "
                            "block, not tool_calls)", len(_fcalls), spec.model_id)
                tool_calls = _fcalls
                content = _fresidual
        if not content and not tool_calls:
            return None, "empty content and no tools", None
        return (content or None), None, tool_calls
    except Exception as e:
        return None, f"{type(e).__name__}: {e}", None



# --- TOOL:-as-prose salvage (phase-8 open item) ------------------------------
# Beyond [TOOL_CALLS], capable rungs (NVIDIA NIM, Groq, Cerebras, Mistral) drop
# to a `TOOL:` prose convention. Three shapes caught live 2026-07-14..15:
#   TOOL: ns__tool_name                        (bare -- zero-arg intent)
#   TOOL: ns__tool_name + ```json {...} ```    (name + fenced or bare JSON args)
#   TOOL: {"status": "ok", ...}                (FABRICATED tool RESULT -- the
#                                               model roleplays the bridge;
#                                               never a call, must not pass on)
_PROSE_TOOL_MARKER = "TOOL:"
_PROSE_NAME_RX = re.compile(r"^[ \t]*TOOL:[ \t]*([A-Za-z_][\w.\-]*)[ \t]*$", re.M)
_PROSE_RESULT_RX = re.compile(r"^[ \t]*TOOL:[ \t]*(\{)", re.M)
_PROSE_ARGS_PROBE_RX = re.compile(r"\s*(?:```(?:json)?\s*)?\{")
_PROSE_FENCE_CLOSE_RX = re.compile(r"\s*```")


def _parse_prose_tool_calls(content):
    """Salvage `TOOL: name [+ json args]` prose into OpenAI tool_calls.

    Returns (tool_calls | None, residual_text, n_fabricated_results).
    Never raises; with no salvageable shapes returns (None, content, 0).
    Bare names get "{}" args -- an invalid-args bridge error is visible to
    goose and self-corrects; a silent drop is not.
    """
    if not content or _PROSE_TOOL_MARKER not in content:
        return None, content, 0

    spans, calls, n_fake = [], [], 0

    # fabricated results: TOOL: { ... } -- strip, never execute
    for m in _PROSE_RESULT_RX.finditer(content):
        obj, end = _scan_balanced_json(content, m.start(1))
        if obj is None:
            continue
        n_fake += 1
        spans.append((m.start(), end))

    # real calls: TOOL: name, optionally followed by fenced/bare JSON args
    for m in _PROSE_NAME_RX.finditer(content):
        name, args, end = m.group(1), "{}", m.end()
        probe = _PROSE_ARGS_PROBE_RX.match(content, m.end(), m.end() + 4096)
        if probe:
            obj, obj_end = _scan_balanced_json(content, probe.end() - 1)
            if obj:
                try:
                    json.loads(obj)
                    args, end = obj, obj_end
                    fence = _PROSE_FENCE_CLOSE_RX.match(content, obj_end, obj_end + 16)
                    if fence:
                        end = fence.end()
                except Exception:
                    pass
        calls.append({
            "id": f"call_{uuid.uuid4().hex[:24]}",
            "type": "function",
            "function": {"name": name, "arguments": args},
        })
        spans.append((m.start(), end))

    if not calls and not n_fake:
        return None, content, 0

    residual = content
    for s, e in sorted(spans, key=lambda p: p[0], reverse=True):
        residual = residual[:s] + residual[e:]
    return (calls or None), residual.strip(), n_fake


# --- fenced ```python call-block salvage (FU-122 -- the FOURTH shape) --------
# Caught live 2026-07-27 02:56:30Z / 03:06:50Z on zo-ladder-nvidia and
# zo-ladder-groq. The three shapes above are all PARTIAL calls (a marker plus
# some JSON). This one is different and worse: the model emits a COMPLETE,
# syntactically valid python call inside a fenced block --
#
#     ```python
#     zo_directive_bridge__propose_directive(
#         task="build_service_risk_tier_trend",
#         handler="build_service",
#         description="GET /api/risk/trend?days=N ... ACCEPTANCE: ... PASS.",
#         complexity="medium", phase=9, priority=0.90,
#         recipe="module_from_exemplar", reads=["app/db.py"],
#     )
#     ```
#
# -- and the harness discarded it, logged ARCHITECT NON-CONVERGENCE
# (zero_proposed), ROTATED THE RUNG (burning capacity chasing a model problem
# that was never a model problem -- the model converged on every rung), then
# declared STARVATION and asked for a human to extend PRODUCT_SPEC. The
# architect was converging the whole time; the loop was refusing to eat its
# own output.
#
# GATING (fail-closed by construction -- a malformed salvage must be a
# rejection, never a silently-wrong directive):
#   * only fences explicitly tagged ```python / ```py
#   * only TOP-LEVEL expression statements that are a bare Call -- a call
#     nested inside another expression was never an invocation the model meant
#   * the callee name must be a tool the provider was ACTUALLY offered this
#     turn (falling back to the goose `ns__tool` namespacing convention when
#     no tool list is in scope), so illustrative code -- print(), json.loads(),
#     a sample router -- can never be executed as a tool call
#   * every argument must be a keyword and every value must be a python
#     LITERAL (ast.literal_eval). One non-literal kwarg rejects the WHOLE call;
#     we never guess at a name, an f-string or a variable
#   * positional args, **kwargs and non-JSON-encodable values reject the call
_PYFENCE_RX = re.compile(r"```[ \t]*(?:python|py)[ \t]*\r?\n(.*?)```", re.S | re.I)


def _offered_tool_names(tools):
    """Names of the tools the provider was handed this turn (may be empty)."""
    names = set()
    for t in tools or []:
        if not isinstance(t, dict):
            continue
        n = (t.get("function") or {}).get("name") or t.get("name")
        if isinstance(n, str) and n:
            names.add(n)
    return names


def _dotted_name(node):
    """`a.b.c` / `name` -> 'a.b.c' / 'name'; anything else -> None."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return ".".join(reversed(parts))


def _resolve_tool_name(dotted, offered):
    """Map a python callee onto an offered tool name, or None to reject.

    goose namespaces MCP tools as `<extension>__<tool>`; models sometimes
    write the attribute form `zo_directive_bridge.propose_directive`. Both
    resolve to the same tool, and only to a tool that was actually offered.
    """
    if not dotted:
        return None
    candidates = [dotted, dotted.replace(".", "__")]
    if offered:
        for c in candidates:
            if c in offered:
                return c
        # attribute form whose LAST segment names an offered tool exactly once
        tail = dotted.rsplit(".", 1)[-1]
        matches = [n for n in offered if n == tail or n.endswith("__" + tail)]
        return matches[0] if len(matches) == 1 else None
    # No tool list in scope: fall back to the namespacing convention only.
    plain = dotted.replace(".", "__")
    return plain if "__" in plain else None


def _jsonable(v):
    """Literal -> JSON-encodable, or raise. Tuples become lists; sets, bytes
    and complex are rejected rather than coerced."""
    if v is None or isinstance(v, (str, bool, int, float)):
        return v
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    raise TypeError(type(v).__name__)


def _calls_in_python_block(block, offered):
    """Top-level tool calls in one fenced block. Never raises."""
    for candidate in (block, textwrap.dedent(block)):
        try:
            tree = ast.parse(candidate)
            break
        except SyntaxError:
            tree = None
    if tree is None:
        return []
    out = []
    for stmt in tree.body:
        if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call):
            continue
        call = stmt.value
        name = _resolve_tool_name(_dotted_name(call.func), offered)
        if not name:
            continue
        if call.args:                      # positional -> unmappable, reject
            continue
        args = {}
        ok = True
        for kw in call.keywords:
            if kw.arg is None:             # **kwargs -> reject
                ok = False
                break
            try:
                args[kw.arg] = _jsonable(ast.literal_eval(kw.value))
            except Exception:              # non-literal -> reject WHOLE call
                ok = False
                break
        if not ok:
            continue
        try:
            encoded = json.dumps(args)
        except Exception:
            continue
        out.append({
            "id": f"call_{uuid.uuid4().hex[:24]}",
            "type": "function",
            "function": {"name": name, "arguments": encoded},
        })
    return out


def _parse_pycall_tool_calls(content, tools=None):
    """Salvage ```python-fenced tool calls into OpenAI tool_calls.

    Returns (tool_calls | None, residual_text). Never raises: with nothing
    salvageable it returns (None, content), so a turn with no fenced call
    behaves exactly as before this function existed.
    """
    if not content or "```" not in content:
        return None, content
    offered = _offered_tool_names(tools)
    calls, spans = [], []
    for m in _PYFENCE_RX.finditer(content):
        found = _calls_in_python_block(m.group(1), offered)
        if found:
            calls.extend(found)
            spans.append((m.start(), m.end()))   # drop only fences we consumed
    if not calls:
        return None, content
    residual = content
    for a, b in sorted(spans, reverse=True):
        residual = residual[:a] + residual[b:]
    return calls, residual.strip()


BACKEND_ADAPTERS = {
    "minimax_direct": _call_minimax_direct,
    "gemini_direct":  _call_gemini_direct,
    "zo_routed":      _call_zo_routed,
    "openai_compatible": _call_openai_compatible,
}


def _log_call(backend, model, task_type, prompt_chars, response_chars,
              priority, latency_ms, success, error):
    import requests
    try:
        requests.post("http://127.0.0.1:8772/write", json={
            "table": "mesh_memory",
            "rows": [{"agent_id": "escalation.router",
                      "memory_type": "escalation_call",
                      "content": json.dumps({
                          "backend": backend, "model": model,
                          "task_type": task_type,
                          "prompt_chars": prompt_chars,
                          "response_chars": response_chars,
                          "priority": priority, "latency_ms": latency_ms,
                          "success": success,
                          "error": (error or "")[:500],
                          "ts": datetime.now(timezone.utc).isoformat(),
                      }), "importance": 0.3}],
        }, timeout=5)
    except Exception:
        pass


@dataclass
class EscalationResult:
    text: str
    backend: str
    model: str
    priority: float
    latency_ms: int
    attempts: list = field(default_factory=list)
    success: bool = True
    error: Optional[str] = None
    tool_calls: Optional[list] = None


def _backoff(n):
    """Exponential backoff between failover attempts. Env-tunable; disabled in tests
    via LADDER_BACKOFF=0. n is the count of calls already made this ask()."""
    if os.environ.get("LADDER_BACKOFF", "1") == "0" or n <= 0:
        return
    base = float(os.environ.get("LADDER_BACKOFF_BASE", "0.4"))
    cap = float(os.environ.get("LADDER_BACKOFF_MAX", "5"))
    time.sleep(min(base * (2 ** (n - 1)), cap))


def _is_rate_limit(err):
    e = (err or "").lower()
    return "429" in e or "rate" in e or "limit" in e or "quota" in e


# ---------------------------------------------------------------------------
# MiniMax-key model switch (2026-12-30). The flat-plan MINIMAX_API_KEY also
# serves newer models (MiniMax-M4, DeepSeek-Flash) on the same endpoint. This
# lets the minimax_direct rungs call one of them WITHOUT renumbering the ladder:
#   LADDER_MINIMAX_MODEL = "MiniMax-M4"                -> every minimax_direct call
#   LADDER_MINIMAX_TRIAL = "MiniMax-M4:20,DeepSeek-Flash:20"
#        -> a fixed share (percent) of DIRECTIVES, chosen by a hash of the
#           directive id, so one build stays on one model for its whole session
#           (#73); calls with no directive id stay on the rung's own model.
# The same two keys may live in a JSON file ({"model": ..., "trial": ...}) at
# LADDER_MINIMAX_CONFIG (default /home/workspace/zo_mesh/ladder_minimax.json);
# the file wins over env and is re-read when it changes, so the switch and its
# undo (delete the file) need no daemon restart. Nothing set -> byte-identical
# to before. If the substituted model fails (not a rate limit), the rung's own
# model is called straight after, so the old model stays the fallback.
_MMX_CFG_CACHE = {"path": None, "mtime": None, "data": {}}


def _minimax_switch_cfg() -> dict:
    path = os.environ.get("LADDER_MINIMAX_CONFIG",
                          "/home/workspace/zo_mesh/ladder_minimax.json")
    data = {}
    try:
        mtime = os.stat(path).st_mtime
        if _MMX_CFG_CACHE["path"] == path and _MMX_CFG_CACHE["mtime"] == mtime:
            data = _MMX_CFG_CACHE["data"]
        else:
            with open(path, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            data = loaded if isinstance(loaded, dict) else {}
            _MMX_CFG_CACHE.update(path=path, mtime=mtime, data=data)
    except Exception:
        data = {}   # absent / unreadable file = no file override (fail to baseline)
    return {
        "model": str(data.get("model") if "model" in data
                     else os.environ.get("LADDER_MINIMAX_MODEL", "") or "").strip(),
        "trial": str(data.get("trial") if "trial" in data
                     else os.environ.get("LADDER_MINIMAX_TRIAL", "") or "").strip(),
    }


def minimax_model_for(spec, route_key: Optional[str] = None) -> Optional[str]:
    """Model id to call INSTEAD of spec.model_id on a minimax_direct rung, or None
    for the rung's own model. Pure apart from reading env / the config file."""
    if spec.backend != "minimax_direct":
        return None
    cfg = _minimax_switch_cfg()
    if cfg["trial"] and route_key:
        import hashlib
        bucket = int(hashlib.sha256(str(route_key).encode("utf-8")).hexdigest()[:8], 16) % 100
        edge = 0
        for part in cfg["trial"].split(","):
            name, _, pct = part.strip().partition(":")
            try:
                edge += max(0, int(pct))
            except ValueError:
                continue
            if name.strip() and bucket < edge:
                return None if name.strip() == spec.model_id else name.strip()
    if cfg["model"] and cfg["model"] != spec.model_id:
        return cfg["model"]
    return None


def ask(task_type: str, prompt: str, system: Optional[str] = None,
        max_tokens: int = 4096, temperature: float = 0.5,
        max_attempts: int = 4, tools: Optional[list] = None,
        route_key: Optional[str] = None) -> EscalationResult:
    start_idx = TASK_START_TIER.get(task_type, TASK_START_TIER["default"])
    if start_idx < 0:
        return EscalationResult("", "", "", 0.0, 0, success=False,
                                error=f"'{task_type}' has no escalation path")
    attempts = []
    end_idx = min(start_idx + max_attempts, len(LADDER))
    # Cross-model failover: try the task's start window, THEN fall over to every
    # other FREE rung (different models) so a rate-limited/exhausted tier never
    # dead-ends. Paid rungs stay cost-gated below. (MiniMax that 429'd on its daily
    # bucket is parked + skipped here, and auto-recovers when the bucket resets.)
    win = [i for i in range(start_idx, end_idx) if LADDER[i].enabled]
    # failover tail: every other ENABLED free rung, fast tool-capable rungs FIRST
    # (openai_compatible = Cerebras/Groq/Mistral) so a builder reaches them in a few
    # hops instead of crawling the whole Gemini/Gemma list.
    tail = [j for j, sp in enumerate(LADDER)
            if j not in win and sp.cost_priority == 0 and sp.enabled]
    tail.sort(key=lambda j: 0 if LADDER[j].backend == "openai_compatible" else 1)
    order = win + tail
    hard_cap = max_attempts + int(os.environ.get("LADDER_FAILOVER_EXTRA", "6"))
    calls_made = 0
    for i in order:
        if calls_made >= hard_cap:
            break
        spec = LADDER[i]
        if tools and not spec.tool_capable:
            attempts.append((spec.model_id, "not_tool_capable", ""))
            continue
        if not _limiter.available(spec.model_id, spec.rpm_limit):
            attempts.append((spec.model_id, "rate_limited", ""))
            continue
        q_ok, q_why = rung_quota.available(spec.model_id)
        if not q_ok:  # proactive: skip a rung near its quota wall / parked on 429
            attempts.append((spec.model_id, "quota_skip", q_why))
            continue
        if spec.cost_priority > 0 and task_type not in PAID_OK_TASKS:
            attempts.append((spec.model_id, "cost_gated",
                             f"paid rung blocked for {task_type}"))
            continue
        if spec.cost_priority > 0 and not _budget.can_spend(spec.cost_priority):
            attempts.append((spec.model_id, "budget_exceeded",
                             f"cap={_budget.status()['cap']}"))
            continue
        if calls_made > 0:
            _backoff(calls_made)  # back off before retrying on a different model
        t0 = time.monotonic()
        served = spec.model_id
        alt = minimax_model_for(spec, route_key)
        if alt:
            served = alt
            text, error, tool_calls = BACKEND_ADAPTERS[spec.backend](
                replace(spec, model_id=alt), prompt, system, max_tokens,
                temperature, tools)
            if not (text or tool_calls) and not _is_rate_limit(error):
                # substituted model failed -> the rung's own model is the fallback
                _log_call(spec.backend, alt, task_type, len(prompt), 0,
                          spec.cost_priority,
                          int((time.monotonic() - t0) * 1000), False, error)
                attempts.append((alt, "call_failed", (error or "")[:100]))
                served = spec.model_id
                text, error, tool_calls = BACKEND_ADAPTERS[spec.backend](
                    spec, prompt, system, max_tokens, temperature, tools)
        else:
            text, error, tool_calls = BACKEND_ADAPTERS[spec.backend](
                spec, prompt, system, max_tokens, temperature, tools)
        latency_ms = int((time.monotonic() - t0) * 1000)
        calls_made += 1
        _limiter.record(spec.model_id)
        if text or tool_calls:
            if spec.cost_priority > 0:
                _budget.record(spec.cost_priority)
            _log_call(spec.backend, served, task_type,
                      len(prompt), len(text or ""), spec.cost_priority,
                      latency_ms, True, None)
            return EscalationResult(text=text or "", backend=spec.backend,
                                    model=served, priority=spec.cost_priority,
                                    latency_ms=latency_ms, attempts=attempts,
                                    success=True, tool_calls=tool_calls)
        if _is_rate_limit(error):  # park the rung so we stop hammering it
            rung_quota.park(spec.model_id)
        _log_call(spec.backend, spec.model_id, task_type,
                  len(prompt), 0, spec.cost_priority, latency_ms, False, error)
        attempts.append((spec.model_id, "call_failed", (error or "")[:100]))
    return EscalationResult("", "", "", 0.0, 0, attempts=attempts,
                            success=False,
                            error=f"all {len(attempts)} attempts exhausted")


def _dry_run():
    print("=" * 76)
    print("ESCALATION LADDER v0.8")
    print("=" * 76)
    print(f"Budget: {DAILY_PRIORITY_BUDGET}/day | {_budget.status()}")
    print(f"\n{'#':<3} {'Backend':<16} {'Model':<40} {'RPM':>4} Cost")
    print("-" * 72)
    for i, s in enumerate(LADDER):
        cost = "FREE" if s.cost_priority == 0 else f"{s.cost_priority:.1f}x"
        print(f"{i:<3} {s.backend:<16} {s.model_id:<40} {s.rpm_limit:>4} {cost}")
    print("\nTask routing:")
    for task, idx in TASK_START_TIER.items():
        t = f"tier {idx}: {LADDER[idx].label}" if idx >= 0 else "dedicated"
        print(f"  {task:<22} -> {t}")
    print("\nEnv:")
    for v in ("MINIMAX_API_KEY", "RcGeminiAPIKey", "ZO_CLIENT_IDENTITY_TOKEN"):
        print(f"  {v:<32} {'SET' if os.environ.get(v) else 'MISSING'}")


def _live_test():
    print("LIVE TEST v0.8 -- MiniMax should hit first with zero fallthrough")
    r = ask("directive_gen", "Reply with exactly the single word: pong",
            max_tokens=16)
    print(f"  backend:  {r.backend}")
    print(f"  model:    {r.model}")
    print(f"  success:  {r.success}")
    print(f"  latency:  {r.latency_ms}ms")
    print(f"  text:     {r.text!r}")
    if r.attempts:
        print("  fallthrough (should be empty):")
        for a in r.attempts:
            print(f"    {a}")
    if not r.success:
        sys.exit(1)
    verdict = ("MiniMax FIRST-TRY PASS"
               if r.backend == "minimax_direct"
               else f"WARNING: MiniMax still failing, used {r.backend}/{r.model}")
    print(f"\n{verdict}")
    print("Ladder live-test PASS.")


if __name__ == "__main__":
    if "--live" in sys.argv:
        _live_test()
    else:
        _dry_run()

# --- ladder_extensions wire-in (added by _wire_ladder_extensions.py) ---
try:
    import ladder_extensions  # noqa: F401
except ImportError:
    pass
# --- end ladder_extensions wire-in ---