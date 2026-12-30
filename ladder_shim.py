#!/usr/bin/env python3
"""
ladder_shim.py v1.1 -- OpenAI-compatible front door for escalation.py.

Lets Goose (single-provider per session) reach the full 16-rung ladder by
pointing GOOSE's OPENAI_BASE_URL at this shim. The shim is a dumb HTTP->Python
router: escalation.ask() picks up provider keys from os.environ (hydrated by
the vault at bootstrap), so the shim itself holds zero credentials.

v1.1 (2026-05-22): bind 0.0.0.0 not 127.0.0.1.
  Modal containers raise OSError [Errno 99] Cannot assign requested address
  when binding 127.0.0.1, even though loopback CONNECTS fine. All sibling
  services (write_service:8772 etc) bind 0.0.0.0 and are reached via 127.0.0.1.
  Modal does not publicly expose container ports unless explicitly tunneled,
  so 0.0.0.0 here is not network-public. Goose still connects via
  http://127.0.0.1:8796/v1.

Design notes:
  - ask() returns an EscalationResult dataclass, NOT a string. We read
    result.success / result.text.
  - max_tokens passed through (default 8192 so builder code is not truncated).
  - system message routed to ask()'s dedicated `system` param.
  - /health endpoint for `zm check` / supervisord liveness.

Port 8796 (add to port registry).
"""
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import uvicorn
import json
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Any, List, Optional

import escalation

# Shadow-corpus capture is REPORT-ONLY and flag-gated (SHADOW_CORPUS_CAPTURE,
# default OFF). Import is itself best-effort: if the helper is somehow absent the
# shim must still start and serve, so fall back to an inert stub.
try:
    import shadow_corpus_capture as _shadow_corpus
except Exception:  # pragma: no cover - import must never break the shim
    class _ShadowCorpusStub:
        @staticmethod
        def capture_prompt_response(**_kw):
            return False
    _shadow_corpus = _ShadowCorpusStub()

SHIM_VERSION = "1.2"
LADDER_MODEL_ID = "zo-ladder-v1"
DEFAULT_TASK = "builder"
FULL_LADDER_ATTEMPTS = 16

# Per-recipe complexity routing lives in escalation.task_for_model(): the model
# id Goose sends (set via GOOSE_MODEL per recipe) selects the ladder start tier,
# so a harder directive no longer flattens to rung 0. See escalation.MODEL_TASK_MAP.

app = FastAPI(title="Zo Mesh Ladder Shim", version=SHIM_VERSION)


class Message(BaseModel):
    role: str
    content: Optional[str] = None
    tool_calls: Optional[list] = None
    tool_call_id: Optional[str] = None
    name: Optional[str] = None


class ChatCompletionRequest(BaseModel):
    model: Optional[str] = LADDER_MODEL_ID
    messages: List[Message]
    temperature: Optional[float] = 0.5
    max_tokens: Optional[int] = 8192
    stream: Optional[bool] = False  # accepted but shim is non-streaming
    tools: Optional[list] = None
    tool_choice: Optional[Any] = None  # pass-through: Pydantic must not drop Goose's tool payload


@app.get("/health")
async def health():
    return {"ok": True, "version": SHIM_VERSION, "model": LADDER_MODEL_ID}


