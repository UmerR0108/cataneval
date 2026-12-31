"""Baseline, Claude Code (Pro), local Ollama, and cloud LLM agents for CatanEval v1."""

from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from .prompts import PROMPT_VERSION, ParseResult, build_messages, parse_move_response
from .replay import (
    GameSnapshot,
    derive_seed,
    replay_snapshot,
    shuffled_actions_for_position,
)
from .scorer import choose_value_fn_move_index

DEFAULT_KEYS_ENV_PATH = Path.home() / ".config" / "cataneval" / "keys.env"
BATCH_PRICE_DISCOUNT = 0.50

# Reference USD prices per 1M tokens: (input_per_m, output_per_m).
# Cloud runs refuse unpriced models unless --input-cost-per-m / --output-cost-per-m, --free-tier, or --allow-unpriced is passed.
MODEL_PRICES_PER_M: Dict[str, Tuple[float, float]] = {
    # Anthropic
    "claude-opus-5-6": (15.0, 75.0),
    "claude-opus-5": (15.0, 75.0),
    "claude-opus-4-6": (15.0, 75.0),
    "claude-opus-4-5": (15.0, 75.0),
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-sonnet-4-5": (3.0, 15.0),
    "claude-haiku-4-5": (0.80, 4.0),
    # OpenAI (supports --batch-pricing for 50% OpenAI Batch API discount)
    "gpt-5.6-sol": (2.50, 15.0),
    "gpt-5.6": (2.50, 15.0),
    "gpt-5": (1.25, 10.0),
    "gpt-5-mini": (0.25, 2.0),
    "gpt-4.1": (2.0, 8.0),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4o": (2.50, 10.0),
    "gpt-4o-mini": (0.15, 0.60),
    "o3": (2.0, 8.0),
    "o4-mini": (1.10, 4.40),
    # Gemini
    "gemini-3.8-flash": (0.30, 2.50),
    "gemini-3.7-flash": (0.30, 2.50),
    "gemini-2.5-pro": (1.25, 10.0),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.0-flash": (0.10, 0.40),
}

RETRYABLE_HTTP_CODES = {429, 500, 502, 503, 504, 529}


class QuotaExhaustedError(RuntimeError):
    """Raised when a rate-limited / free-tier API quota is exhausted so eval can pause cleanly."""


def load_keys_env(path: Path = DEFAULT_KEYS_ENV_PATH) -> int:
    """Load KEY=VALUE pairs from ~/.config/cataneval/keys.env into os.environ without overwriting existing vars.

    Never logs or returns secret values. Returns count of loaded keys.
    """
    if not path.exists():
        return 0
    loaded = 0
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export ") :].strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val
            loaded += 1
    return loaded


def lookup_model_price(model: str) -> Optional[Tuple[float, float]]:
    """Look up (input_per_m, output_per_m) by exact model name or versioned prefix."""
    clean = model.split("/")[-1]
    if clean in MODEL_PRICES_PER_M:
        return MODEL_PRICES_PER_M[clean]
    for prefix in sorted(MODEL_PRICES_PER_M.keys(), key=len, reverse=True):
        if clean.startswith(prefix + "-") or clean.startswith(prefix + "."):
            return MODEL_PRICES_PER_M[prefix]
    return None


def _is_openai_reasoning_model(model: str) -> bool:
    clean = model.split("/")[-1].lower()
    return clean.startswith(("o1", "o3", "o4", "gpt-5"))


@dataclass
class AgentDecision:
    move_number: Optional[int]  # 1-based legal move index, None if parse failed/error
    parse_status: str  # "exact", "inline", "out_of_range", "invalid", "truncated", "refusal", "api_error"
    raw_response: str = ""
    stop_reason: str = ""
    resolved_model: str = ""
    error_message: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    cache_creation_tokens: int = 0
    cache_read_tokens: int = 0
    latency_s: float = 0.0
    estimated_cost_usd: float = 0.0
    list_equiv_cost_usd: float = 0.0


