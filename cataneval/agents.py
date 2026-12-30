"""Baseline and LLM agents for CatanEval v1 (zero external SDK dependencies)."""

from __future__ import annotations

import json
import os
import random
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, Optional

from .prompts import ParseResult, build_messages, parse_move_response
from .replay import GameSnapshot, canonical_sort_actions, replay_snapshot
from .scorer import choose_value_fn_move_index, derive_seed


@dataclass
class AgentDecision:
    move_number: Optional[int]  # 1-based legal move index, None if parse failed
    parse_status: str
    raw_response: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    latency_s: float = 0.0
    estimated_cost_usd: float = 0.0


class BaseAgent:
    """Common interface for all baseline and LLM exam agents."""

    name: str = "base"

    def decide_position(self, position: Dict[str, Any]) -> AgentDecision:
        raise NotImplementedError


class RandomAgent(BaseAgent):
    """Picks uniformly at random among legal moves (seeded per position)."""

    def __init__(self, seed: int = 0) -> None:
        self.seed = seed
        self.name = f"random(seed={seed})"

    def decide_position(self, position: Dict[str, Any]) -> AgentDecision:
        num_moves = int(position["scoring"]["num_moves"])
        rng = random.Random(derive_seed("random_agent", self.seed, position.get("id", position["seed"])))
        choice = rng.randint(1, num_moves)
        return AgentDecision(move_number=choice, parse_status="exact", raw_response=f"MOVE: {choice}")


class FirstLegalAgent(BaseAgent):
    """Always picks move #1 in canonical order (sanity baseline)."""

    name = "first_legal"

    def decide_position(self, position: Dict[str, Any]) -> AgentDecision:
        return AgentDecision(move_number=1, parse_status="exact", raw_response="MOVE: 1")


class ValueFunctionAgent(BaseAgent):
    """Runs Catanatron's heuristic ValueFunctionPlayer on the replayed snapshot."""

    def __init__(self, value_fn: str = "base") -> None:
        self.value_fn = value_fn
        self.name = f"value_fn({value_fn})"

    def decide_position(self, position: Dict[str, Any]) -> AgentDecision:
        t0 = time.perf_counter()
        snap = GameSnapshot.from_dict(position["snapshot"])
        game = replay_snapshot(snap)
        actions = canonical_sort_actions(game.playable_actions)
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
            latency_s=dt,
        )


def _http_post_json(
    url: str,
    headers: Dict[str, str],
    payload: Dict[str, Any],
    timeout_s: float = 90.0,
    max_retries: int = 3,
) -> Dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    last_err: Optional[Exception] = None
    for attempt in range(max_retries):
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            last_err = RuntimeError(f"HTTP {e.code} from {url}: {err_body[:400]}")
            if e.code in (429, 500, 502, 503, 504) and attempt + 1 < max_retries:
                time.sleep(2.0 ** attempt)
                continue
            raise last_err from e
        except (urllib.error.URLError, TimeoutError) as e:
            last_err = e
            if attempt + 1 < max_retries:
                time.sleep(2.0 ** attempt)
                continue
            raise
    raise RuntimeError(f"Request failed after {max_retries} attempts: {last_err}")


def _estimate_cost(
    input_tokens: int,
    output_tokens: int,
    input_per_m: float,
    output_per_m: float,
) -> float:
    return (input_tokens * input_per_m + output_tokens * output_per_m) / 1_000_000.0


class AnthropicAgent(BaseAgent):
    """Calls Anthropic Messages API using ANTHROPIC_API_KEY."""

    def __init__(
        self,
        model: str,
        max_tokens: int = 512,
        temperature: float = 0.0,
        input_cost_per_m: float = 3.0,
        output_cost_per_m: float = 15.0,
        base_url: str = "https://api.anthropic.com/v1/messages",
    ) -> None:
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.input_cost_per_m = input_cost_per_m
        self.output_cost_per_m = output_cost_per_m
        self.base_url = base_url
        self.name = f"anthropic:{model}"
        self.api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not self.api_key:
            raise RuntimeError("ANTHROPIC_API_KEY environment variable is not set")

    def decide_position(self, position: Dict[str, Any]) -> AgentDecision:
        num_moves = int(position["scoring"]["num_moves"])
        sys_prompt, user_prompt = build_messages(position["prompt"], num_moves)
        payload = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "system": sys_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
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
        parsed: ParseResult = parse_move_response(text, num_moves)
        return AgentDecision(
            move_number=parsed.move_number,
            parse_status=parsed.status,
            raw_response=text,
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_s=dt,
            estimated_cost_usd=_estimate_cost(
                in_tok, out_tok, self.input_cost_per_m, self.output_cost_per_m
            ),
        )