@app.post("/v1/chat/completions")
async def chat_completions(request: ChatCompletionRequest):
    system_parts = [m.content for m in request.messages
                    if m.role == "system" and m.content]
    convo_parts = [f"{m.role.upper()}: {m.content}"
                   for m in request.messages
                   if m.role != "system" and m.content]
    system = "\n\n".join(system_parts) if system_parts else None
    prompt = "\n\n".join(convo_parts) if convo_parts else ""

    # Shadow-corpus: a directive_id may ride on the model id as "<tier>#<directive_id>"
    # (encoded by goose_runner) so this single capture choke-point can stamp it into the
    # prompt ledger -> harvest key-joins prompt->build instead of time-guessing the model.
    # Parse it back off; everything downstream uses the bare tier, so un-suffixed traffic
    # (all of today's) is byte-identical.
    _base_model = request.model
    _directive_id = None
    if _base_model and "#" in _base_model:
        _base_model, _, _directive_id = _base_model.partition("#")
        _directive_id = _directive_id or None

    task_type = escalation.task_for_model(_base_model)

    try:
        result = escalation.ask(
            task_type=task_type,
            prompt=prompt,
            system=system,
            max_tokens=request.max_tokens or 8192,
            temperature=request.temperature if request.temperature is not None else 0.5,
            max_attempts=FULL_LADDER_ATTEMPTS,
            tools=request.tools,
            route_key=_directive_id,  # per-directive MiniMax model trial (stable per build)
        )
    except Exception as e:
        raise HTTPException(status_code=500,
                            detail=f"ladder exception: {type(e).__name__}: {e}")

    if not result.success or (not result.text and not result.tool_calls):
        try:
            _shadow_corpus.capture_ladder_failure(
                prompt=prompt, tier=_base_model, directive_id=_directive_id,
                error=result.error, attempts=result.attempts)
        except Exception:
            pass  # capture must never change the shim's answer
        raise HTTPException(
            status_code=502,
            detail=f"ladder exhausted: {result.error or 'no text'} | "
                   f"attempts={result.attempts}")

    message = {"role": "assistant", "content": result.text or None}
    finish_reason = "stop"
    if result.tool_calls:
        message["tool_calls"] = result.tool_calls
        finish_reason = "tool_calls"

    # --- shadow-corpus capture (REPORT-ONLY, flag-gated, fail-graceful) ------
    # Single choke-point for builder model I/O. Capture is OFF by default
    # (SHADOW_CORPUS_CAPTURE unset) -> this line is completely inert and the
    # response path below is byte-identical. The helper swallows ALL errors and
    # never raises, so the shim's behavior cannot change whether it is on or off.
    # escalation.ask() exposes no usage counts -> token fields log as null.
    try:
        _shadow_corpus.capture_prompt_response(
            model=result.model or (_base_model or LADDER_MODEL_ID),
            prompt=prompt,
            response=result.text or None,
            finish_reason=finish_reason,
            tier=_base_model,  # Goose sends the ladder tier as the model id
            directive_id=_directive_id,  # rode in on "<tier>#<id>"; NULL until goose_runner encodes it
            tool_calls=result.tool_calls,
            backend=getattr(result, "backend", None),
            latency_ms=getattr(result, "latency_ms", None),
            attempts=getattr(result, "attempts", None),
        )
    except Exception:
        pass  # defense-in-depth: the helper already swallows everything

    cmpl_id = f"chatcmpl-{uuid.uuid4().hex}"
    created = int(time.time())
    model_id = _base_model or LADDER_MODEL_ID

    # --- streaming path: Goose (and most agentic clients) request stream:true
    # and parse the body as SSE. Our ladder produces the COMPLETE result at once,
    # so we emit it as one content/tool_calls delta chunk, then [DONE]. ---
    if request.stream:
        def _sse():
            # initial role chunk
            head = {"id": cmpl_id, "object": "chat.completion.chunk",
                    "created": created, "model": model_id,
                    "choices": [{"index": 0, "delta": {"role": "assistant"},
                                 "finish_reason": None}]}
            yield f"data: {json.dumps(head)}\n\n"
            # tool_calls delta (streamed shape needs index on each call)
            if result.tool_calls:
                ARG_CHUNK = 1024  # slice args small: one big SSE data: line
                #                   overflows Goose's transport buffer on >17KB
                #                   file writes -> EOF parse error, write dropped.
                for i, tc in enumerate(result.tool_calls):
                    fn = (tc.get("function") or {})
                    args_str = fn.get("arguments")
                    if not isinstance(args_str, str):
                        args_str = json.dumps(args_str or {})
                    # opening chunk: id/type/name, empty arguments
                    head_tc = {"index": i, "id": tc.get("id"),
                               "type": tc.get("type", "function"),
                               "function": {"name": fn.get("name"), "arguments": ""}}
                    chunk = {"id": cmpl_id, "object": "chat.completion.chunk",
                             "created": created, "model": model_id,
                             "choices": [{"index": 0,
                                          "delta": {"tool_calls": [head_tc]},
                                          "finish_reason": None}]}
                    yield f"data: {json.dumps(chunk)}\n\n"
                    # argument fragments
                    for off in range(0, len(args_str), ARG_CHUNK):
                        frag = args_str[off:off + ARG_CHUNK]
                        piece = {"index": i,
                                 "function": {"arguments": frag}}
                        chunk = {"id": cmpl_id, "object": "chat.completion.chunk",
                                 "created": created, "model": model_id,
                                 "choices": [{"index": 0,
                                              "delta": {"tool_calls": [piece]},
                                              "finish_reason": None}]}
                        yield f"data: {json.dumps(chunk)}\n\n"
            elif result.text:
                chunk = {"id": cmpl_id, "object": "chat.completion.chunk",
                         "created": created, "model": model_id,
                         "choices": [{"index": 0,
                                      "delta": {"content": result.text},
                                      "finish_reason": None}]}
                yield f"data: {json.dumps(chunk)}\n\n"
            # final chunk with finish_reason
            tail = {"id": cmpl_id, "object": "chat.completion.chunk",
                    "created": created, "model": model_id,
                    "choices": [{"index": 0, "delta": {},
                                 "finish_reason": finish_reason}]}
            yield f"data: {json.dumps(tail)}\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(_sse(), media_type="text/event-stream")

    if result.tool_calls:
        message["tool_calls"] = result.tool_calls
        finish_reason = "tool_calls"
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": _base_model or LADDER_MODEL_ID,
        "choices": [{
            "index": 0,
            "message": message,
            "finish_reason": finish_reason,
        }],
        "x_zo_backend": result.backend,
        "x_zo_model": result.model,
        "x_zo_task": task_type,
    }