class BaseAgent:
    """Common interface for all baseline and LLM exam agents."""

    name: str = "base"

    def request_params(self) -> Dict[str, Any]:
        return {"agent": self.name, "prompt_version": PROMPT_VERSION}

    def request_params_hash(self) -> str:
        raw = json.dumps(self.request_params(), sort_keys=True).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:16]

    def decide_position(self, position: Dict[str, Any]) -> AgentDecision:
        raise NotImplementedError


class RandomAgent(BaseAgent):
    """Picks uniformly at random among legal moves (seeded per position)."""

    def __init__(self, seed: int = 0) -> None:
        self.seed = seed
        self.name = f"random(seed={seed})"

    def request_params(self) -> Dict[str, Any]:
        return {"agent": self.name, "seed": self.seed}

    def decide_position(self, position: Dict[str, Any]) -> AgentDecision:
        num_moves = int(position["scoring"]["num_moves"])
        rng = random.Random(derive_seed("random_agent", self.seed, position.get("id", position["seed"])))
        choice = rng.randint(1, num_moves)
        return AgentDecision(
            move_number=choice,
            parse_status="exact",
            raw_response=f"MOVE: {choice}",
            stop_reason="baseline",
            resolved_model=self.name,
        )


class FirstLegalAgent(BaseAgent):
    """Always picks move #1 in the position's displayed move order."""

    name = "first_legal"

    def decide_position(self, position: Dict[str, Any]) -> AgentDecision:
        return AgentDecision(
            move_number=1,
            parse_status="exact",
            raw_response="MOVE: 1",
            stop_reason="baseline",
            resolved_model=self.name,
        )


class ValueFunctionAgent(BaseAgent):
    """Runs Catanatron's heuristic ValueFunctionPlayer on the replayed snapshot."""

    def __init__(self, value_fn: str = "base") -> None:
        self.value_fn = value_fn
        self.name = f"value_fn({value_fn})"

    def request_params(self) -> Dict[str, Any]:
        return {"agent": self.name, "value_fn": self.value_fn}

    def decide_position(self, position: Dict[str, Any]) -> AgentDecision:
        t0 = time.perf_counter()
        snap = GameSnapshot.from_dict(position["snapshot"])
        game = replay_snapshot(snap)
        order_variant = int(position["scoring"].get("order_variant", 0))
        actions = shuffled_actions_for_position(
            game.playable_actions,
            game_seed=snap.seed,
            action_index=len(snap.action_records),
            order_variant=order_variant,
        )
        idx = choose_value_fn_move_index(
            game,
            actions,
            value_fn=self.value_fn,
            seed=derive_seed("vf_eval", position["seed"], position["action_index"]),
        )
        dt = time.perf_counter() - t0
        return AgentDecision(
            move_number=idx + 1,
            parse_status="exact",
            raw_response=f"MOVE: {idx + 1}",
            stop_reason="baseline",
            resolved_model=self.name,
            latency_s=dt,
        )


def _retry_delay_seconds(attempt: int, retry_after_header: Optional[str]) -> float:
    if retry_after_header:
        try:
            val = float(retry_after_header.strip())
            if val > 0:
                return min(val, 60.0)
        except ValueError:
            pass
    return min(2.0 ** (attempt + 1), 30.0)


def _http_post_json(
    url: str,
    headers: Dict[str, str],
    payload: Dict[str, Any],
    timeout_s: float = 120.0,
    max_retries: int = 4,
    raise_quota_on_429: bool = False,
) -> Dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    last_err: Optional[Exception] = None
    last_status: Optional[int] = None
    for attempt in range(max_retries):
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            retry_after = e.headers.get("Retry-After") if e.headers else None
            last_status = e.code
            last_err = RuntimeError(f"HTTP {e.code} from {url}: {err_body[:1500]}")
            # Never burn extra retries when Google/provider reports a daily quota exhaustion!
            if e.code == 429 and raise_quota_on_429 and (
                "per day" in err_body.lower() or "perday" in err_body.lower()
            ):
                raise QuotaExhaustedError(str(last_err)) from e
            if e.code in RETRYABLE_HTTP_CODES and attempt + 1 < max_retries:
                time.sleep(_retry_delay_seconds(attempt, retry_after))
                continue
            if e.code == 429 and raise_quota_on_429:
                raise QuotaExhaustedError(str(last_err)) from e
            raise last_err from e
        except (urllib.error.URLError, TimeoutError) as e:
            last_err = e
            if attempt + 1 < max_retries:
                time.sleep(_retry_delay_seconds(attempt, None))
                continue
            raise
    if last_status == 429 and raise_quota_on_429:
        raise QuotaExhaustedError(f"Quota exhausted after {max_retries} attempts: {last_err}")
    raise RuntimeError(f"Request failed after {max_retries} attempts: {last_err}")