class OpenAICompatibleAgent(BaseAgent):
    """Calls any OpenAI-compatible Chat Completions endpoint (OpenAI, OpenRouter, Groq, Ollama)."""

    def __init__(
        self,
        model: str,
        provider_label: str = "openai",
        base_url: str = "https://api.openai.com/v1/chat/completions",
        api_key_env: str = "OPENAI_API_KEY",
        max_tokens: int = 512,
        temperature: float = 0.0,
        input_cost_per_m: float = 2.5,
        output_cost_per_m: float = 10.0,
    ) -> None:
        self.model = model
        self.base_url = base_url
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.input_cost_per_m = input_cost_per_m
        self.output_cost_per_m = output_cost_per_m
        self.name = f"{provider_label}:{model}"
        self.api_key = os.environ.get(api_key_env, "")
        if api_key_env and not self.api_key and "localhost" not in base_url and "127.0.0.1" not in base_url:
            raise RuntimeError(f"{api_key_env} environment variable is not set")

    def decide_position(self, position: Dict[str, Any]) -> AgentDecision:
        num_moves = int(position["scoring"]["num_moves"])
        sys_prompt, user_prompt = build_messages(position["prompt"], num_moves)
        payload = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        t0 = time.perf_counter()
        data = _http_post_json(self.base_url, headers, payload)
        dt = time.perf_counter() - t0

        choices = data.get("choices", [])
        text = choices[0]["message"]["content"] if choices else ""
        usage = data.get("usage", {})
        in_tok = int(usage.get("prompt_tokens", 0))
        out_tok = int(usage.get("completion_tokens", 0))
        parsed = parse_move_response(text or "", num_moves)
        return AgentDecision(
            move_number=parsed.move_number,
            parse_status=parsed.status,
            raw_response=text or "",
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_s=dt,
            estimated_cost_usd=_estimate_cost(
                in_tok, out_tok, self.input_cost_per_m, self.output_cost_per_m
            ),
        )


class GeminiAgent(BaseAgent):
    """Calls Google Gemini generateContent REST API using GEMINI_API_KEY."""

    def __init__(
        self,
        model: str,
        max_tokens: int = 512,
        temperature: float = 0.0,
        input_cost_per_m: float = 1.25,
        output_cost_per_m: float = 5.0,
    ) -> None:
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.input_cost_per_m = input_cost_per_m
        self.output_cost_per_m = output_cost_per_m
        self.name = f"gemini:{model}"
        self.api_key = os.environ.get("GEMINI_API_KEY", "")
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY environment variable is not set")

    def decide_position(self, position: Dict[str, Any]) -> AgentDecision:
        num_moves = int(position["scoring"]["num_moves"])
        sys_prompt, user_prompt = build_messages(position["prompt"], num_moves)
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent?key={self.api_key}"
        )
        payload = {
            "systemInstruction": {"parts": [{"text": sys_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": self.temperature,
                "maxOutputTokens": self.max_tokens,
            },
        }
        t0 = time.perf_counter()
        data = _http_post_json(url, {"Content-Type": "application/json"}, payload)
        dt = time.perf_counter() - t0

        candidates = data.get("candidates", [])
        parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
        text = "\n".join(p.get("text", "") for p in parts)
        meta = data.get("usageMetadata", {})
        in_tok = int(meta.get("promptTokenCount", 0))
        out_tok = int(meta.get("candidatesTokenCount", 0))
        parsed = parse_move_response(text, num_moves)
        return AgentDecision(
            move_number=parsed.move_number,
            parse_status=parsed.status,
            raw_response=text,
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_s=dt,
            estimated_cost_usd=_estimate_cost(
                in_tok, out_tok, self.input_cost_per_m, self.output_cost_per_m
            ),
        )


def create_agent(
    spec: str,
    seed: int = 0,
    max_tokens: int = 512,
    temperature: float = 0.0,
    input_cost_per_m: Optional[float] = None,
    output_cost_per_m: Optional[float] = None,
) -> BaseAgent:
    """Instantiate an agent from a CLI spec string.

    Supported specs:
      - random
      - first_legal
      - value_fn / value_fn:base / value_fn:contender
      - anthropic:<model>
      - openai:<model>
      - openrouter:<model>
      - gemini:<model>
      - ollama:<model>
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
    if provider == "anthropic":
        return AnthropicAgent(
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            input_cost_per_m=input_cost_per_m if input_cost_per_m is not None else 3.0,
            output_cost_per_m=output_cost_per_m if output_cost_per_m is not None else 15.0,
        )
    if provider == "openai":
        return OpenAICompatibleAgent(
            model=model,
            provider_label="openai",
            base_url="https://api.openai.com/v1/chat/completions",
            api_key_env="OPENAI_API_KEY",
            max_tokens=max_tokens,
            temperature=temperature,
            input_cost_per_m=input_cost_per_m if input_cost_per_m is not None else 2.5,
            output_cost_per_m=output_cost_per_m if output_cost_per_m is not None else 10.0,
        )
    if provider == "openrouter":
        return OpenAICompatibleAgent(
            model=model,
            provider_label="openrouter",
            base_url="https://openrouter.ai/api/v1/chat/completions",
            api_key_env="OPENROUTER_API_KEY",
            max_tokens=max_tokens,
            temperature=temperature,
            input_cost_per_m=input_cost_per_m if input_cost_per_m is not None else 2.0,
            output_cost_per_m=output_cost_per_m if output_cost_per_m is not None else 8.0,
        )
    if provider == "ollama":
        return OpenAICompatibleAgent(
            model=model,
            provider_label="ollama",
            base_url=os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1/chat/completions"),
            api_key_env="",
            max_tokens=max_tokens,
            temperature=temperature,
            input_cost_per_m=0.0,
            output_cost_per_m=0.0,
        )
    if provider == "gemini":
        return GeminiAgent(
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            input_cost_per_m=input_cost_per_m if input_cost_per_m is not None else 1.25,
            output_cost_per_m=output_cost_per_m if output_cost_per_m is not None else 5.0,
        )
    raise ValueError(f"Unsupported agent provider: {provider!r}")