KEY_HYDRATOR = "/home/workspace/zo_mesh/key_hydrator.py"
# OPENROUTER_API_KEY added for the advanced-ceiling (BEAM/Reflection) rung --
# already present in the native store, previously unused by the ladder. Pulled
# into THIS process's env here so escalation.ask() can reach the ceiling rung.
HYDRATE_KEYS = ("MINIMAX_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "NVIDIA_API_KEY", "CEREBRAS_API_KEY", "MISTRAL_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY")


# /root/.zo_secrets stores keys under provider-token names (minimax, gemini,
# nvidia, PWD_ZO_COMPUTER_ANTHROPICAPI) matched by SUBSTRING -- same convention as
# ladder_shim_keyed.sh's _val(). Map each canonical env var to its token so a line
# like `nvidia=nvapi-...` OR `NVIDIA_API_KEY=...` both resolve.
_ZO_SECRET_TOKENS = {
    "MINIMAX_API_KEY": "minimax",
    "GEMINI_API_KEY": "gemini",
    "ANTHROPIC_API_KEY": "anthropic",
    "NVIDIA_API_KEY": "nvidia",
    # "cereb" matches both the correct "cerebras" and a misspelled "cerebus" line
    "CEREBRAS_API_KEY": "cereb",
    "MISTRAL_API_KEY": "mistral",
    "GROQ_API_KEY": "groq",
    # advanced-ceiling synthesizer (BEAM/Reflection via OpenRouter). Matches a
    # store line named `openrouter=...` OR `OPENROUTER_API_KEY=...`.
    "OPENROUTER_API_KEY": "openrouter",
}


def _load_zo_secrets(path="/root/.zo_secrets"):
    """Source keys from /root/.zo_secrets into env for any HYDRATE_KEYS not already
    set, so a key dropped in that file is picked up by ANY shim launch path with no
    key_hydrator round-trip. Matches by SUBSTRING on the line's key name (mirrors
    ladder_shim_keyed.sh _val), so `nvidia=`, `NVIDIA_API_KEY=`, `RcGeminiAPIKey=`
    all resolve. Best-effort, never raises."""
    try:
        raw = open(path, encoding="utf-8").read().splitlines()
    except Exception:
        return
    parsed = []
    for line in raw:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip()
        if k.lower().startswith("export "):
            k = k[7:].strip()
        v = v.strip().strip('"').strip("'")
        if k and v:
            parsed.append((k.lower(), v))
    for env_name in HYDRATE_KEYS:
        if os.environ.get(env_name):
            continue
        token = _ZO_SECRET_TOKENS.get(env_name, env_name.lower())
        for kl, v in parsed:
            if token in kl:
                os.environ[env_name] = v
                if env_name == "GEMINI_API_KEY" and not os.environ.get("RcGeminiAPIKey"):
                    os.environ["RcGeminiAPIKey"] = v
                break

# Raised from 30s: key_hydrator --get round-trips to the Windows tower vault
# responder, which can exceed 30s under load -> the call was killed, gemini/
# anthropic rungs 502'd, and every build fell to MiniMax-only (the recurring
# ghost-stall, 2026-06-18). Env-overridable. Paired with the on-disk cache below
# so a warm restart skips the round-trip entirely.
HYDRATE_TIMEOUT = int(os.environ.get("LADDER_HYDRATE_TIMEOUT", "120"))

# Persisted outside the repo clone (on the workspace disk, so it survives the
# `git reset --hard` refresh AND Modal reboot). Once keys resolve we cache them;
# the NEXT shim start (watchdog restart / reboot) loads them instantly and never
# blocks on key_hydrator's slow Tower round-trip. 0600.
KEY_CACHE_FILE = Path(os.environ.get(
    "LADDER_KEY_CACHE", "/home/workspace/.zo_ladder_keys.cache"))


def _load_key_cache(path=None):
    """Populate env from a previously-written key cache (instant, no subprocess).
    Returns the set of keys loaded. Best-effort; never raises. Does not clobber a
    key already present in env (Modal canonical / wrapper wins)."""
    path = Path(path) if path is not None else KEY_CACHE_FILE
    loaded = set()
    try:
        if not path.exists():
            return loaded
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k, v = k.strip(), v.strip()
            if k and v and not os.environ.get(k):
                os.environ[k] = v
                loaded.add(k)
    except Exception as e:  # never let the cache crash the shim
        print(f"[ladder_shim] key-cache read failed: {e}", file=sys.stderr)
    return loaded


def _write_key_cache(path=None):
    """Persist currently-resolved HYDRATE_KEYS so the next shim start hydrates
    instantly. Atomic write, 0600, never raises."""
    path = Path(path) if path is not None else KEY_CACHE_FILE
    try:
        lines = [f"{k}={os.environ[k]}" for k in HYDRATE_KEYS if os.environ.get(k)]
        if not lines:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(path)
    except Exception as e:
        print(f"[ladder_shim] key-cache write failed: {e}", file=sys.stderr)



def _self_hydrate_keys(kh=KEY_HYDRATOR, runner=None, attempts=3, sleep=time.sleep,
                       timeout=None, cache=True):
    """Resolve the LLM keys into THIS process's env via the canonical
    key_hydrator, so the shim is keyed HOWEVER it's launched -- a bare
    `python3 ladder_shim.py`, a crash/watchdog restart, anything -- not only via
    ladder_shim_with_keys.sh. Without this, escalation.ask() sees
    'RcGeminiAPIKey not set' and every rung above MiniMax 502s (the recurring
    regression). In-process mirror of that wrapper, plus a short retry loop for
    the boot-race where the vault/Tower isn't ready on the first pass (same
    reason key_hydrator retries). `runner`/`sleep` are injectable for tests."""
    if timeout is None:
        timeout = HYDRATE_TIMEOUT
    if cache:
        _load_key_cache()   # warm path: skip the slow Tower round-trip entirely
    _load_zo_secrets()      # source /root/.zo_secrets (new keys e.g. NVIDIA_API_KEY)
    runner = runner or (lambda k: subprocess.run(
        ["python3", kh, "--get", k], capture_output=True, text=True,
        timeout=timeout).stdout.strip())

    def _pull():
        for k in HYDRATE_KEYS:
            if os.environ.get(k):
                continue  # already injected (Modal canonical / wrapper) -- keep it
            try:
                v = runner(k)
                if v:
                    os.environ[k] = v
            except Exception as e:  # never let hydration crash the shim
                print(f"[ladder_shim] self-hydrate {k} failed: {e}", file=sys.stderr)
        # escalation checks RcGeminiAPIKey first, then GEMINI_API_KEY -- mirror it.
        if os.environ.get("GEMINI_API_KEY") and not os.environ.get("RcGeminiAPIKey"):
            os.environ["RcGeminiAPIKey"] = os.environ["GEMINI_API_KEY"]

    for i in range(max(1, attempts)):
        _pull()
        if os.environ.get("RcGeminiAPIKey"):  # the rung-unblocker
            print(f"[ladder_shim] keys hydrated (gemini present after pass {i + 1})",
                  file=sys.stderr)
            if cache:
                _write_key_cache()   # persist so the next restart is instant
            return True
        if i + 1 < attempts:
            sleep(3)
    print("[ladder_shim] WARNING: RcGeminiAPIKey still unresolved after self-hydrate "
          "-- gemini/gemma rungs will 502", file=sys.stderr)
    return False


if __name__ == "__main__":
    _self_hydrate_keys()   # keyed regardless of launch path (bare or wrapper)
    # OPENROUTER_API_KEY (advanced ceiling) and TOWER_OLLAMA_ENABLED (free floor)
    # are resolved into env by the hydrate step above AFTER escalation was
    # imported, so re-apply the two-tier routing now that the env is final.
    escalation.apply_two_tier_routing()
    # 0.0.0.0 required on Modal (see v1.1 note). Reached via 127.0.0.1 loopback.
    uvicorn.run(app, host="0.0.0.0", port=8796, log_level="info")