def _estimate_cost(
    input_tokens: int,
    billed_output_tokens: int,
    input_per_m: float,
    output_per_m: float,
) -> float:
    return (input_tokens * input_per_m + billed_output_tokens * output_per_m) / 1_000_000.0


def _resolve_pricing(
    model: str,
    input_cost_per_m: Optional[float],
    output_cost_per_m: Optional[float],
    allow_unpriced: bool,
    free_tier: bool = False,
    batch_pricing: bool = False,
) -> Tuple[float, float]:
    if free_tier:
        return (0.0, 0.0)
    discount = BATCH_PRICE_DISCOUNT if batch_pricing else 1.0
    if input_cost_per_m is not None and output_cost_per_m is not None:
        return (float(input_cost_per_m) * discount, float(output_cost_per_m) * discount)
    looked_up = lookup_model_price(model)
    if looked_up is not None:
        in_p = float(input_cost_per_m) if input_cost_per_m is not None else looked_up[0]
        out_p = float(output_cost_per_m) if output_cost_per_m is not None else looked_up[1]
        return (in_p * discount, out_p * discount)
    if allow_unpriced:
        return (
            float(input_cost_per_m or 0.0) * discount,
            float(output_cost_per_m or 0.0) * discount,
        )
    raise ValueError(
        f"No pricing entry found for model {model!r}. "
        "Pass --input-cost-per-m and --output-cost-per-m (or --free-tier / --allow-unpriced) so the budget cap stays accurate."
    )


def _finalize_parsed_decision(
    text: str,
    num_moves: int,
    stop_reason: str,
    truncated_reasons: set[str],
    refusal_reasons: set[str],
    resolved_model: str,
    input_tokens: int,
    output_tokens: int,
    thinking_tokens: int,
    latency_s: float,
    cost_usd: float,
    cache_creation_tokens: int = 0,
    cache_read_tokens: int = 0,
    list_equiv_cost_usd: float = 0.0,
) -> AgentDecision:
    parsed: ParseResult = parse_move_response(text, num_moves)
    status = parsed.status
    move_num = parsed.move_number
    if move_num is None:
        if stop_reason in refusal_reasons:
            status = "refusal"
        elif stop_reason in truncated_reasons:
            status = "truncated"
    return AgentDecision(
        move_number=move_num,
        parse_status=status,
        raw_response=text,
        stop_reason=stop_reason,
        resolved_model=resolved_model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        thinking_tokens=thinking_tokens,
        cache_creation_tokens=cache_creation_tokens,
        cache_read_tokens=cache_read_tokens,
        latency_s=latency_s,
        estimated_cost_usd=cost_usd,
        list_equiv_cost_usd=list_equiv_cost_usd,
    )


def find_claude_code_binary() -> str:
    """Locate Claude Code CLI binary (works from Linux, Windows, or WSL -> Windows host)."""
    env_bin = os.environ.get("CLAUDE_CODE_BIN")
    if env_bin and Path(env_bin).exists():
        return env_bin
    found = shutil.which("claude")
    if found:
        return found
    for candidate in (
        *sorted(Path("/mnt/c/Users").glob("*/.local/bin/claude.exe")),
        Path.home() / ".local" / "bin" / "claude",
    ):
        if candidate.exists():
            return str(candidate)
    raise RuntimeError(
        "Claude Code binary not found. Set CLAUDE_CODE_BIN or ensure claude(.exe) is installed."
    )


class ClaudeCodeAgent(BaseAgent):
    """Runs Claude via `claude -p` using the user's Pro subscription login.

    CRITICAL: explicitly removes ANTHROPIC_API_KEY from the subprocess environment
    so Claude Code ALWAYS uses the Pro login and never bills an API key.
    """

    def __init__(
        self,
        model: str = "claude-opus-5",
        effort: Optional[str] = None,
        binary: Optional[str] = None,
        timeout_s: float = 180.0,
    ) -> None:
        self.model = model
        self.effort = effort
        self.binary = binary or find_claude_code_binary()
        self.timeout_s = timeout_s
        self.name = f"claude-code:{model}"

    def request_params(self) -> Dict[str, Any]:
        return {
            "agent": self.name,
            "model": self.model,
            "effort": self.effort,
            "prompt_version": PROMPT_VERSION,
        }

    def build_command(self, sys_prompt: str) -> list[str]:
        cmd = [
            self.binary,
            "-p",
            "--model",
            self.model,
            "--output-format",
            "json",
            "--tools",
            "",
            "--system-prompt",
            sys_prompt,
            "--strict-mcp-config",
            "--disable-slash-commands",
            "--no-session-persistence",
        ]
        if self.effort:
            cmd.extend(["--effort", self.effort])
        return cmd

    def build_subprocess_env(self) -> Dict[str, str]:
        # Strictly strip ANTHROPIC_API_KEY so Claude Code uses Pro login, never API billing.
        return {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}

    def decide_position(self, position: Dict[str, Any]) -> AgentDecision:
        num_moves = int(position["scoring"]["num_moves"])
        sys_prompt, user_prompt = build_messages(position["prompt"], num_moves)
        cmd = self.build_command(sys_prompt)
        env = self.build_subprocess_env()

        t0 = time.perf_counter()
        proc = subprocess.run(
            cmd,
            input=user_prompt,
            text=True,
            capture_output=True,
            env=env,
            timeout=self.timeout_s,
        )
        dt = time.perf_counter() - t0

        if proc.returncode != 0:
            err_msg = (proc.stderr or "").strip()
            if not err_msg and proc.stdout:
                try:
                    err_json = json.loads(proc.stdout)
                    err_msg = str(err_json.get("result") or proc.stdout)[:500]
                except Exception:
                    err_msg = proc.stdout.strip()[:500]
            low = err_msg.lower()
            if any(k in low for k in ("rate limit", "quota", "usage limit", "hit your limit", "limit reached", "resets ")):
                raise QuotaExhaustedError(f"Claude Code plan limit reached: {err_msg}")
            raise RuntimeError(f"claude -p exited {proc.returncode}: {err_msg[:500]}")

        data = json.loads(proc.stdout)
        if data.get("is_error"):
            err_text = str(data.get("result", "Claude Code error"))
            low = err_text.lower()
            if "rate limit" in low or "quota" in low or "usage limit" in low or "hit your limit" in low:
                raise QuotaExhaustedError(f"Claude Code plan limit reached: {err_text}")
            raise RuntimeError(f"Claude Code returned error: {err_text}")

        text = str(data.get("result", ""))
        stop_reason = str(data.get("stop_reason", ""))
        usage = data.get("usage", {})
        in_tok = int(usage.get("input_tokens", 0))
        out_tok = int(usage.get("output_tokens", 0))
        cache_create = int(usage.get("cache_creation_input_tokens", 0))
        cache_read = int(usage.get("cache_read_input_tokens", 0))
        think_tok = int(usage.get("output_tokens_details", {}).get("thinking_tokens", 0))
        list_equiv = float(data.get("total_cost_usd", 0.0))

        model_usage = data.get("modelUsage", {})
        resolved_model = self.model
        if isinstance(model_usage, dict) and model_usage:
            first_key = next(iter(model_usage.keys()))
            resolved_model = str(model_usage[first_key].get("canonicalModel", first_key))

        # Out-of-pocket API spend is $0 on Pro subscription; list_equiv_cost_usd tracks plan consumption.
        return _finalize_parsed_decision(
            text=text,
            num_moves=num_moves,
            stop_reason=stop_reason,
            truncated_reasons={"max_tokens"},
            refusal_reasons={"refusal"},
            resolved_model=resolved_model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            thinking_tokens=think_tok,
            cache_creation_tokens=cache_create,
            cache_read_tokens=cache_read,
            latency_s=dt,
            cost_usd=0.0,
            list_equiv_cost_usd=list_equiv,
        )


class AnthropicAgent(BaseAgent):
    """Calls Anthropic Messages API using ANTHROPIC_API_KEY."""

    def __init__(
        self,
        model: str,
        max_tokens: int = 2048,
        temperature: Optional[float] = None,
        effort: Optional[str] = None,
        input_cost_per_m: Optional[float] = None,
        output_cost_per_m: Optional[float] = None,
        allow_unpriced: bool = False,
        batch_pricing: bool = False,
        base_url: str = "https://api.anthropic.com/v1/messages",
    ) -> None:
        load_keys_env()
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.effort = effort
        self.batch_pricing = batch_pricing
        self.input_cost_per_m, self.output_cost_per_m = _resolve_pricing(
            model,
            input_cost_per_m,
            output_cost_per_m,
            allow_unpriced,
            batch_pricing=batch_pricing,
        )
        self.base_url = base_url
        self.name = f"anthropic:{model}"
        self.api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not self.api_key:
            raise RuntimeError("ANTHROPIC_API_KEY environment variable is not set")

    def request_params(self) -> Dict[str, Any]:
        return {
            "agent": self.name,
            "model": self.model,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "effort": self.effort,
            "batch_pricing": self.batch_pricing,
            "prompt_version": PROMPT_VERSION,
        }

    def build_payload(self, sys_prompt: str, user_prompt: str) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": sys_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        if self.effort is not None:
            payload["output_config"] = {"effort": self.effort}
        return payload

    def decide_position(self, position: Dict[str, Any]) -> AgentDecision:
        num_moves = int(position["scoring"]["num_moves"])
        sys_prompt, user_prompt = build_messages(position["prompt"], num_moves)
        payload = self.build_payload(sys_prompt, user_prompt)
        headers = {
            "Content-Type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
        }
        t0 = time.perf_counter()
        data = _http_post_json(self.base_url, headers, payload)
        dt = time.perf_counter() - t0

        text = "\n".join(
            block.get("text", "")
            for block in data.get("content", [])
            if block.get("type") == "text"
        )
        usage = data.get("usage", {})
        in_tok = int(usage.get("input_tokens", 0))
        out_tok = int(usage.get("output_tokens", 0))
        stop_reason = str(data.get("stop_reason", ""))
        resolved_model = str(data.get("model", self.model))
        cost = _estimate_cost(in_tok, out_tok, self.input_cost_per_m, self.output_cost_per_m)
        return _finalize_parsed_decision(
            text=text,
            num_moves=num_moves,
            stop_reason=stop_reason,
            truncated_reasons={"max_tokens"},
            refusal_reasons={"refusal"},
            resolved_model=resolved_model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            thinking_tokens=0,
            latency_s=dt,
            cost_usd=cost,
        )


def resolve_ollama_url() -> str:
    """Resolve an Ollama OpenAI-compatible endpoint reachable from Linux or WSL."""
    if os.environ.get("OLLAMA_BASE_URL"):
        return os.environ["OLLAMA_BASE_URL"]
    candidates = ["http://127.0.0.1:11434"]
    try:
        out = subprocess.check_output(["ip", "route"], text=True, stderr=subprocess.DEVNULL)
        for line in out.splitlines():
            if line.startswith("default via "):
                candidates.append(f"http://{line.split()[2]}:11434")
    except Exception:
        pass
    for base in candidates:
        try:
            with urllib.request.urlopen(f"{base}/api/tags", timeout=1.5):
                return f"{base}/v1/chat/completions"
        except Exception:
            continue
    return "http://127.0.0.1:11434/v1/chat/completions"


class OpenAICompatibleAgent(BaseAgent):
    """Calls any OpenAI-compatible Chat Completions endpoint (OpenAI, OpenRouter, Ollama)."""

    def __init__(
        self,
        model: str,
        provider_label: str = "openai",
        base_url: str = "https://api.openai.com/v1/chat/completions",
        api_key_env: str = "OPENAI_API_KEY",
        max_tokens: int = 2048,
        temperature: Optional[float] = None,
        effort: Optional[str] = None,
        input_cost_per_m: Optional[float] = None,
        output_cost_per_m: Optional[float] = None,
        allow_unpriced: bool = False,
        batch_pricing: bool = False,
        ollama_num_ctx: Optional[int] = None,
    ) -> None:
        if api_key_env:
            load_keys_env()
        self.model = model
        self.provider_label = provider_label
        self.base_url = base_url
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.effort = effort
        self.batch_pricing = batch_pricing
        self.ollama_num_ctx = ollama_num_ctx
        is_local = provider_label == "ollama" or "localhost" in base_url or "127.0.0.1" in base_url
        self.input_cost_per_m, self.output_cost_per_m = _resolve_pricing(
            model,
            input_cost_per_m if not is_local else (input_cost_per_m or 0.0),
            output_cost_per_m if not is_local else (output_cost_per_m or 0.0),
            allow_unpriced=allow_unpriced or is_local,
            batch_pricing=batch_pricing,
        )
        self.name = f"{provider_label}:{model}"
        self.api_key = os.environ.get(api_key_env, "") if api_key_env else ""
        if api_key_env and not self.api_key and not is_local:
            raise RuntimeError(f"{api_key_env} environment variable is not set")

    def request_params(self) -> Dict[str, Any]:
        return {
            "agent": self.name,
            "model": self.model,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "effort": self.effort,
            "batch_pricing": self.batch_pricing,
            "prompt_version": PROMPT_VERSION,
        }

    def build_ollama_native_request(
        self, sys_prompt: str, user_prompt: str
    ) -> Tuple[str, Dict[str, str], Dict[str, Any]]:
        """Build a native Ollama `/api/chat` request so `options.num_ctx` is honored."""
        if self.ollama_num_ctx is None:
            raise ValueError("build_ollama_native_request requires ollama_num_ctx to be set")
        if int(self.ollama_num_ctx) < 1:
            raise ValueError("ollama_num_ctx must be a positive integer")
        base = self.base_url.rstrip("/")
        if "/v1/" in base:
            root_url = base.split("/v1/", 1)[0]
        elif base.endswith("/v1"):
            root_url = base[:-3]
        else:
            root_url = base
        url = f"{root_url.rstrip('/')}/api/chat"
        headers = {"Content-Type": "application/json"}
        opts: Dict[str, Any] = {
            "num_ctx": int(self.ollama_num_ctx),
            "num_predict": int(self.max_tokens),
        }
        if self.temperature is not None:
            opts["temperature"] = self.temperature
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "stream": False,
            "options": opts,
        }
        if self.effort is not None:
            eff = self.effort.strip().lower()
            if eff == "none":
                payload["think"] = False
            elif eff in ("low", "medium", "high"):
                payload["think"] = eff
            else:
                payload["think"] = True
        return url, headers, payload

    def build_payload(self, sys_prompt: str, user_prompt: str) -> Dict[str, Any]:
        reasoning = self.provider_label == "openai" and _is_openai_reasoning_model(self.model)
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if reasoning:
            payload["max_completion_tokens"] = self.max_tokens
            if self.effort is not None:
                payload["reasoning_effort"] = self.effort
        else:
            payload["max_tokens"] = self.max_tokens
            if self.temperature is not None:
                payload["temperature"] = self.temperature
            if self.effort is not None:
                payload["reasoning_effort"] = self.effort
        return payload

    def decide_position(self, position: Dict[str, Any]) -> AgentDecision:
        num_moves = int(position["scoring"]["num_moves"])
        sys_prompt, user_prompt = build_messages(position["prompt"], num_moves)
        payload = self.build_payload(sys_prompt, user_prompt)
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        t0 = time.perf_counter()
        data = _http_post_json(self.base_url, headers, payload, timeout_s=180.0)
        dt = time.perf_counter() - t0

        choices = data.get("choices", [])
        msg = choices[0].get("message", {}) if choices else {}
        text = msg.get("content") or ""
        refusal = msg.get("refusal")
        finish_reason = str(choices[0].get("finish_reason", "")) if choices else ""
        if refusal and not text:
            finish_reason = "refusal"

        usage = data.get("usage", {})
        in_tok = int(usage.get("prompt_tokens", 0))
        out_tok = int(usage.get("completion_tokens", 0))
        think_tok = int(usage.get("completion_tokens_details", {}).get("reasoning_tokens", 0))
        resolved_model = str(data.get("model", self.model))
        cost = _estimate_cost(in_tok, out_tok, self.input_cost_per_m, self.output_cost_per_m)
        return _finalize_parsed_decision(
            text=text,
            num_moves=num_moves,
            stop_reason=finish_reason,
            truncated_reasons={"length"},
            refusal_reasons={"refusal", "content_filter"},
            resolved_model=resolved_model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            thinking_tokens=think_tok,
            latency_s=dt,
            cost_usd=cost,
        )


class GeminiAgent(BaseAgent):
    """Calls Google Gemini generateContent REST API using x-goog-api-key header (never in URL)."""

    def __init__(
        self,
        model: str,
        max_tokens: int = 2048,
        temperature: Optional[float] = None,
        effort: Optional[str] = None,
        input_cost_per_m: Optional[float] = None,
        output_cost_per_m: Optional[float] = None,
        allow_unpriced: bool = False,
        free_tier: bool = False,
        min_interval_s: float = 0.0,
    ) -> None:
        load_keys_env()
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.effort = effort
        self.free_tier = free_tier
        self.min_interval_s = min_interval_s
        self._last_call_t = 0.0
        self.input_cost_per_m, self.output_cost_per_m = _resolve_pricing(
            model,
            input_cost_per_m,
            output_cost_per_m,
            allow_unpriced,
            free_tier=free_tier,
        )
        self.name = f"gemini:{model}"
        self.api_key = os.environ.get("GEMINI_API_KEY", "")
        if not self.api_key:
            raise RuntimeError(
                "GEMINI_API_KEY is not set (checked environment and ~/.config/cataneval/keys.env)"
            )

    def request_params(self) -> Dict[str, Any]:
        return {
            "agent": self.name,
            "model": self.model,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "effort": self.effort,
            "free_tier": self.free_tier,
            "prompt_version": PROMPT_VERSION,
        }

    def build_request(
        self, sys_prompt: str, user_prompt: str
    ) -> Tuple[str, Dict[str, str], Dict[str, Any]]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.api_key,
        }
        gen_cfg: Dict[str, Any] = {"maxOutputTokens": self.max_tokens}
        if self.temperature is not None:
            gen_cfg["temperature"] = self.temperature
        payload = {
            "systemInstruction": {"parts": [{"text": sys_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": gen_cfg,
        }
        return url, headers, payload

    def decide_position(self, position: Dict[str, Any]) -> AgentDecision:
        if self.min_interval_s > 0.0 and self._last_call_t > 0.0:
            wait = self.min_interval_s - (time.perf_counter() - self._last_call_t)
            if wait > 0:
                time.sleep(wait)

        num_moves = int(position["scoring"]["num_moves"])
        sys_prompt, user_prompt = build_messages(position["prompt"], num_moves)
        url, headers, payload = self.build_request(sys_prompt, user_prompt)
        t0 = time.perf_counter()
        self._last_call_t = t0
        data = _http_post_json(
            url,
            headers,
            payload,
            max_retries=3 if self.free_tier else 4,
            raise_quota_on_429=self.free_tier,
        )
        dt = time.perf_counter() - t0

        candidates = data.get("candidates", [])
        parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
        text = "\n".join(p.get("text", "") for p in parts if not p.get("thought"))
        finish_reason = str(candidates[0].get("finishReason", "")) if candidates else ""

        meta = data.get("usageMetadata", {})
        in_tok = int(meta.get("promptTokenCount", 0))
        cand_tok = int(meta.get("candidatesTokenCount", 0))
        think_tok = int(meta.get("thoughtsTokenCount", 0))
        billed_out = cand_tok + think_tok
        resolved_model = str(data.get("modelVersion", self.model))
        cost = _estimate_cost(in_tok, billed_out, self.input_cost_per_m, self.output_cost_per_m)
        return _finalize_parsed_decision(
            text=text,
            num_moves=num_moves,
            stop_reason=finish_reason,
            truncated_reasons={"MAX_TOKENS"},
            refusal_reasons={"SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST"},
            resolved_model=resolved_model,
            input_tokens=in_tok,
            output_tokens=cand_tok,
            thinking_tokens=think_tok,
            latency_s=dt,
            cost_usd=cost,
        )


def create_agent(
    spec: str,
    seed: int = 0,
    max_tokens: int = 2048,
    temperature: Optional[float] = None,
    effort: Optional[str] = None,
    input_cost_per_m: Optional[float] = None,
    output_cost_per_m: Optional[float] = None,
    allow_unpriced: bool = False,
    free_tier: bool = False,
    batch_pricing: bool = False,
    min_interval_s: float = 0.0,
    ollama_num_ctx: Optional[int] = None,
) -> BaseAgent:
    """Instantiate an agent from a CLI spec string.

    Supported specs:
      - random, first_legal, value_fn[:base|contender]
      - claude-code:<model>   (runs `claude -p` on Pro login; never uses ANTHROPIC_API_KEY)
      - anthropic:<model>
      - openai:<model>        (supports --batch-pricing for 50% OpenAI Batch discount)
      - openrouter:<model>
      - gemini:<model>        (loads GEMINI_API_KEY from ~/.config/cataneval/keys.env; supports --free-tier)
      - ollama:<model>        (auto-discovers local/Windows Ollama host)
    """
    if spec == "random":
        return RandomAgent(seed=seed)
    if spec == "first_legal":
        return FirstLegalAgent()
    if spec == "value_fn":
        return ValueFunctionAgent(value_fn="base")
    if spec.startswith("value_fn:"):
        return ValueFunctionAgent(value_fn=spec.split(":", 1)[1])
    if ":" not in spec:
        raise ValueError(f"Unknown agent spec: {spec!r}")

    provider, model = spec.split(":", 1)
    if provider == "claude-code":
        return ClaudeCodeAgent(model=model, effort=effort)
    if provider == "anthropic":
        return AnthropicAgent(
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            effort=effort,
            input_cost_per_m=input_cost_per_m,
            output_cost_per_m=output_cost_per_m,
            allow_unpriced=allow_unpriced,
            batch_pricing=batch_pricing,
        )
    if provider == "openai":
        return OpenAICompatibleAgent(
            model=model,
            provider_label="openai",
            base_url="https://api.openai.com/v1/chat/completions",
            api_key_env="OPENAI_API_KEY",
            max_tokens=max_tokens,
            temperature=temperature,
            effort=effort,
            input_cost_per_m=input_cost_per_m,
            output_cost_per_m=output_cost_per_m,
            allow_unpriced=allow_unpriced,
            batch_pricing=batch_pricing,
        )
    if provider == "openrouter":
        return OpenAICompatibleAgent(
            model=model,
            provider_label="openrouter",
            base_url="https://openrouter.ai/api/v1/chat/completions",
            api_key_env="OPENROUTER_API_KEY",
            max_tokens=max_tokens,
            temperature=temperature,
            effort=effort,
            input_cost_per_m=input_cost_per_m,
            output_cost_per_m=output_cost_per_m,
            allow_unpriced=allow_unpriced,
            batch_pricing=batch_pricing,
        )
    if provider == "ollama":
        return OpenAICompatibleAgent(
            model=model,
            provider_label="ollama",
            base_url=resolve_ollama_url(),
            api_key_env="",
            max_tokens=max_tokens,
            temperature=temperature,
            effort=effort,
            input_cost_per_m=0.0,
            output_cost_per_m=0.0,
            allow_unpriced=True,
            ollama_num_ctx=ollama_num_ctx,
        )
    if provider == "gemini":
        return GeminiAgent(
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            effort=effort,
            input_cost_per_m=input_cost_per_m,
            output_cost_per_m=output_cost_per_m,
            allow_unpriced=allow_unpriced,
            free_tier=free_tier,
            min_interval_s=min_interval_s,
        )
    raise ValueError(f"Unsupported agent provider: {provider!r}")
