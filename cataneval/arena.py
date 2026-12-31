"""Full 4-player CatanEval v2.0/v2.1 Arena: Williams blocks, external TradeSession, counters, chat, private notes, decision-level resume."""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import threading
import time
from urllib.parse import parse_qsl
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, wait as wait_futures
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from catanatron.game import Game
from catanatron.models.enums import (
    RESOURCES,
    Action,
    ActionPrompt,
    ActionRecord,
    ActionType,
)
from catanatron.models.player import Color
from catanatron.players import ValueFunctionPlayer
from catanatron.state_functions import (
    get_player_freqdeck,
    player_key,
    player_num_resource_cards,
    player_resource_freqdeck_contains,
)

from .agents import (
    AnthropicAgent,
    BaseAgent,
    ClaudeCodeAgent,
    GeminiAgent,
    OpenAICompatibleAgent,
    QuotaExhaustedError,
    _estimate_cost,
    _http_post_json,
    create_agent,
)
from .fast_catan import install_fast_rollouts
from .render import render_position
from .replay import (
    COLOR_BY_VALUE,
    GameSnapshot,
    derive_seed,
    deserialize_action,
    serialize_action,
    shuffled_actions_for_position,
)
from .scorer import DEFAULT_DICE_LIST_LENGTH, _choose_steal_resource, generate_dice_stream
from .trading import (
    BOT_COUNTER_MARGIN_DEFAULT,
    BOT_PROPOSE_MARGIN_DEFAULT,
    MAX_CARDS_PER_SIDE_DEFAULT,
    MAX_CHAT_LEN,
    MAX_NOTE_LEN,
    MAX_OFFERS_PER_TURN_DEFAULT,
    TABLE_TALK_WINDOW,
    TRADE_LEDGER_WINDOW,
    TradeOffer,
    TradeRecord,
    TradeResponse,
    TradeValueFunctionBot,
    can_offer_domestic_trade,
    commit_domestic_trade,
    execute_counter_swap,
    offerer_can_afford_counter,
    random_valid_counter_offer,
    random_valid_trade_offer,
    responder_can_afford,
    validate_counter_offer,
    validate_trade_offer,
    verify_game_invariants,
)
from .v2_prompts import (
    V2_FEATURE_PROMPT_VERSION,
    V2_PROMPT_VERSION,
    build_batched_discard_prompt,
    build_trade_confirm_prompt,
    build_trade_response_prompt,
    build_turn_user_prompt,
    build_v2_system_prompt,
    parse_batched_discard_action,
    parse_trade_confirm_action,
    parse_trade_response_action,
    parse_turn_action,
)

# Seat colors are permanently bound to seats 0..3 so color is never confounded with agent.
SEAT_COLORS: Tuple[Color, Color, Color, Color] = (
    Color.RED,
    Color.BLUE,
    Color.ORANGE,
    Color.WHITE,
)

# Three complementary 4x4 Williams squares:
# - Within EVERY single block (4 games): each agent plays each seat once AND directly precedes
#   every other agent once within seats (0->1, 1->2, 2->3).
# - Across every 3 blocks: the cyclic wraparound transitions (WHITE -> RED) also cover all 12
#   directed agent pairs exactly once.
WILLIAMS_SQUARES: Tuple[Tuple[Tuple[int, int, int, int], ...], ...] = (
    (
        (0, 1, 3, 2),
        (1, 2, 0, 3),
        (2, 3, 1, 0),
        (3, 0, 2, 1),
    ),
    (
        (0, 2, 1, 3),
        (2, 3, 0, 1),
        (3, 1, 2, 0),
        (1, 0, 3, 2),
    ),
    (
        (0, 3, 2, 1),
        (3, 1, 0, 2),
        (1, 2, 3, 0),
        (2, 0, 1, 3),
    ),
)
WILLIAMS_SQUARE: Tuple[Tuple[int, int, int, int], ...] = WILLIAMS_SQUARES[0]


class BudgetCapExceededError(RuntimeError):
    """Raised before making a call when worst-case spend would exceed max_budget_usd."""


class ArenaAPIError(RuntimeError):
    """Raised when an LLM API / subprocess call fails; pauses arena cleanly without fallback."""


def create_fixed_seat_game(
    seed: int,
    vps_to_win: int = 10,
    discard_limit: int = 7,
    friendly_robber: bool = False,
    player_cls: type = ValueFunctionPlayer,
) -> Game:
    """Create a deterministic 4-player Game with exact fixed seating order SEAT_COLORS."""
    probe_rng = random.Random(seed)
    perm = probe_rng.sample([0, 1, 2, 3], 4)
    pre_colors: List[Optional[Color]] = [None, None, None, None]
    for out_idx, in_idx in enumerate(perm):
        pre_colors[in_idx] = SEAT_COLORS[out_idx]
    players = [player_cls(c) for c in pre_colors]  # type: ignore[arg-type]
    game = Game(
        players=players,
        seed=seed,
        discard_limit=discard_limit,
        friendly_robber=friendly_robber,
        vps_to_win=vps_to_win,
    )
    if tuple(game.state.colors) != SEAT_COLORS:
        raise RuntimeError(
            f"Fixed seating assertion failed: got {game.state.colors}, expected {SEAT_COLORS}"
        )
    return game


@dataclass
class LLMCallResult:
    text: str
    stop_reason: str = ""
    resolved_model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    latency_s: float = 0.0
    estimated_cost_usd: float = 0.0
    list_equiv_cost_usd: float = 0.0


def _is_truncated_stop(stop_reason: str) -> bool:
    return stop_reason.strip().upper() in ("MAX_TOKENS", "LENGTH")


_GEMINI_RATE_LOCK = threading.Lock()
_GEMINI_LAST_CALL_T = 0.0


def _call_llm_agent(agent: BaseAgent, sys_prompt: str, user_prompt: str) -> LLMCallResult:
    """Invoke any v1 LLM adapter with custom v2 prompts. Raises QuotaExhaustedError or ArenaAPIError on failure."""
    global _GEMINI_LAST_CALL_T
    t0 = time.perf_counter()

    if isinstance(agent, GeminiAgent):
        if agent.min_interval_s > 0.0:
            with _GEMINI_RATE_LOCK:
                now = time.perf_counter()
                if _GEMINI_LAST_CALL_T > 0.0:
                    wait = agent.min_interval_s - (now - _GEMINI_LAST_CALL_T)
                    if wait > 0:
                        time.sleep(wait)
                _GEMINI_LAST_CALL_T = time.perf_counter()
                agent._last_call_t = _GEMINI_LAST_CALL_T
        url, headers, payload = agent.build_request(sys_prompt, user_prompt)
        try:
            data = _http_post_json(
                url,
                headers,
                payload,
                max_retries=3 if agent.free_tier else 4,
                raise_quota_on_429=agent.free_tier,
            )
        except QuotaExhaustedError:
            raise
        except Exception as exc:
            raise ArenaAPIError(f"Gemini API error: {exc}") from exc
        dt = time.perf_counter() - t0
        cands = data.get("candidates") or []
        parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
        text = "\n".join(p.get("text", "") for p in parts if not p.get("thought"))
        stop = str(cands[0].get("finishReason") or "") if cands else ""
        meta = data.get("usageMetadata") or {}
        in_tok = int(meta.get("promptTokenCount") or 0)
        out_tok = int(meta.get("candidatesTokenCount") or 0)
        think_tok = int(meta.get("thoughtsTokenCount") or 0)
        cost = _estimate_cost(in_tok, out_tok + think_tok, agent.input_cost_per_m, agent.output_cost_per_m)
        return LLMCallResult(
            text=text,
            stop_reason=stop,
            resolved_model=str(data.get("modelVersion") or agent.model),
            input_tokens=in_tok,
            output_tokens=out_tok,
            thinking_tokens=think_tok,
            latency_s=dt,
            estimated_cost_usd=cost,
        )

    if isinstance(agent, ClaudeCodeAgent):
        import subprocess

        cmd = agent.build_command(sys_prompt)
        env = agent.build_subprocess_env()
        try:
            proc = subprocess.run(
                cmd,
                input=user_prompt,
                text=True,
                capture_output=True,
                env=env,
                timeout=agent.timeout_s,
            )
        except Exception as exc:
            raise ArenaAPIError(f"Claude Code subprocess error: {exc}") from exc
        dt = time.perf_counter() - t0
        if proc.returncode != 0:
            err_msg = (proc.stderr or "").strip()
            if not err_msg and proc.stdout:
                try:
                    err_msg = str((json.loads(proc.stdout) or {}).get("result") or proc.stdout)[:500]
                except Exception:
                    err_msg = proc.stdout.strip()[:500]
            low = err_msg.lower()
            if any(k in low for k in ("rate limit", "quota", "usage limit", "hit your limit", "limit reached", "resets ")):
                raise QuotaExhaustedError(f"Claude Code plan limit reached: {err_msg}")
            raise ArenaAPIError(f"claude -p exited {proc.returncode}: {err_msg[:500]}")
        try:
            data = json.loads(proc.stdout)
        except Exception as exc:
            raise ArenaAPIError(f"Claude Code invalid JSON output: {exc}") from exc
        if data.get("is_error"):
            err_text = str(data.get("result") or "Claude Code error")
            low = err_text.lower()
            if any(k in low for k in ("rate limit", "quota", "usage limit", "hit your limit", "limit reached", "resets ")):
                raise QuotaExhaustedError(f"Claude Code plan limit reached: {err_text}")
            raise ArenaAPIError(f"Claude Code error: {err_text}")
        usage = data.get("usage") or {}
        in_tok = (
            int(usage.get("input_tokens") or 0)
            + int(usage.get("cache_creation_input_tokens") or 0)
            + int(usage.get("cache_read_input_tokens") or 0)
        )
        out_tok = int(usage.get("output_tokens") or 0)
        out_details = usage.get("output_tokens_details") or {}
        think_tok = int(out_details.get("thinking_tokens") or 0)
        model_usage = data.get("modelUsage") or {}
        resolved = agent.model
        if isinstance(model_usage, dict) and model_usage:
            fk = next(iter(model_usage.keys()))
            resolved = str((model_usage[fk] or {}).get("canonicalModel") or fk)
        return LLMCallResult(
            text=str(data.get("result") or ""),
            stop_reason=str(data.get("stop_reason") or ""),
            resolved_model=resolved,
            input_tokens=in_tok,
            output_tokens=out_tok,
            thinking_tokens=think_tok,
            latency_s=dt,
            estimated_cost_usd=0.0,
            list_equiv_cost_usd=float(data.get("total_cost_usd") or 0.0),
        )

    if isinstance(agent, OpenAICompatibleAgent):
        # Native Ollama `/api/chat` path when `--ollama-num-ctx` is explicitly set.
        if agent.provider_label == "ollama" and getattr(agent, "ollama_num_ctx", None) is not None:
            url, headers, payload = agent.build_ollama_native_request(sys_prompt, user_prompt)
            try:
                data = _http_post_json(url, headers, payload, timeout_s=180.0)
            except QuotaExhaustedError:
                raise
            except Exception as exc:
                raise ArenaAPIError(f"Ollama native /api/chat error: {exc}") from exc
            dt = time.perf_counter() - t0
            msg = data.get("message") or {}
            text = msg.get("content") or ""
            stop = str(data.get("done_reason") or "")
            in_tok = int(data.get("prompt_eval_count") or 0)
            out_tok = int(data.get("eval_count") or 0)
            cost = _estimate_cost(in_tok, out_tok, agent.input_cost_per_m, agent.output_cost_per_m)
            return LLMCallResult(
                text=text,
                stop_reason=stop,
                resolved_model=str(data.get("model") or agent.model),
                input_tokens=in_tok,
                output_tokens=out_tok,
                thinking_tokens=0,
                latency_s=dt,
                estimated_cost_usd=cost,
            )

        payload = agent.build_payload(sys_prompt, user_prompt)
        headers = {"Content-Type": "application/json"}
        if agent.api_key:
            headers["Authorization"] = f"Bearer {agent.api_key}"
        try:
            data = _http_post_json(agent.base_url, headers, payload, timeout_s=180.0)
        except QuotaExhaustedError:
            raise
        except Exception as exc:
            raise ArenaAPIError(f"OpenAI-compatible API error: {exc}") from exc
        dt = time.perf_counter() - t0
        choices = data.get("choices") or []
        msg = (choices[0].get("message") or {}) if choices else {}
        text = msg.get("content") or ""
        stop = str(choices[0].get("finish_reason") or "") if choices else ""
        if msg.get("refusal") and not text:
            stop = "refusal"
        usage = data.get("usage") or {}
        in_tok = int(usage.get("prompt_tokens") or 0)
        out_tok = int(usage.get("completion_tokens") or 0)
        comp_details = usage.get("completion_tokens_details") or {}
        think_tok = int(comp_details.get("reasoning_tokens") or 0)
        cost = _estimate_cost(in_tok, out_tok, agent.input_cost_per_m, agent.output_cost_per_m)
        return LLMCallResult(
            text=text,
            stop_reason=stop,
            resolved_model=str(data.get("model") or agent.model),
            input_tokens=in_tok,
            output_tokens=out_tok,
            thinking_tokens=think_tok,
            latency_s=dt,
            estimated_cost_usd=cost,
        )

    if isinstance(agent, AnthropicAgent):
        payload = agent.build_payload(sys_prompt, user_prompt)
        headers = {
            "Content-Type": "application/json",
            "x-api-key": agent.api_key,
            "anthropic-version": "2023-06-01",
        }
        try:
            data = _http_post_json(agent.base_url, headers, payload)
        except QuotaExhaustedError:
            raise
        except Exception as exc:
            raise ArenaAPIError(f"Anthropic API error: {exc}") from exc
        dt = time.perf_counter() - t0
        text = "\n".join(
            b.get("text", "") for b in (data.get("content") or []) if b.get("type") == "text"
        )
        usage = data.get("usage") or {}
        in_tok = int(usage.get("input_tokens") or 0)
        out_tok = int(usage.get("output_tokens") or 0)
        cost = _estimate_cost(in_tok, out_tok, agent.input_cost_per_m, agent.output_cost_per_m)
        return LLMCallResult(
            text=text,
            stop_reason=str(data.get("stop_reason") or ""),
            resolved_model=str(data.get("model") or agent.model),
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_s=dt,
            estimated_cost_usd=cost,
        )

    raise TypeError(f"Unsupported LLM agent type for arena: {type(agent)!r}")


def _worst_case_call_cost(agent: BaseAgent, prompt_chars: int) -> float:
    """Conservative upper bound on a single LLM call's cash USD cost (for pre-call budget check)."""
    if isinstance(agent, ClaudeCodeAgent):
        return 0.0
    in_p = float(getattr(agent, "input_cost_per_m", 0.0))
    out_p = float(getattr(agent, "output_cost_per_m", 0.0))
    max_tok = int(getattr(agent, "max_tokens", 4096))
    est_in = max(500, prompt_chars // 2)
    return _estimate_cost(est_in, max_tok, in_p, out_p)


def _load_jsonl(path: Path, repair_torn_tail: bool = True) -> List[Dict[str, Any]]:
    """Load JSONL entries cleanly; if the final line was torn mid-write, truncate to last valid newline."""
    if not path.exists():
        return []
    raw_bytes = path.read_bytes()
    if not raw_bytes:
        return []

    lines = raw_bytes.splitlines(keepends=True)
    entries: List[Dict[str, Any]] = []
    valid_end = 0
    needs_truncate = False
    needs_trailing_newline = False

    for idx, line_bytes in enumerate(lines):
        stripped = line_bytes.strip()
        if not stripped:
            valid_end += len(line_bytes)
            continue
        try:
            obj = json.loads(stripped.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            if idx == len(lines) - 1 and repair_torn_tail:
                needs_truncate = True
                break
            raise
        entries.append(obj)
        valid_end += len(line_bytes)
        if idx == len(lines) - 1 and not line_bytes.endswith(b"\n"):
            needs_trailing_newline = True

    if repair_torn_tail and needs_truncate:
        with path.open("r+b") as f:
            f.truncate(valid_end)
            f.flush()
            os.fsync(f.fileno())
    elif repair_torn_tail and needs_trailing_newline:
        with path.open("ab") as f:
            f.write(b"\n")
            f.flush()
            os.fsync(f.fileno())

    return entries


def _append_log(path: Optional[Path], entry: Dict[str, Any]) -> None:
    """Append one JSONL record durably (flush + fsync)."""
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(entry) + "\n")
        f.flush()
        os.fsync(f.fileno())


def _public_move_event_label(action: Action) -> str:
    """Coarse public event label derived ONLY from ActionType (never ActionRecord.result)."""
    mapping = {
        ActionType.BUILD_SETTLEMENT: "build_settlement",
        ActionType.BUILD_CITY: "build_city",
        ActionType.BUILD_ROAD: "build_road",
        ActionType.BUY_DEVELOPMENT_CARD: "buy_dev_card",
        ActionType.PLAY_KNIGHT_CARD: "play_knight",
        ActionType.PLAY_MONOPOLY: "play_monopoly",
        ActionType.PLAY_YEAR_OF_PLENTY: "play_year_of_plenty",
        ActionType.PLAY_ROAD_BUILDING: "play_road_building",
        ActionType.MOVE_ROBBER: "move_robber",
        ActionType.MARITIME_TRADE: "maritime_trade",
        ActionType.END_TURN: "end_turn",
        ActionType.ROLL: "roll",
    }
    return mapping.get(action.action_type, "move")


def _format_table_talk_lines(table_talk: Sequence[Dict[str, Any]]) -> List[str]:
    return [
        json.dumps(
            {
                "turn": t["turn"],
                "speaker": t["speaker"],
                "event": t["event"],
                "msg": t["msg"],
            }
        )
        for t in table_talk[-TABLE_TALK_WINDOW:]
    ]


class CallBudgetTracker:
    """Thread-safe pre-call worst-case budget reservation + immediate per-call audit ledger."""

    def __init__(
        self,
        game_id: str,
        max_budget_usd: Optional[float],
        spent_usd_ref: Optional[List[float]],
        calls_log_path: Optional[Path] = None,
    ) -> None:
        self.game_id = game_id
        self.max_budget_usd = max_budget_usd
        self.spent_usd_ref = spent_usd_ref
        self.calls_log_path = calls_log_path
        self._lock = threading.Lock()
        self._reserved_usd = 0.0

    def reserve(self, worst_case_usd: float) -> float:
        with self._lock:
            if self.max_budget_usd is not None and self.spent_usd_ref is not None:
                if self.spent_usd_ref[0] + self._reserved_usd + worst_case_usd > self.max_budget_usd:
                    raise BudgetCapExceededError(
                        f"Worst-case next call (${worst_case_usd:.4f}) would exceed budget cap "
                        f"(${self.spent_usd_ref[0] + self._reserved_usd:.4f} / ${self.max_budget_usd:.2f})"
                    )
            self._reserved_usd += worst_case_usd
            return worst_case_usd

    def release(self, reserved: float) -> None:
        with self._lock:
            self._reserved_usd = max(0.0, self._reserved_usd - reserved)

    def settle(
        self,
        reserved: float,
        actual_cost_usd: float,
        audit_record: Optional[Dict[str, Any]] = None,
    ) -> None:
        with self._lock:
            self._reserved_usd = max(0.0, self._reserved_usd - reserved)
            if self.spent_usd_ref is not None:
                self.spent_usd_ref[0] += actual_cost_usd
            if audit_record is not None and self.calls_log_path is not None:
                _append_log(self.calls_log_path, audit_record)


class SeatPlayer:
    """Uniform v2.0/v2.1 Arena interface implemented by both fast bots and LLM adapters."""

    def __init__(self, spec: str, seat_label: Optional[str] = None) -> None:
        self.spec = spec
        self.label = seat_label or spec
        self.is_llm = False

    def choose_turn(
        self,
        game: Game,
        color: Color,
        ordered_actions: Sequence[Action],
        can_trade: bool,
        offers_this_turn: int,
        max_offers_per_turn: int,
        max_cards_per_side: int,
        prior_offers: set[Tuple[int, ...]],
        trade_ledger: Sequence[TradeRecord],
        rng: random.Random,
        tracker: CallBudgetTracker,
        step_num: int,
        table_talk: Sequence[Dict[str, Any]] = (),
        private_note: Optional[str] = None,
        allow_move_chat: bool = False,
    ) -> Tuple[str, Any, Dict[str, Any], str, Optional[str]]:
        """Return `(kind, payload, tel, message, note)`."""
        raise NotImplementedError

    def choose_trade_response(
        self,
        game: Game,
        responder: Color,
        offer: TradeOffer,
        trade_ledger: Sequence[TradeRecord],
        rng: random.Random,
        tracker: CallBudgetTracker,
        step_num: int,
        can_afford_original: bool = True,
        allow_counter: bool = False,
        max_cards_per_side: int = MAX_CARDS_PER_SIDE_DEFAULT,
        prior_counters: Optional[set[Tuple[int, ...]]] = None,
        table_talk: Sequence[Dict[str, Any]] = (),
        private_note: Optional[str] = None,
    ) -> Tuple[str, Optional[Tuple[int, int, int, int, int]], Optional[Tuple[int, int, int, int, int]], Dict[str, Any], str, Optional[str]]:
        """Return `(decision, counter_give, counter_ask, tel, message, note)`."""
        raise NotImplementedError

    def choose_trade_confirm(
        self,
        game: Game,
        offerer: Color,
        offer: TradeOffer,
        acceptors: Sequence[Color],
        trade_ledger: Sequence[TradeRecord],
        rng: random.Random,
        tracker: CallBudgetTracker,
        step_num: int,
        affordable_counters: Sequence[TradeResponse] = (),
        unaffordable_counters: Sequence[TradeResponse] = (),
        responder_messages: Optional[Dict[Color, str]] = None,
        table_talk: Sequence[Dict[str, Any]] = (),
        private_note: Optional[str] = None,
    ) -> Tuple[str, Optional[Color], Dict[str, Any], str, Optional[str]]:
        """Return `(resolution='original'|'counter'|'cancel', partner, tel, message, note)`."""
        raise NotImplementedError

    def choose_batched_discard(
        self,
        game: Game,
        color: Color,
        discard_count: int,
        trade_ledger: Sequence[TradeRecord],
        rng: random.Random,
        tracker: CallBudgetTracker,
        step_num: int,
        table_talk: Sequence[Dict[str, Any]] = (),
        private_note: Optional[str] = None,
    ) -> Tuple[Tuple[int, int, int, int, int], Dict[str, Any], Optional[str]]:
        """Return `(discard_5tuple, tel, note)`."""
        raise NotImplementedError


class BotSeatPlayer(SeatPlayer):
    """Fast deterministic bot seat supporting first_legal, random, random_trade, value_fn, and trade_value_fn."""

    def __init__(
        self,
        spec: str,
        seat_label: Optional[str] = None,
        propose_margin: float = BOT_PROPOSE_MARGIN_DEFAULT,
        counter_margin: float = BOT_COUNTER_MARGIN_DEFAULT,
    ) -> None:
        super().__init__(spec=spec, seat_label=seat_label)
        self.mode = spec
        self._vf_name = "contender" if spec.endswith(":contender") else "base"
        self._trade_bot: Optional[TradeValueFunctionBot] = None
        if spec.startswith("trade_value_fn"):
            self._trade_bot = TradeValueFunctionBot(
                value_fn=self._vf_name,
                propose_margin=propose_margin,
                counter_margin=counter_margin,
                propose_trades=True,
                allow_counters=True,
            )
        elif spec.startswith("value_fn"):
            # Plain value_fn never proposes AND never counters (keeps baseline clean).
            self._trade_bot = TradeValueFunctionBot(
                value_fn=self._vf_name,
                propose_margin=propose_margin,
                counter_margin=counter_margin,
                propose_trades=False,
                allow_counters=False,
            )

    def _vf_choose_move(
        self, game: Game, color: Color, ordered_actions: Sequence[Action], rng: random.Random
    ) -> Action:
        sim = game.copy()
        sim_rng = random.Random(rng.randrange(1 << 60))
        sim.random = sim_rng
        sim.state.random = sim_rng
        bot = ValueFunctionPlayer(color, params=ValueFunctionPlayer.Params(value_fn=self._vf_name))
        return bot.decide(sim, list(ordered_actions))

    def choose_turn(
        self,
        game,
        color,
        ordered_actions,
        can_trade,
        offers_this_turn,
        max_offers_per_turn,
        max_cards_per_side,
        prior_offers,
        trade_ledger,
        rng,
        tracker,
        step_num,
        table_talk=(),
        private_note=None,
        allow_move_chat=False,
    ):
        if self.mode == "first_legal":
            return ("move", ordered_actions[0], {"calls": 0}, "", None)

        if self.mode == "random_trade" and can_trade and rng.random() < 0.35:
            offer = random_valid_trade_offer(
                game,
                color,
                rng,
                offers_this_turn=offers_this_turn,
                prior_offers=prior_offers,
                max_offers_per_turn=max_offers_per_turn,
                max_cards_per_side=max_cards_per_side,
            )
            if offer is not None:
                return ("trade", offer, {"calls": 0}, "", None)

        if self.mode.startswith("trade_value_fn") and can_trade and self._trade_bot is not None:
            offer = self._trade_bot.maybe_propose_trade(
                game,
                color,
                offers_this_turn=offers_this_turn,
                prior_offers=prior_offers,
                max_offers_per_turn=max_offers_per_turn,
                max_cards_per_side=max_cards_per_side,
            )
            if offer is not None:
                return ("trade", offer, {"calls": 0}, "", None)

        if self.mode in ("random", "random_trade"):
            return ("move", rng.choice(list(ordered_actions)), {"calls": 0}, "", None)

        return ("move", self._vf_choose_move(game, color, ordered_actions, rng), {"calls": 0}, "", None)

    def choose_trade_response(
        self,
        game,
        responder,
        offer,
        trade_ledger,
        rng,
        tracker,
        step_num,
        can_afford_original=True,
        allow_counter=False,
        max_cards_per_side=MAX_CARDS_PER_SIDE_DEFAULT,
        prior_counters=None,
        table_talk=(),
        private_note=None,
    ):
        if self.mode == "first_legal":
            return ("reject", None, None, {"calls": 0}, "", None)
        if self.mode == "random_trade":
            accept_prob = 0.45 if allow_counter else 0.5
            if can_afford_original and rng.random() < accept_prob:
                return ("accept", None, None, {"calls": 0}, "", None)
            if allow_counter and rng.random() < 0.45:
                ctr = random_valid_counter_offer(
                    game,
                    offer,
                    responder,
                    rng,
                    prior_counters=prior_counters if prior_counters is not None else set(),
                    max_cards_per_side=max_cards_per_side,
                )
                if ctr is not None:
                    return ("counter", ctr[0], ctr[1], {"calls": 0}, "", None)
            return ("reject", None, None, {"calls": 0}, "", None)
        if self.mode == "random":
            if can_afford_original and rng.random() < 0.5:
                return ("accept", None, None, {"calls": 0}, "", None)
            return ("reject", None, None, {"calls": 0}, "", None)
        if self.mode.startswith("trade_value_fn") and self._trade_bot is not None:
            dec, cg, ca = self._trade_bot.decide_trade_response_with_counter(
                game,
                responder,
                offer,
                allow_counter=allow_counter,
                max_cards_per_side=max_cards_per_side,
                prior_counters=prior_counters,
            )
            return (dec, cg, ca, {"calls": 0}, "", None)
        return ("reject", None, None, {"calls": 0}, "", None)

    def choose_trade_confirm(
        self,
        game,
        offerer,
        offer,
        acceptors,
        trade_ledger,
        rng,
        tracker,
        step_num,
        affordable_counters=(),
        unaffordable_counters=(),
        responder_messages=None,
        table_talk=(),
        private_note=None,
    ):
        if not acceptors and not affordable_counters:
            return ("cancel", None, {"calls": 0}, "", None)
        if self.mode == "first_legal":
            return ("cancel", None, {"calls": 0}, "", None)
        if self.mode in ("random", "random_trade"):
            options: List[Tuple[str, Color]] = [("original", c) for c in acceptors] + [
                ("counter", r.responder) for r in affordable_counters
            ]
            if not options:
                return ("cancel", None, {"calls": 0}, "", None)
            res_kind, chosen = rng.choice(options)
            return (res_kind, chosen, {"calls": 0}, "", None)
        if self._trade_bot is not None:
            res_kind, chosen = self._trade_bot.decide_trade_confirm_with_counters(
                game, offerer, offer, acceptors, affordable_counters
            )
            return (res_kind, chosen, {"calls": 0}, "", None)
        return ("cancel", None, {"calls": 0}, "", None)

    def choose_batched_discard(
        self,
        game,
        color,
        discard_count,
        trade_ledger,
        rng,
        tracker,
        step_num,
        table_talk=(),
        private_note=None,
    ):
        if self.mode == "first_legal":
            hand = get_player_freqdeck(game.state, color)
            arr = [0, 0, 0, 0, 0]
            rem = discard_count
            for i in range(5):
                take = min(hand[i], rem)
                arr[i] = take
                rem -= take
                if rem == 0:
                    break
            return ((arr[0], arr[1], arr[2], arr[3], arr[4]), {"calls": 0}, None)
        if self.mode in ("random", "random_trade"):
            hand = get_player_freqdeck(game.state, color)
            cards: List[int] = []
            for i in range(5):
                cards.extend([i] * hand[i])
            picked = rng.sample(cards, discard_count)
            arr = [0, 0, 0, 0, 0]
            for idx in picked:
                arr[idx] += 1
            return ((arr[0], arr[1], arr[2], arr[3], arr[4]), {"calls": 0}, None)
        assert self._trade_bot is not None
        return (self._trade_bot.decide_batched_discard(game, color, discard_count), {"calls": 0}, None)


class LLMSeatPlayer(SeatPlayer):
    """LLM seat backed by any v1 provider adapter, with strict JSON parsing, 1-retry fallback, and full audit logging."""

    def __init__(
        self,
        spec: str,
        agent: BaseAgent,
        seat_label: Optional[str] = None,
        enable_trading: bool = True,
        max_offers_per_turn: int = MAX_OFFERS_PER_TURN_DEFAULT,
        max_cards_per_side: int = MAX_CARDS_PER_SIDE_DEFAULT,
        enable_counter_offers: bool = False,
        enable_chat: bool = False,
        enable_notes: bool = False,
    ) -> None:
        super().__init__(spec=spec, seat_label=seat_label)
        self.agent = agent
        self.is_llm = True
        self.enable_trading = enable_trading
        self.max_offers_per_turn = max_offers_per_turn
        self.max_cards_per_side = max_cards_per_side
        self.enable_counter_offers = enable_counter_offers
        self.enable_chat = enable_chat
        self.enable_notes = enable_notes
        self.strict_v21 = bool(enable_counter_offers or enable_chat or enable_notes)
        self.sys_prompt = build_v2_system_prompt(
            enable_trading=enable_trading,
            max_offers=max_offers_per_turn,
            max_cards=max_cards_per_side,
            enable_counter_offers=enable_counter_offers,
            enable_chat=enable_chat,
            enable_notes=enable_notes,
        )

    def _invoke_and_record(
        self,
        user_prompt: str,
        tracker: CallBudgetTracker,
        step_num: int,
        phase: str,
        attempt: int,
        color: Color,
    ) -> Tuple[LLMCallResult, float]:
        worst = _worst_case_call_cost(self.agent, len(self.sys_prompt) + len(user_prompt))
        reserved = tracker.reserve(worst)
        try:
            res = _call_llm_agent(self.agent, self.sys_prompt, user_prompt)
            return res, reserved
        except Exception:
            tracker.release(reserved)
            raise

    def _settle_call(
        self,
        tracker: CallBudgetTracker,
        reserved: float,
        res: LLMCallResult,
        step_num: int,
        phase: str,
        attempt: int,
        color: Color,
        parse_ok: bool,
        parse_error: str,
    ) -> Dict[str, Any]:
        audit = {
            "game_id": tracker.game_id,
            "step": step_num,
            "phase": phase,
            "attempt": attempt,
            "color": color.value,
            "agent": self.label,
            "resolved_model": res.resolved_model,
            "stop_reason": res.stop_reason,
            "truncated": _is_truncated_stop(res.stop_reason),
            "input_tokens": res.input_tokens,
            "output_tokens": res.output_tokens,
            "thinking_tokens": res.thinking_tokens,
            "latency_s": round(res.latency_s, 3),
            "cost_usd": round(res.estimated_cost_usd, 6),
            "list_equiv_cost_usd": round(res.list_equiv_cost_usd, 6),
            "parse_ok": parse_ok,
            "parse_error": parse_error,
            "raw_response": res.text,
        }
        tracker.settle(reserved, res.estimated_cost_usd, audit_record=audit)
        return audit

    @staticmethod
    def _empty_tel() -> Dict[str, Any]:
        return {
            "calls": 0,
            "retries": 0,
            "truncations": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "thinking_tokens": 0,
            "latency_s": 0.0,
            "cost_usd": 0.0,
            "list_equiv_cost_usd": 0.0,
            "invalid_move": 0,
            "invalid_trade": 0,
            "dropped_messages": 0,
            "dropped_notes": 0,
            "resolved_model": "",
            "stop_reason": "",
            "parse_error": "",
            "raw_response": "",
        }

    @staticmethod
    def _accum_tel(
        tel: Dict[str, Any],
        res: LLMCallResult,
        parse_error: str,
        dropped_msg: int = 0,
        dropped_note: int = 0,
    ) -> None:
        tel["calls"] += 1
        if _is_truncated_stop(res.stop_reason):
            tel["truncations"] += 1
        tel["input_tokens"] += res.input_tokens
        tel["output_tokens"] += res.output_tokens
        tel["thinking_tokens"] += res.thinking_tokens
        tel["latency_s"] += res.latency_s
        tel["cost_usd"] += res.estimated_cost_usd
        tel["list_equiv_cost_usd"] += res.list_equiv_cost_usd
        tel["dropped_messages"] += dropped_msg
        tel["dropped_notes"] += dropped_note
        tel["resolved_model"] = res.resolved_model
        tel["stop_reason"] = res.stop_reason
        tel["parse_error"] = parse_error
        tel["raw_response"] = res.text

    @staticmethod
    def _ledger_lines(trade_ledger: Sequence[TradeRecord]) -> List[str]:
        return [r.public_summary() for r in trade_ledger[-TRADE_LEDGER_WINDOW:]]

    def _talk_lines(self, table_talk: Sequence[Dict[str, Any]]) -> Optional[List[str]]:
        if not self.enable_chat or not table_talk:
            return None
        return _format_table_talk_lines(table_talk)

    def _note_arg(self, private_note: Optional[str]) -> Optional[str]:
        if not self.enable_notes or not private_note:
            return None
        return private_note

    @staticmethod
    def _fallback_move(ordered_actions: Sequence[Action], rng: random.Random) -> Action:
        for act in ordered_actions:
            if act.action_type == ActionType.END_TURN:
                return act
        return rng.choice(list(ordered_actions))

    def choose_turn(
        self,
        game,
        color,
        ordered_actions,
        can_trade,
        offers_this_turn,
        max_offers_per_turn,
        max_cards_per_side,
        prior_offers,
        trade_ledger,
        rng,
        tracker,
        step_num,
        table_talk=(),
        private_note=None,
        allow_move_chat=False,
    ):
        pos_text, _ = render_position(
            game,
            playable_actions=ordered_actions,
            viewer=color,
            trade_ledger_lines=self._ledger_lines(trade_ledger),
            table_talk_lines=self._talk_lines(table_talk),
            private_note=self._note_arg(private_note),
        )
        offers_left = max(0, max_offers_per_turn - offers_this_turn)
        tel = self._empty_tel()
        retry_err: Optional[str] = None
        for attempt in range(2):
            up = build_turn_user_prompt(
                pos_text,
                num_moves=len(ordered_actions),
                can_trade=can_trade,
                offers_left=offers_left,
                max_cards=max_cards_per_side,
                retry_error=retry_err,
                allow_chat=self.enable_chat,
                allow_move_chat=allow_move_chat,
                allow_notes=self.enable_notes,
            )
            res, reserved = self._invoke_and_record(up, tracker, step_num, "turn", attempt + 1, color)
            parsed = parse_turn_action(
                res.text,
                len(ordered_actions),
                allow_trade=can_trade,
                strict_v21=self.strict_v21,
                truncated=_is_truncated_stop(res.stop_reason),
                allow_chat=self.enable_chat,
                allow_notes=self.enable_notes,
            )

            if parsed.kind == "move" and parsed.move_number is not None:
                self._settle_call(tracker, reserved, res, step_num, "turn", attempt + 1, color, True, "")
                self._accum_tel(tel, res, "", parsed.dropped_message, parsed.dropped_note)
                return ("move", ordered_actions[parsed.move_number - 1], tel, parsed.message, parsed.note)

            if parsed.kind == "trade" and parsed.give is not None and parsed.ask is not None:
                ok, reason = validate_trade_offer(
                    game,
                    color,
                    parsed.give,
                    parsed.ask,
                    offers_this_turn=offers_this_turn,
                    max_offers_per_turn=max_offers_per_turn,
                    max_cards_per_side=max_cards_per_side,
                    prior_offers_since_hand_change=prior_offers,
                )
                if ok:
                    self._settle_call(tracker, reserved, res, step_num, "turn", attempt + 1, color, True, "")
                    self._accum_tel(tel, res, "", parsed.dropped_message, parsed.dropped_note)
                    return (
                        "trade",
                        TradeOffer(offerer=color, give=parsed.give, ask=parsed.ask, message=parsed.message),
                        tel,
                        parsed.message,
                        parsed.note,
                    )
                retry_err = reason
                self._settle_call(tracker, reserved, res, step_num, "turn", attempt + 1, color, False, reason)
                self._accum_tel(tel, res, reason)
                if attempt == 0:
                    tel["retries"] += 1
                else:
                    tel["invalid_trade"] += 1
            else:
                retry_err = parsed.error
                self._settle_call(tracker, reserved, res, step_num, "turn", attempt + 1, color, False, parsed.error)
                self._accum_tel(tel, res, parsed.error)
                if attempt == 0:
                    tel["retries"] += 1
                else:
                    tel["invalid_move"] += 1

        # Fallback carries NO message and NO note!
        return ("move", self._fallback_move(ordered_actions, rng), tel, "", None)

    def choose_trade_response(
        self,
        game,
        responder,
        offer,
        trade_ledger,
        rng,
        tracker,
        step_num,
        can_afford_original=True,
        allow_counter=False,
        max_cards_per_side=MAX_CARDS_PER_SIDE_DEFAULT,
        prior_counters=None,
        table_talk=(),
        private_note=None,
    ):
        pos_text, _ = render_position(
            game,
            playable_actions=[],
            viewer=responder,
            trade_ledger_lines=self._ledger_lines(trade_ledger),
            table_talk_lines=self._talk_lines(table_talk),
            private_note=self._note_arg(private_note),
            include_legal_moves=False,
        )
        tel = self._empty_tel()
        retry_err: Optional[str] = None
        for attempt in range(2):
            up = build_trade_response_prompt(
                pos_text,
                offer,
                responder,
                retry_error=retry_err,
                can_afford_original=can_afford_original,
                allow_counter=allow_counter,
                max_cards=max_cards_per_side,
                allow_chat=self.enable_chat,
                allow_notes=self.enable_notes,
            )
            res, reserved = self._invoke_and_record(
                up, tracker, step_num, "trade_response", attempt + 1, responder
            )
            parsed = parse_trade_response_action(
                res.text,
                can_afford_original=can_afford_original,
                allow_counter=allow_counter,
                strict_v21=self.strict_v21,
                truncated=_is_truncated_stop(res.stop_reason),
                allow_chat=self.enable_chat,
                allow_notes=self.enable_notes,
            )
            if parsed.kind in ("accept", "reject"):
                self._settle_call(
                    tracker, reserved, res, step_num, "trade_response", attempt + 1, responder, True, ""
                )
                self._accum_tel(tel, res, "", parsed.dropped_message, parsed.dropped_note)
                return (parsed.kind, None, None, tel, parsed.message, parsed.note)
            if parsed.kind == "counter" and parsed.give is not None and parsed.ask is not None:
                ok, reason = validate_counter_offer(
                    game,
                    offer,
                    responder,
                    parsed.give,
                    parsed.ask,
                    max_cards_per_side=max_cards_per_side,
                    prior_counters_since_hand_change=prior_counters,
                )
                if ok:
                    self._settle_call(
                        tracker, reserved, res, step_num, "trade_response", attempt + 1, responder, True, ""
                    )
                    self._accum_tel(tel, res, "", parsed.dropped_message, parsed.dropped_note)
                    return ("counter", parsed.give, parsed.ask, tel, parsed.message, parsed.note)
                retry_err = reason
                self._settle_call(
                    tracker, reserved, res, step_num, "trade_response", attempt + 1, responder, False, reason
                )
                self._accum_tel(tel, res, reason)
            else:
                retry_err = parsed.error
                self._settle_call(
                    tracker, reserved, res, step_num, "trade_response", attempt + 1, responder, False, parsed.error
                )
                self._accum_tel(tel, res, parsed.error)

            if attempt == 0:
                tel["retries"] += 1
            else:
                tel["invalid_trade"] += 1

        # Fallback carries NO message and NO note!
        return ("reject", None, None, tel, "", None)

    def choose_trade_confirm(
        self,
        game,
        offerer,
        offer,
        acceptors,
        trade_ledger,
        rng,
        tracker,
        step_num,
        affordable_counters=(),
        unaffordable_counters=(),
        responder_messages=None,
        table_talk=(),
        private_note=None,
    ):
        pos_text, _ = render_position(
            game,
            playable_actions=[],
            viewer=offerer,
            trade_ledger_lines=self._ledger_lines(trade_ledger),
            table_talk_lines=self._talk_lines(table_talk),
            private_note=self._note_arg(private_note),
            include_legal_moves=False,
        )
        tel = self._empty_tel()
        retry_err: Optional[str] = None
        aff_colors = [r.responder for r in affordable_counters]
        unaff_colors = [r.responder for r in unaffordable_counters]

        for attempt in range(2):
            up = build_trade_confirm_prompt(
                pos_text,
                offer,
                acceptors,
                retry_error=retry_err,
                affordable_counters=affordable_counters,
                unaffordable_counters=unaffordable_counters,
                responder_messages=responder_messages,
                allow_chat=self.enable_chat,
                allow_notes=self.enable_notes,
            )
            res, reserved = self._invoke_and_record(
                up, tracker, step_num, "trade_confirm", attempt + 1, offerer
            )
            parsed = parse_trade_confirm_action(
                res.text,
                acceptors,
                affordable_counters=aff_colors,
                unaffordable_counters=unaff_colors,
                strict_v21=self.strict_v21,
                truncated=_is_truncated_stop(res.stop_reason),
                allow_chat=self.enable_chat,
                allow_notes=self.enable_notes,
            )
            if parsed.kind == "cancel":
                self._settle_call(
                    tracker, reserved, res, step_num, "trade_confirm", attempt + 1, offerer, True, ""
                )
                self._accum_tel(tel, res, "", parsed.dropped_message, parsed.dropped_note)
                return ("cancel", None, tel, parsed.message, parsed.note)
            if parsed.kind == "confirm" and parsed.partner is not None:
                self._settle_call(
                    tracker, reserved, res, step_num, "trade_confirm", attempt + 1, offerer, True, ""
                )
                self._accum_tel(tel, res, "", parsed.dropped_message, parsed.dropped_note)
                return ("original", COLOR_BY_VALUE[parsed.partner], tel, parsed.message, parsed.note)
            if parsed.kind == "accept_counter" and parsed.partner is not None:
                self._settle_call(
                    tracker, reserved, res, step_num, "trade_confirm", attempt + 1, offerer, True, ""
                )
                self._accum_tel(tel, res, "", parsed.dropped_message, parsed.dropped_note)
                return ("counter", COLOR_BY_VALUE[parsed.partner], tel, parsed.message, parsed.note)
            retry_err = parsed.error
            self._settle_call(
                tracker, reserved, res, step_num, "trade_confirm", attempt + 1, offerer, False, parsed.error
            )
            self._accum_tel(tel, res, parsed.error)
            if attempt == 0:
                tel["retries"] += 1
            else:
                tel["invalid_trade"] += 1

        # Fallback carries NO message and NO note!
        return ("cancel", None, tel, "", None)

    def choose_batched_discard(
        self,
        game,
        color,
        discard_count,
        trade_ledger,
        rng,
        tracker,
        step_num,
        table_talk=(),
        private_note=None,
    ):
        pos_text, _ = render_position(
            game,
            playable_actions=[],
            viewer=color,
            trade_ledger_lines=self._ledger_lines(trade_ledger),
            table_talk_lines=self._talk_lines(table_talk),
            private_note=self._note_arg(private_note),
            include_legal_moves=False,
        )
        tel = self._empty_tel()
        retry_err: Optional[str] = None
        for attempt in range(2):
            up = build_batched_discard_prompt(
                pos_text, discard_count, retry_error=retry_err, allow_notes=self.enable_notes
            )
            res, reserved = self._invoke_and_record(
                up, tracker, step_num, "discard", attempt + 1, color
            )
            parsed = parse_batched_discard_action(
                res.text,
                discard_count,
                strict_v21=self.strict_v21,
                truncated=_is_truncated_stop(res.stop_reason),
                allow_notes=self.enable_notes,
            )
            if parsed.kind == "discard" and parsed.discard_cards is not None:
                if player_resource_freqdeck_contains(game.state, color, list(parsed.discard_cards)):
                    self._settle_call(
                        tracker, reserved, res, step_num, "discard", attempt + 1, color, True, ""
                    )
                    self._accum_tel(tel, res, "", 0, parsed.dropped_note)
                    return (parsed.discard_cards, tel, parsed.note)
                retry_err = "You do not hold all the resources you tried to discard."
            else:
                retry_err = parsed.error
            self._settle_call(
                tracker, reserved, res, step_num, "discard", attempt + 1, color, False, retry_err
            )
            self._accum_tel(tel, res, retry_err)
            if attempt == 0:
                tel["retries"] += 1
            else:
                tel["invalid_move"] += 1

        # Seeded random valid discard fallback (NO note)
        hand = get_player_freqdeck(game.state, color)
        pool: List[int] = []
        for i in range(5):
            pool.extend([i] * hand[i])
        picked = rng.sample(pool, discard_count)
        arr = [0, 0, 0, 0, 0]
        for idx in picked:
            arr[idx] += 1
        return ((arr[0], arr[1], arr[2], arr[3], arr[4]), tel, None)


def _parse_seat_spec_overrides(spec: str) -> Tuple[str, Dict[str, str]]:
    """Split optional `?k=v&...` per-seat overrides (e.g. `ollama:gemma4:12b?effort=none&num_ctx=16384`)."""
    if "?" not in spec:
        return spec, {}
    base, query = spec.split("?", 1)
    allowed = {"effort", "max_tokens", "num_ctx", "free_tier", "min_interval_s"}
    overrides: Dict[str, str] = {}
    for k, v in parse_qsl(query, keep_blank_values=False):
        if k not in allowed:
            raise ValueError(f"Unsupported per-seat override {k!r} in {spec!r}; allowed: {sorted(allowed)}")
        overrides[k] = v
    return base, overrides


def build_seat_player(
    spec: str,
    seat_label: Optional[str] = None,
    enable_trading: bool = True,
    max_offers_per_turn: int = MAX_OFFERS_PER_TURN_DEFAULT,
    max_cards_per_side: int = MAX_CARDS_PER_SIDE_DEFAULT,
    max_tokens: int = 4096,
    effort: Optional[str] = None,
    free_tier: bool = False,
    min_interval_s: float = 0.0,
    allow_unpriced: bool = False,
    bot_propose_margin: float = BOT_PROPOSE_MARGIN_DEFAULT,
    bot_counter_margin: float = BOT_COUNTER_MARGIN_DEFAULT,
    enable_counter_offers: bool = False,
    enable_chat: bool = False,
    enable_notes: bool = False,
    ollama_num_ctx: Optional[int] = None,
) -> SeatPlayer:
    """Create a SeatPlayer from a CLI agent spec (supports optional `?effort=...&max_tokens=...&num_ctx=...`)."""
    base_spec, ov = _parse_seat_spec_overrides(spec)
    seat_max_tokens = int(ov["max_tokens"]) if "max_tokens" in ov else max_tokens
    seat_effort = ov["effort"] if "effort" in ov else effort
    if seat_effort is not None and seat_effort.strip() == "":
        seat_effort = None
    seat_free_tier = (ov["free_tier"].lower() in ("1", "true", "yes")) if "free_tier" in ov else free_tier
    seat_min_interval = float(ov["min_interval_s"]) if "min_interval_s" in ov else min_interval_s
    seat_num_ctx = int(ov["num_ctx"]) if "num_ctx" in ov else ollama_num_ctx
    if seat_num_ctx is not None and seat_num_ctx < 1:
        raise ValueError(f"Per-seat num_ctx must be >= 1, got {seat_num_ctx}")

    bot_exact = ("first_legal", "random", "random_trade", "value_fn", "trade_value_fn")
    if base_spec in bot_exact or any(base_spec.startswith(p + ":") for p in ("value_fn", "trade_value_fn")):
        return BotSeatPlayer(
            spec=base_spec,
            seat_label=seat_label or base_spec,
            propose_margin=bot_propose_margin,
            counter_margin=bot_counter_margin,
        )
    if base_spec.startswith("gemini:") and seat_effort is not None:
        raise ValueError(
            "Gemini adapter does not map --effort yet; omit --effort when running Gemini seats."
        )
    agent = create_agent(
        base_spec,
        max_tokens=seat_max_tokens,
        effort=seat_effort,
        free_tier=seat_free_tier,
        min_interval_s=seat_min_interval,
        batch_pricing=False,
        allow_unpriced=allow_unpriced,
        ollama_num_ctx=seat_num_ctx if base_spec.startswith("ollama:") else None,
    )
    return LLMSeatPlayer(
        spec=spec,
        agent=agent,
        seat_label=seat_label or base_spec,
        enable_trading=enable_trading,
        max_offers_per_turn=max_offers_per_turn,
        max_cards_per_side=max_cards_per_side,
        enable_counter_offers=enable_counter_offers,
        enable_chat=enable_chat,
        enable_notes=enable_notes,
    )


def _rank_players_final(game: Game, winner: Optional[Color]) -> Tuple[Dict[Color, float], Dict[Color, int]]:
    """Compute final placements (1.0=best .. 4.0=worst, average rank on VP ties) and actual VPs."""
    state = game.state
    vps: Dict[Color, int] = {}
    primary_key: Dict[Color, Tuple[int, int]] = {}
    for c in state.colors:
        k = player_key(state, c)
        vp = int(state.player_state[f"{k}_ACTUAL_VICTORY_POINTS"])
        vps[c] = vp
        is_win = 1 if (winner is not None and c == winner) else 0
        primary_key[c] = (is_win, vp)

    ordered = sorted(state.colors, key=lambda c: primary_key[c], reverse=True)
    placements: Dict[Color, float] = {}
    i = 0
    while i < len(ordered):
        j = i
        while j + 1 < len(ordered) and primary_key[ordered[j + 1]] == primary_key[ordered[i]]:
            j += 1
        avg_place = 0.5 * (i + j) + 1.0
        for t in range(i, j + 1):
            placements[ordered[t]] = avg_place
        i = j + 1
    return placements, vps


def _winning_color_turn_owner_only(game: Game) -> Optional[Color]:
    """Official Catan rule: only the player whose turn it currently is can claim victory."""
    state = game.state
    turn_color = state.colors[state.current_turn_index]
    tk = player_key(state, turn_color)
    if state.player_state[f"{tk}_ACTUAL_VICTORY_POINTS"] >= game.vps_to_win:
        return turn_color
    return None


def play_arena_game(
    game_id: str,
    board_seed: int,
    seat_players: Sequence[SeatPlayer],  # length 4, bound to SEAT_COLORS (RED, BLUE, ORANGE, WHITE)
    enable_trading: bool = True,
    max_offers_per_turn: int = MAX_OFFERS_PER_TURN_DEFAULT,
    max_cards_per_side: int = MAX_CARDS_PER_SIDE_DEFAULT,
    max_turns: int = 250,
    vps_to_win: int = 10,
    enable_counter_offers: bool = False,
    enable_chat: bool = False,
    enable_notes: bool = False,
    decision_log_path: Optional[Path] = None,
    calls_log_path: Optional[Path] = None,
    max_budget_usd: Optional[float] = 50.0,
    spent_usd_ref: Optional[List[float]] = None,
    verify_invariants_each_step: bool = False,
) -> Dict[str, Any]:
    """Play (or resume mid-game from `decision_log_path`) one 4-player v2.0/v2.1 Catan game."""
    if len(seat_players) != 4:
        raise ValueError("Arena requires exactly 4 SeatPlayers")
    if enable_counter_offers and not enable_trading:
        raise ValueError("enable_counter_offers cannot be True when enable_trading is False")

    install_fast_rollouts()
    game = create_fixed_seat_game(seed=board_seed, vps_to_win=vps_to_win)
    player_by_color: Dict[Color, SeatPlayer] = dict(zip(SEAT_COLORS, seat_players))
    dice_list = generate_dice_stream(derive_seed("v2_dice", board_seed), DEFAULT_DICE_LIST_LENGTH)
    extra_dice_rng = random.Random(derive_seed("v2_extra_dice", board_seed))
    dice_idx = 0
    steal_idx = 0

    def next_dice() -> Tuple[int, int]:
        nonlocal dice_idx
        if dice_idx < len(dice_list):
            d = dice_list[dice_idx]
            dice_idx += 1
            return d
        return (extra_dice_rng.randint(1, 6), extra_dice_rng.randint(1, 6))

    def execute_game_action(act: Action) -> ActionRecord:
        nonlocal steal_idx
        if act.action_type == ActionType.ROLL:
            d = next_dice()
            return game.execute(act, action_record=ActionRecord(action=act, result=d))
        if act.action_type == ActionType.MOVE_ROBBER:
            _, victim = act.value
            if victim is not None:
                stolen = _choose_steal_resource(
                    game, victim, derive_seed("v2_steal", board_seed, steal_idx)
                )
                steal_idx += 1
                return game.execute(act, action_record=ActionRecord(action=act, result=stolen))
        return game.execute(act)

    stats: Dict[Color, Dict[str, Any]] = {
        c: {
            "agent": player_by_color[c].label,
            "spec": player_by_color[c].spec,
            "seat": i,
            "color": c.value,
            "calls": 0,
            "retries": 0,
            "truncations": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "thinking_tokens": 0,
            "latency_s": 0.0,
            "cost_usd": 0.0,
            "list_equiv_cost_usd": 0.0,
            "invalid_moves": 0,
            "invalid_trades": 0,
            "dropped_messages": 0,
            "dropped_notes": 0,
            "offers_made": 0,
            "offers_accepted_by_any": 0,
            "trades_confirmed_as_offerer": 0,
            "trades_confirmed_as_partner": 0,
            "counters_made": 0,
            "counters_accepted_as_responder": 0,
            "counters_accepted_as_offerer": 0,
            "responses_asked": 0,
            "responses_accepted": 0,
            "chat_messages_sent": 0,
            "notes_updated": 0,
        }
        for i, c in enumerate(SEAT_COLORS)
    }

    tracker = CallBudgetTracker(
        game_id=game_id,
        max_budget_usd=max_budget_usd,
        spent_usd_ref=spent_usd_ref,
        calls_log_path=calls_log_path,
    )

    def add_tel(color: Color, tel: Dict[str, Any]) -> None:
        st = stats[color]
        st["calls"] += int(tel.get("calls", 0))
        st["retries"] += int(tel.get("retries", 0))
        st["truncations"] += int(tel.get("truncations", 0))
        st["input_tokens"] += int(tel.get("input_tokens", 0))
        st["output_tokens"] += int(tel.get("output_tokens", 0))
        st["thinking_tokens"] += int(tel.get("thinking_tokens", 0))
        st["latency_s"] += float(tel.get("latency_s", 0.0))
        st["cost_usd"] += float(tel.get("cost_usd", 0.0))
        st["list_equiv_cost_usd"] += float(tel.get("list_equiv_cost_usd", 0.0))
        st["invalid_moves"] += int(tel.get("invalid_move", 0))
        st["invalid_trades"] += int(tel.get("invalid_trade", 0))
        st["dropped_messages"] += int(tel.get("dropped_messages", 0))
        st["dropped_notes"] += int(tel.get("dropped_notes", 0))

    trade_ledger: List[TradeRecord] = []
    table_talk: List[Dict[str, Any]] = []
    private_notes: Dict[Color, str] = {c: "" for c in SEAT_COLORS}
    non_trade_chat_this_turn: set[Color] = set()
    offers_this_turn = 0
    prior_offers: set[Tuple[int, ...]] = set()
    prior_counters_by_seat: Dict[Color, set[Tuple[int, ...]]] = {c: set() for c in SEAT_COLORS}
    last_turn_signature = (game.state.num_turns, game.state.current_turn_index)

    def clear_hand_change_caches() -> None:
        prior_offers.clear()
        for s_set in prior_counters_by_seat.values():
            s_set.clear()

    def apply_seat_extras(
        color: Color,
        turn_num: int,
        event_label: str,
        message: str,
        note: Optional[str],
        is_non_trade_move: bool = False,
    ) -> str:
        """Apply note + chat state strictly on the main thread (shared by BOTH live and replay!)."""
        if enable_notes and note is not None:
            private_notes[color] = note
            stats[color]["notes_updated"] += 1
        applied_msg = ""
        if enable_chat and message:
            if is_non_trade_move and color in non_trade_chat_this_turn:
                stats[color]["dropped_messages"] += 1
                return ""
            if is_non_trade_move:
                non_trade_chat_this_turn.add(color)
            applied_msg = message
            table_talk.append(
                {
                    "turn": int(turn_num),
                    "speaker": color.value,
                    "event": event_label,
                    "msg": message,
                }
            )
            stats[color]["chat_messages_sent"] += 1
        return applied_msg

    replay_entries = _load_jsonl(decision_log_path, repair_torn_tail=True) if decision_log_path else []
    replay_cursor = 0
    step_num = 0
    t_game0 = time.perf_counter()

    while _winning_color_turn_owner_only(game) is None and game.state.num_turns < max_turns:
        cur_sig = (game.state.num_turns, game.state.current_turn_index)
        if cur_sig != last_turn_signature:
            offers_this_turn = 0
            clear_hand_change_caches()
            non_trade_chat_this_turn.clear()
            last_turn_signature = cur_sig

        state = game.state
        active = state.current_color()
        seat_p = player_by_color[active]
        prompt = state.current_prompt

        # 1. Batched Discard handling
        if prompt == ActionPrompt.DISCARD:
            discard_count = int(state.discard_counts[state.color_to_index[active]])
            hand = get_player_freqdeck(state, active)
            non_zero_types = [i for i in range(5) if hand[i] > 0]
            if len(non_zero_types) == 1:
                arr = [0, 0, 0, 0, 0]
                arr[non_zero_types[0]] = discard_count
                discard_tuple = (arr[0], arr[1], arr[2], arr[3], arr[4])
            elif replay_cursor < len(replay_entries):
                entry = replay_entries[replay_cursor]
                replay_cursor += 1
                if (
                    entry.get("event") != "discard"
                    or entry.get("step") != step_num
                    or entry.get("color") != active.value
                ):
                    raise RuntimeError(f"Decision log mismatch at step {step_num}: {entry}")
                discard_tuple = tuple(entry["cards"])  # type: ignore[assignment]
                add_tel(active, entry.get("telemetry", {}))
                apply_seat_extras(active, state.num_turns, "discard", "", entry.get("note"))
            else:
                step_rng = random.Random(derive_seed("v2_step", game_id, step_num))
                discard_tuple, tel, note_val = seat_p.choose_batched_discard(
                    game,
                    active,
                    discard_count,
                    trade_ledger,
                    step_rng,
                    tracker,
                    step_num,
                    table_talk=table_talk,
                    private_note=private_notes[active],
                )
                add_tel(active, tel)
                apply_seat_extras(active, state.num_turns, "discard", "", note_val)
                log_row: Dict[str, Any] = {
                    "step": step_num,
                    "event": "discard",
                    "turn": state.num_turns,
                    "color": active.value,
                    "cards": list(discard_tuple),
                    "telemetry": tel,
                }
                if note_val is not None:
                    log_row["note"] = note_val
                _append_log(decision_log_path, log_row)
            for res_i, cnt in enumerate(discard_tuple):
                for _ in range(cnt):
                    execute_game_action(Action(active, ActionType.DISCARD_RESOURCE, RESOURCES[res_i]))
            clear_hand_change_caches()
            step_num += 1
            if verify_invariants_each_step:
                verify_game_invariants(game)
            continue

        # 2. Normal action (or domestic trade offer during PLAY_TURN)
        can_trade = enable_trading and can_offer_domestic_trade(
            game, offers_this_turn=offers_this_turn, max_offers_per_turn=max_offers_per_turn
        )
        ordered_actions = shuffled_actions_for_position(
            game.playable_actions,
            game_seed=board_seed,
            action_index=len(state.action_records),
            order_variant=0,
        )

        # Forced single move when trading is NOT possible -> execute with 0 LLM calls.
        if len(ordered_actions) == 1 and not can_trade:
            execute_game_action(ordered_actions[0])
            step_num += 1
            if verify_invariants_each_step:
                verify_game_invariants(game)
            continue

        offer: Optional[TradeOffer] = None
        allow_move_chat = enable_chat and (active not in non_trade_chat_this_turn)

        if replay_cursor < len(replay_entries):
            entry = replay_entries[replay_cursor]
            if entry.get("step") != step_num or entry.get("color") != active.value:
                raise RuntimeError(
                    f"Decision log mismatch at step {step_num} (expected color {active.value}): {entry}"
                )
            ev = entry.get("event")
            if ev == "move":
                replay_cursor += 1
                chosen_action = deserialize_action(entry["action"])
                add_tel(active, entry.get("telemetry", {}))
                apply_seat_extras(
                    active,
                    state.num_turns,
                    _public_move_event_label(chosen_action),
                    str(entry.get("message") or ""),
                    entry.get("note"),
                    is_non_trade_move=True,
                )
                execute_game_action(chosen_action)
                if chosen_action.action_type != ActionType.END_TURN:
                    clear_hand_change_caches()
                step_num += 1
                if verify_invariants_each_step:
                    verify_game_invariants(game)
                continue
            elif ev == "trade_offer":
                replay_cursor += 1
                offer_msg = str(entry.get("message") or "")
                offer = TradeOffer(
                    offerer=active,
                    give=tuple(entry["give"]),  # type: ignore[arg-type]
                    ask=tuple(entry["ask"]),  # type: ignore[arg-type]
                    message=offer_msg,
                )
                add_tel(active, entry.get("telemetry", {}))
                apply_seat_extras(active, state.num_turns, "trade_offer", offer_msg, entry.get("note"))
            else:
                raise RuntimeError(f"Unexpected decision log event at step {step_num}: {entry}")
        else:
            step_rng = random.Random(derive_seed("v2_step", game_id, step_num))
            kind, payload_obj, tel, msg_val, note_val = seat_p.choose_turn(
                game=game,
                color=active,
                ordered_actions=ordered_actions,
                can_trade=can_trade,
                offers_this_turn=offers_this_turn,
                max_offers_per_turn=max_offers_per_turn,
                max_cards_per_side=max_cards_per_side,
                prior_offers=prior_offers,
                trade_ledger=trade_ledger,
                rng=step_rng,
                tracker=tracker,
                step_num=step_num,
                table_talk=table_talk,
                private_note=private_notes[active],
                allow_move_chat=allow_move_chat,
            )
            add_tel(active, tel)

            if kind == "move":
                chosen_action = payload_obj
                applied_msg = apply_seat_extras(
                    active,
                    state.num_turns,
                    _public_move_event_label(chosen_action),
                    msg_val,
                    note_val,
                    is_non_trade_move=True,
                )
                execute_game_action(chosen_action)
                if chosen_action.action_type != ActionType.END_TURN:
                    clear_hand_change_caches()
                log_row = {
                    "step": step_num,
                    "event": "move",
                    "turn": state.num_turns,
                    "color": active.value,
                    "action": serialize_action(chosen_action),
                    "telemetry": tel,
                }
                if applied_msg:
                    log_row["message"] = applied_msg
                if note_val is not None:
                    log_row["note"] = note_val
                _append_log(decision_log_path, log_row)
                step_num += 1
                if verify_invariants_each_step:
                    verify_game_invariants(game)
                continue

            # Central offer validation for BOTH bots and LLMs before starting TradeSession.
            raw_offer: TradeOffer = payload_obj
            ok, reason = validate_trade_offer(
                game,
                active,
                raw_offer.give,
                raw_offer.ask,
                offers_this_turn=offers_this_turn,
                max_offers_per_turn=max_offers_per_turn,
                max_cards_per_side=max_cards_per_side,
                prior_offers_since_hand_change=prior_offers,
            )
            if not ok:
                raise RuntimeError(
                    f"Illegal trade offer proposed by {seat_p.label} ({active.value}): {reason}"
                )
            applied_msg = apply_seat_extras(active, state.num_turns, "trade_offer", msg_val, note_val)
            offer = TradeOffer(
                offerer=active,
                give=raw_offer.give,
                ask=raw_offer.ask,
                message=applied_msg,
            )
            log_row = {
                "step": step_num,
                "event": "trade_offer",
                "turn": state.num_turns,
                "color": active.value,
                "give": list(offer.give),
                "ask": list(offer.ask),
                "telemetry": tel,
            }
            if applied_msg:
                log_row["message"] = applied_msg
            if note_val is not None:
                log_row["note"] = note_val
            _append_log(decision_log_path, log_row)

        # Shared TradeSession resolution (handles both live AND mid-session resumed trades!)
        assert offer is not None
        offers_this_turn += 1
        prior_offers.add(offer.as_10_tuple())
        stats[active]["offers_made"] += 1

        opponents = [c for c in SEAT_COLORS if c != active]
        can_afford_map = {opp: responder_can_afford(game, opp, offer.ask) for opp in opponents}
        # Determine which opponents should be polled vs silently auto-rejected:
        # - chat ON: poll ALL 3 opponents (silence would leak unaffordability and block replies).
        # - counters ON (chat OFF): poll all opponents holding >= 1 card (public count).
        # - v2.0 (both OFF): poll only affordable opponents.
        eligible_to_poll: List[Color] = []
        for opp in opponents:
            if enable_chat:
                eligible_to_poll.append(opp)
            elif enable_counter_offers:
                if player_num_resource_cards(game.state, opp) > 0:
                    eligible_to_poll.append(opp)
            else:
                if can_afford_map[opp]:
                    eligible_to_poll.append(opp)

        # 2a. Consume any already-logged `trade_response` entries for this step.
        logged_resp: Dict[Color, Dict[str, Any]] = {}
        while (
            replay_cursor < len(replay_entries)
            and replay_entries[replay_cursor].get("event") == "trade_response"
            and replay_entries[replay_cursor].get("step") == step_num
        ):
            r_entry = replay_entries[replay_cursor]
            replay_cursor += 1
            if r_entry.get("color") != active.value:
                raise RuntimeError(f"Trade response log mismatch at step {step_num}: {r_entry}")
            rc = COLOR_BY_VALUE[r_entry["responder"]]
            logged_resp[rc] = r_entry

        # 2b. Query remaining responders not yet logged; freeze read-only chat/note snapshots for threads!
        to_poll = [opp for opp in eligible_to_poll if opp not in logged_resp]
        if to_poll:
            frozen_talk = list(table_talk)
            frozen_notes = {c: private_notes[c] for c in to_poll}
            frozen_prior_ctrs = {c: set(prior_counters_by_seat[c]) for c in to_poll}

            def _build_resp_entry(
                c: Color,
                dec: str,
                cg: Optional[Tuple[int, int, int, int, int]],
                ca: Optional[Tuple[int, int, int, int, int]],
                r_tel: Dict[str, Any],
                r_msg: str,
                r_note: Optional[str],
            ) -> Dict[str, Any]:
                if dec == "counter":
                    if not enable_counter_offers or cg is None or ca is None:
                        raise RuntimeError(f"Illegal counter-offer from {c.value} when counters disabled")
                    ok_c, reason_c = validate_counter_offer(
                        game,
                        offer,
                        c,
                        cg,
                        ca,
                        max_cards_per_side=max_cards_per_side,
                        prior_counters_since_hand_change=prior_counters_by_seat[c],
                    )
                    if not ok_c:
                        raise RuntimeError(f"Illegal counter-offer from {c.value}: {reason_c}")
                elif dec == "accept" and not can_afford_map[c]:
                    raise RuntimeError(f"Responder {c.value} accepted an unaffordable trade")
                row: Dict[str, Any] = {
                    "step": step_num,
                    "event": "trade_response",
                    "turn": state.num_turns,
                    "color": active.value,
                    "responder": c.value,
                    "decision": dec,
                    "auto_rejected": False,
                    "telemetry": r_tel,
                }
                if dec == "counter" and cg is not None and ca is not None:
                    row["counter_give"] = list(cg)
                    row["counter_ask"] = list(ca)
                if r_msg:
                    row["message"] = r_msg
                if r_note is not None:
                    row["note"] = r_note
                return row

            any_llm_resp = any(player_by_color[c].is_llm for c in to_poll)
            if any_llm_resp and len(to_poll) > 1:
                def _poll_one(c: Color):
                    r_rng = random.Random(derive_seed("v2_resp", game_id, step_num, c.value))
                    can_ctr = enable_counter_offers and (player_num_resource_cards(game.state, c) > 0)
                    return player_by_color[c].choose_trade_response(
                        game,
                        c,
                        offer,
                        trade_ledger,
                        r_rng,
                        tracker,
                        step_num,
                        can_afford_original=can_afford_map[c],
                        allow_counter=can_ctr,
                        max_cards_per_side=max_cards_per_side,
                        prior_counters=frozen_prior_ctrs[c],
                        table_talk=frozen_talk,
                        private_note=frozen_notes[c],
                    )

                with ThreadPoolExecutor(max_workers=len(to_poll)) as ex:
                    futs = {c: ex.submit(_poll_one, c) for c in to_poll}
                    wait_futures(list(futs.values()))
                    first_exc: Optional[BaseException] = None
                    for c in to_poll:
                        fut = futs[c]
                        exc = fut.exception()
                        if exc is not None:
                            if first_exc is None:
                                first_exc = exc
                            continue
                        dec, cg, ca, r_tel, r_msg, r_note = fut.result()
                        r_entry = _build_resp_entry(c, dec, cg, ca, r_tel, r_msg, r_note)
                        _append_log(decision_log_path, r_entry)
                        logged_resp[c] = r_entry
                    if first_exc is not None:
                        raise first_exc
            else:
                for c in to_poll:
                    r_rng = random.Random(derive_seed("v2_resp", game_id, step_num, c.value))
                    can_ctr = enable_counter_offers and (player_num_resource_cards(game.state, c) > 0)
                    dec, cg, ca, r_tel, r_msg, r_note = player_by_color[c].choose_trade_response(
                        game,
                        c,
                        offer,
                        trade_ledger,
                        r_rng,
                        tracker,
                        step_num,
                        can_afford_original=can_afford_map[c],
                        allow_counter=can_ctr,
                        max_cards_per_side=max_cards_per_side,
                        prior_counters=frozen_prior_ctrs[c],
                        table_talk=frozen_talk,
                        private_note=frozen_notes[c],
                    )
                    r_entry = _build_resp_entry(c, dec, cg, ca, r_tel, r_msg, r_note)
                    _append_log(decision_log_path, r_entry)
                    logged_resp[c] = r_entry

        # Apply ALL responder stats, counter tracking, chat, and notes in deterministic seat order!
        responses: List[TradeResponse] = []
        responder_messages: Dict[Color, str] = {}
        for opp in opponents:
            if opp in logged_resp:
                r_entry = logged_resp[opp]
                dec = str(r_entry["decision"])
                cg_raw = r_entry.get("counter_give")
                ca_raw = r_entry.get("counter_ask")
                cg_t = tuple(cg_raw) if cg_raw is not None else None
                ca_t = tuple(ca_raw) if ca_raw is not None else None
                r_msg = str(r_entry.get("message") or "")
                r_note = r_entry.get("note")
                add_tel(opp, r_entry.get("telemetry", {}))
                stats[opp]["responses_asked"] += 1
                if dec == "accept":
                    stats[opp]["responses_accepted"] += 1
                elif dec == "counter" and cg_t is not None and ca_t is not None:
                    stats[opp]["counters_made"] += 1
                    prior_counters_by_seat[opp].add((*cg_t, *ca_t))
                ev_lbl = f"trade_{dec}"
                applied_r_msg = apply_seat_extras(opp, state.num_turns, ev_lbl, r_msg, r_note)
                if applied_r_msg:
                    responder_messages[opp] = applied_r_msg
                responses.append(
                    TradeResponse(
                        responder=opp,
                        decision=dec,
                        auto_rejected=False,
                        message=applied_r_msg,
                        counter_give=cg_t,  # type: ignore[arg-type]
                        counter_ask=ca_t,  # type: ignore[arg-type]
                    )
                )
            else:
                responses.append(TradeResponse(responder=opp, decision="reject", auto_rejected=True))

        # 2c. Confirm, accept_counter, or cancel (gated on `acceptors or affordable_counters` — Blocker 5 fix!).
        acceptors = [r.responder for r in responses if r.decision == "accept"]
        counters_all = [r for r in responses if r.decision == "counter" and r.counter_give and r.counter_ask]
        affordable_counters = [
            r for r in counters_all if offerer_can_afford_counter(game, active, r.counter_ask)  # type: ignore[arg-type]
        ]
        unaffordable_counters = [r for r in counters_all if r not in affordable_counters]
        counter_by_responder = {r.responder: r for r in affordable_counters}

        partner: Optional[Color] = None
        resolution = "rejected_all"
        executed_give: Optional[Tuple[int, int, int, int, int]] = None
        executed_ask: Optional[Tuple[int, int, int, int, int]] = None

        if not acceptors and not affordable_counters:
            t_status = "cancelled" if unaffordable_counters else "rejected_all"
            resolution = "cancel" if unaffordable_counters else "rejected_all"
        else:
            if acceptors:
                stats[active]["offers_accepted_by_any"] += 1
            if (
                replay_cursor < len(replay_entries)
                and replay_entries[replay_cursor].get("event") == "trade_confirm"
                and replay_entries[replay_cursor].get("step") == step_num
            ):
                c_entry = replay_entries[replay_cursor]
                replay_cursor += 1
                if c_entry.get("color") != active.value:
                    raise RuntimeError(f"Trade confirm log mismatch at step {step_num}: {c_entry}")
                add_tel(active, c_entry.get("telemetry", {}))
                p_name = c_entry.get("partner")
                partner = COLOR_BY_VALUE[p_name] if p_name else None
                resolution = str(
                    c_entry.get("resolution") or ("original" if partner is not None else "cancel")
                )
                t_status = str(c_entry.get("status", "completed" if partner else "cancelled"))
                c_msg = str(c_entry.get("message") or "")
                c_note = c_entry.get("note")
                ev_c_lbl = (
                    "trade_accept_counter"
                    if resolution == "counter"
                    else ("trade_confirm" if resolution == "original" else "trade_cancel")
                )
                apply_seat_extras(active, state.num_turns, ev_c_lbl, c_msg, c_note)
            else:
                c_rng = random.Random(derive_seed("v2_confirm", game_id, step_num))
                resolution, partner, confirm_tel, c_msg, c_note = seat_p.choose_trade_confirm(
                    game,
                    active,
                    offer,
                    acceptors,
                    trade_ledger,
                    c_rng,
                    tracker,
                    step_num,
                    affordable_counters=affordable_counters,
                    unaffordable_counters=unaffordable_counters,
                    responder_messages=responder_messages,
                    table_talk=table_talk,
                    private_note=private_notes[active],
                )
                add_tel(active, confirm_tel)
                if resolution == "cancel" or partner is None:
                    resolution = "cancel"
                    partner = None
                    t_status = "cancelled"
                else:
                    t_status = "completed"
                ev_c_lbl = (
                    "trade_accept_counter"
                    if resolution == "counter"
                    else ("trade_confirm" if resolution == "original" else "trade_cancel")
                )
                applied_c_msg = apply_seat_extras(active, state.num_turns, ev_c_lbl, c_msg, c_note)

                ex_g: Optional[List[int]] = None
                ex_a: Optional[List[int]] = None
                if resolution == "original" and partner is not None:
                    ex_g = list(offer.give)
                    ex_a = list(offer.ask)
                elif resolution == "counter" and partner is not None:
                    ctr_r = counter_by_responder[partner]
                    assert ctr_r.counter_ask is not None and ctr_r.counter_give is not None
                    ex_g = list(ctr_r.counter_ask)
                    ex_a = list(ctr_r.counter_give)

                c_log: Dict[str, Any] = {
                    "step": step_num,
                    "event": "trade_confirm",
                    "turn": state.num_turns,
                    "color": active.value,
                    "resolution": resolution,
                    "partner": partner.value if partner is not None else None,
                    "status": t_status,
                    "telemetry": confirm_tel,
                }
                if ex_g is not None and ex_a is not None:
                    c_log["executed_give"] = ex_g
                    c_log["executed_ask"] = ex_a
                if applied_c_msg:
                    c_log["message"] = applied_c_msg
                if c_note is not None:
                    c_log["note"] = c_note
                _append_log(decision_log_path, c_log)

            if partner is not None and resolution == "original":
                commit_domestic_trade(game, offer, partner)
                executed_give = offer.give
                executed_ask = offer.ask
                stats[active]["trades_confirmed_as_offerer"] += 1
                stats[partner]["trades_confirmed_as_partner"] += 1
                clear_hand_change_caches()
            elif partner is not None and resolution == "counter":
                ctr_r = counter_by_responder[partner]
                assert ctr_r.counter_give is not None and ctr_r.counter_ask is not None
                execute_counter_swap(game, active, partner, ctr_r.counter_give, ctr_r.counter_ask)
                executed_give = ctr_r.counter_ask
                executed_ask = ctr_r.counter_give
                stats[active]["trades_confirmed_as_offerer"] += 1
                stats[partner]["trades_confirmed_as_partner"] += 1
                stats[active]["counters_accepted_as_offerer"] += 1
                stats[partner]["counters_accepted_as_responder"] += 1
                clear_hand_change_caches()

        trade_ledger.append(
            TradeRecord(
                turn=state.num_turns,
                offer=offer,
                responses=responses,
                partner=partner,
                status=t_status,
                resolution=resolution,
                executed_give=executed_give,
                executed_ask=executed_ask,
            )
        )
        step_num += 1
        if verify_invariants_each_step:
            verify_game_invariants(game)

    verify_game_invariants(game)
    winner = _winning_color_turn_owner_only(game)
    placements, vps = _rank_players_final(game, winner)
    elapsed_s = time.perf_counter() - t_game0

    seat_results: List[Dict[str, Any]] = []
    for c in SEAT_COLORS:
        row = dict(stats[c])
        row["won"] = 1 if (winner is not None and c == winner) else 0
        row["final_vp"] = vps[c]
        row["placement"] = placements[c]
        row["latency_s"] = round(row["latency_s"], 3)
        row["cost_usd"] = round(row["cost_usd"], 6)
        row["list_equiv_cost_usd"] = round(row["list_equiv_cost_usd"], 6)
        seat_results.append(row)

    out_game: Dict[str, Any] = {
        "game_id": game_id,
        "board_seed": board_seed,
        "enable_trading": enable_trading,
        "turns": int(game.state.num_turns),
        "truncated_at_max_turns": winner is None,
        "winner_color": winner.value if winner is not None else None,
        "winner_agent": player_by_color[winner].label if winner is not None else None,
        "total_trades_offered": len(trade_ledger),
        "total_trades_completed": sum(1 for t in trade_ledger if t.status == "completed"),
        "total_counters_made": sum(int(r["counters_made"]) for r in seat_results),
        "total_counters_completed": sum(
            1 for t in trade_ledger if t.status == "completed" and t.resolution == "counter"
        ),
        "elapsed_s": round(elapsed_s, 3),
        "total_cost_usd": round(sum(r["cost_usd"] for r in seat_results), 6),
        "seats": seat_results,
        "trade_ledger": [t.to_dict() for t in trade_ledger],
        "final_snapshot": GameSnapshot.from_game(game).to_dict(),
    }
    if enable_chat:
        out_game["table_talk"] = table_talk
    return out_game


def summarize_arena_blocks(games: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate completed Williams-square blocks into per-agent block-level metrics."""
    by_block: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for g in games:
        by_block[int(g.get("block_index", 0))].append(g)

    def _is_complete_block(gs: List[Dict[str, Any]]) -> bool:
        if len(gs) != 4:
            return False
        rots = {int(g.get("rotation_index", -1)) for g in gs}
        return rots == {0, 1, 2, 3}

    complete_blocks = sorted(b for b, gs in by_block.items() if _is_complete_block(gs))
    incomplete_blocks = sorted(b for b, gs in by_block.items() if not _is_complete_block(gs))
    complete_games = [g for b in complete_blocks for g in by_block[b]]

    agent_rows: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    block_win_shares: Dict[str, List[float]] = defaultdict(list)
    block_vp_means: Dict[str, List[float]] = defaultdict(list)
    block_place_means: Dict[str, List[float]] = defaultdict(list)

    for b in complete_blocks:
        b_wins: Dict[str, int] = defaultdict(int)
        b_vps: Dict[str, List[float]] = defaultdict(list)
        b_places: Dict[str, List[float]] = defaultdict(list)
        b_agents: set[str] = set()
        for g in by_block[b]:
            for s in g["seats"]:
                name = s["agent"]
                agent_rows[name].append(s)
                b_agents.add(name)
                b_wins[name] += int(s["won"])
                b_vps[name].append(float(s["final_vp"]))
                b_places[name].append(float(s["placement"]))
        for name in b_agents:
            block_win_shares[name].append(b_wins[name] / 4.0)
            block_vp_means[name].append(sum(b_vps[name]) / len(b_vps[name]))
            block_place_means[name].append(sum(b_places[name]) / len(b_places[name]))

    def _mean_se(xs: Sequence[float]) -> Tuple[float, Optional[float]]:
        n = len(xs)
        if n == 0:
            return (0.0, None)
        m = sum(xs) / n
        if n < 2:
            return (m, None)
        v = sum((x - m) ** 2 for x in xs) / (n - 1)
        return (m, math.sqrt(v / n))

    standings: List[Dict[str, Any]] = []
    for name, rows in agent_rows.items():
        n = len(rows)
        ws_mean, ws_se = _mean_se(block_win_shares[name])
        vp_mean, vp_se = _mean_se(block_vp_means[name])
        pl_mean, pl_se = _mean_se(block_place_means[name])
        offers = sum(int(r["offers_made"]) for r in rows)
        acc_any = sum(int(r["offers_accepted_by_any"]) for r in rows)
        conf_off = sum(int(r["trades_confirmed_as_offerer"]) for r in rows)
        conf_part = sum(int(r["trades_confirmed_as_partner"]) for r in rows)
        ctrs_made = sum(int(r.get("counters_made", 0)) for r in rows)
        ctrs_acc_resp = sum(int(r.get("counters_accepted_as_responder", 0)) for r in rows)
        standings.append(
            {
                "agent": name,
                "games": n,
                "wins": sum(int(r["won"]) for r in rows),
                "win_rate": round(ws_mean, 4),
                "block_se_win_rate": round(ws_se, 4) if ws_se is not None else None,
                "mean_vp": round(vp_mean, 3),
                "block_se_vp": round(vp_se, 3) if vp_se is not None else None,
                "mean_placement": round(pl_mean, 3),
                "block_se_placement": round(pl_se, 3) if pl_se is not None else None,
                "offers_per_game": round(offers / max(1, n), 2),
                "offer_accept_rate": round(acc_any / offers, 4) if offers else 0.0,
                "trades_as_offerer_per_game": round(conf_off / max(1, n), 2),
                "trades_as_partner_per_game": round(conf_part / max(1, n), 2),
                "counters_per_game": round(ctrs_made / max(1, n), 2),
                "counter_accept_rate": round(ctrs_acc_resp / ctrs_made, 4) if ctrs_made else 0.0,
                "chat_messages_per_game": round(
                    sum(int(r.get("chat_messages_sent", 0)) for r in rows) / max(1, n), 2
                ),
                "calls_per_game": round(sum(int(r["calls"]) for r in rows) / max(1, n), 1),
                "retries": sum(int(r.get("retries", 0)) for r in rows),
                "truncations": sum(int(r.get("truncations", 0)) for r in rows),
                "invalid_moves": sum(int(r["invalid_moves"]) for r in rows),
                "invalid_trades": sum(int(r["invalid_trades"]) for r in rows),
                "dropped_messages": sum(int(r.get("dropped_messages", 0)) for r in rows),
                "dropped_notes": sum(int(r.get("dropped_notes", 0)) for r in rows),
                "total_cost_usd": round(sum(float(r["cost_usd"]) for r in rows), 4),
                "total_list_equiv_cost_usd": round(
                    sum(float(r["list_equiv_cost_usd"]) for r in rows), 4
                ),
            }
        )
    standings.sort(key=lambda r: (-r["win_rate"], r["mean_placement"], -r["mean_vp"]))

    all_seats = [s for g in games for s in g.get("seats", [])]
    return {
        "complete_blocks": len(complete_blocks),
        "incomplete_blocks": incomplete_blocks,
        "complete_games": len(complete_games),
        "all_completed_games": len(games),
        "mean_turns": round(
            sum(int(g["turns"]) for g in complete_games) / max(1, len(complete_games)), 1
        )
        if complete_games
        else 0.0,
        "truncated_games": sum(1 for g in games if g.get("truncated_at_max_turns")),
        "mean_trades_offered_per_game": round(
            sum(int(g["total_trades_offered"]) for g in complete_games) / max(1, len(complete_games)), 2
        )
        if complete_games
        else 0.0,
        "mean_trades_completed_per_game": round(
            sum(int(g["total_trades_completed"]) for g in complete_games) / max(1, len(complete_games)), 2
        )
        if complete_games
        else 0.0,
        "mean_counters_made_per_game": round(
            sum(int(g.get("total_counters_made", 0)) for g in complete_games)
            / max(1, len(complete_games)),
            2,
        )
        if complete_games
        else 0.0,
        "mean_counters_completed_per_game": round(
            sum(int(g.get("total_counters_completed", 0)) for g in complete_games)
            / max(1, len(complete_games)),
            2,
        )
        if complete_games
        else 0.0,
        "total_invalid_moves": sum(int(s.get("invalid_moves", 0)) for s in all_seats),
        "total_invalid_trades": sum(int(s.get("invalid_trades", 0)) for s in all_seats),
        "total_truncations": sum(int(s.get("truncations", 0)) for s in all_seats),
        "total_cost_usd": round(sum(float(g["total_cost_usd"]) for g in games), 4),
        "standings": standings,
    }


def _manifest_config_hash(cfg: Dict[str, Any]) -> str:
    canonical = json.dumps(cfg, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def build_arena_manifest_config(
    agent_specs: Sequence[str],
    start_seed: int,
    enable_trading: bool,
    max_offers_per_turn: int,
    max_cards_per_side: int,
    max_turns: int,
    max_tokens: int,
    effort: Optional[str],
    free_tier: bool,
    bot_propose_margin: float,
    enable_counter_offers: bool = False,
    enable_chat: bool = False,
    enable_notes: bool = False,
    bot_counter_margin: float = BOT_COUNTER_MARGIN_DEFAULT,
    ollama_num_ctx: Optional[int] = None,
) -> Tuple[Dict[str, Any], str, str]:
    """Build `(manifest_cfg, prompt_version, config_hash)` preserving exact v2.0 hashes when v2.1 flags are off."""
    any_v21 = bool(enable_counter_offers or enable_chat or enable_notes)
    prompt_ver = V2_FEATURE_PROMPT_VERSION if any_v21 else V2_PROMPT_VERSION
    manifest_cfg: Dict[str, Any] = {
        "agent_specs": list(agent_specs),
        "start_seed": int(start_seed),
        "enable_trading": bool(enable_trading),
        "max_offers_per_turn": int(max_offers_per_turn),
        "max_cards_per_side": int(max_cards_per_side),
        "max_turns": int(max_turns),
        "max_tokens": int(max_tokens),
        "effort": effort,
        "free_tier": bool(free_tier),
        "bot_propose_margin": float(bot_propose_margin),
        "prompt_version": prompt_ver,
    }
    if any_v21:
        feat: Dict[str, Any] = {
            "counter_offers": bool(enable_counter_offers),
            "chat": bool(enable_chat),
            "notes": bool(enable_notes),
            "max_chat_len": MAX_CHAT_LEN,
            "max_note_len": MAX_NOTE_LEN,
            "trade_ledger_window": TRADE_LEDGER_WINDOW,
            "table_talk_window": TABLE_TALK_WINDOW,
        }
        if enable_counter_offers:
            feat["bot_counter_margin"] = float(bot_counter_margin)
        manifest_cfg["features"] = feat
    if ollama_num_ctx is not None:
        manifest_cfg["ollama_num_ctx"] = int(ollama_num_ctx)
    return (manifest_cfg, prompt_ver, _manifest_config_hash(manifest_cfg))


def run_williams_arena(
    agent_specs: Sequence[str],  # length 4
    num_blocks: int = 1,
    start_seed: int = 5000,
    enable_trading: bool = True,
    max_offers_per_turn: int = MAX_OFFERS_PER_TURN_DEFAULT,
    max_cards_per_side: int = MAX_CARDS_PER_SIDE_DEFAULT,
    max_turns: int = 250,
    max_tokens: int = 4096,
    effort: Optional[str] = None,
    free_tier: bool = False,
    min_interval_s: float = 0.0,
    allow_unpriced: bool = False,
    bot_propose_margin: float = BOT_PROPOSE_MARGIN_DEFAULT,
    bot_counter_margin: float = BOT_COUNTER_MARGIN_DEFAULT,
    enable_counter_offers: bool = False,
    enable_chat: bool = False,
    enable_notes: bool = False,
    ollama_num_ctx: Optional[int] = None,
    max_budget_usd: Optional[float] = 50.0,
    out_dir: Optional[Path] = None,
    verify_invariants_each_step: bool = False,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Run `num_blocks` Williams-square 4-game matched blocks with manifest protection and full resume."""
    if len(agent_specs) != 4:
        raise ValueError("Williams arena requires exactly 4 agent specs")
    if enable_counter_offers and not enable_trading:
        raise ValueError("--counter-offers cannot be enabled when --no-trading is set")
    if ollama_num_ctx is not None and ollama_num_ctx < 1:
        raise ValueError("--ollama-num-ctx must be a positive integer")

    manifest_cfg, prompt_ver, config_hash = build_arena_manifest_config(
        agent_specs=agent_specs,
        start_seed=start_seed,
        enable_trading=enable_trading,
        max_offers_per_turn=max_offers_per_turn,
        max_cards_per_side=max_cards_per_side,
        max_turns=max_turns,
        max_tokens=max_tokens,
        effort=effort,
        free_tier=free_tier,
        bot_propose_margin=bot_propose_margin,
        enable_counter_offers=enable_counter_offers,
        enable_chat=enable_chat,
        enable_notes=enable_notes,
        bot_counter_margin=bot_counter_margin,
        ollama_num_ctx=ollama_num_ctx,
    )

    # Validate & construct seats BEFORE touching or claiming `out_dir`.
    counts: Dict[str, int] = defaultdict(int)
    totals: Dict[str, int] = defaultdict(int)
    base_names = [_parse_seat_spec_overrides(sp)[0] for sp in agent_specs]
    for bn in base_names:
        totals[bn] += 1
    base_players: List[SeatPlayer] = []
    for sp, bn in zip(agent_specs, base_names):
        counts[bn] += 1
        label = f"{bn}#{counts[bn]}" if totals[bn] > 1 else bn
        base_players.append(
            build_seat_player(
                sp,
                seat_label=label,
                enable_trading=enable_trading,
                max_offers_per_turn=max_offers_per_turn,
                max_cards_per_side=max_cards_per_side,
                max_tokens=max_tokens,
                effort=effort,
                free_tier=free_tier,
                min_interval_s=min_interval_s,
                allow_unpriced=allow_unpriced,
                bot_propose_margin=bot_propose_margin,
                bot_counter_margin=bot_counter_margin,
                enable_counter_offers=enable_counter_offers,
                enable_chat=enable_chat,
                enable_notes=enable_notes,
                ollama_num_ctx=ollama_num_ctx,
            )
        )

    manifest_path = (Path(out_dir) / "manifest.json") if out_dir else None
    games_jsonl = (Path(out_dir) / "games.jsonl") if out_dir else None
    calls_jsonl = (Path(out_dir) / "calls.jsonl") if out_dir else None
    decisions_dir = (Path(out_dir) / "decisions") if out_dir else None

    if out_dir:
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        assert manifest_path is not None
        has_decision_logs = bool(
            decisions_dir and decisions_dir.exists() and any(decisions_dir.glob("*.jsonl"))
        )
        if manifest_path.exists():
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
            if existing.get("config_hash") != config_hash:
                raise ValueError(
                    f"Output directory {out_dir} belongs to a different arena config "
                    f"(existing hash {existing.get('config_hash')}, requested {config_hash}). "
                    f"Use a fresh --out directory to avoid mixing runs."
                )
        elif (
            (games_jsonl and games_jsonl.exists())
            or (calls_jsonl and calls_jsonl.exists())
            or has_decision_logs
        ):
            raise ValueError(
                f"Output directory {out_dir} contains existing run files without manifest.json. "
                f"Use a fresh --out directory."
            )
        else:
            manifest_path.write_text(
                json.dumps(
                    {
                        "schema_version": "2.1" if (enable_counter_offers or enable_chat or enable_notes) else "2.0",
                        "prompt_version": prompt_ver,
                        "config_hash": config_hash,
                        "config": manifest_cfg,
                    },
                    indent=2,
                ),
                encoding="utf-8",
                newline="\n",
            )
    if decisions_dir:
        decisions_dir.mkdir(parents=True, exist_ok=True)

    completed_by_id: Dict[str, Dict[str, Any]] = {}
    if games_jsonl and games_jsonl.exists():
        for g in _load_jsonl(games_jsonl, repair_torn_tail=True):
            completed_by_id[g["game_id"]] = g

    prior_calls = _load_jsonl(calls_jsonl, repair_torn_tail=True) if calls_jsonl else []
    spent_usd_ref = [sum(float(c.get("cost_usd", 0.0)) for c in prior_calls)]

    requested_schedule: List[Tuple[int, int, int, Tuple[int, int, int, int], str]] = []
    for b_idx in range(num_blocks):
        board_seed = start_seed + b_idx
        square = WILLIAMS_SQUARES[b_idx % len(WILLIAMS_SQUARES)]
        for rot_idx, perm in enumerate(square):
            game_id = f"b{b_idx:03d}_r{rot_idx}_s{board_seed}_{'trade' if enable_trading else 'notrade'}"
            requested_schedule.append((b_idx, rot_idx, board_seed, perm, game_id))
    target_game_ids = [item[4] for item in requested_schedule]

    paused_reason = ""
    total_target = len(requested_schedule)

    for b_idx, rot_idx, board_seed, perm, game_id in requested_schedule:
        if game_id in completed_by_id:
            continue
        seated = [base_players[p_i] for p_i in perm]
        dlog = (decisions_dir / f"{game_id}.jsonl") if decisions_dir else None
        try:
            g_res = play_arena_game(
                game_id=game_id,
                board_seed=board_seed,
                seat_players=seated,
                enable_trading=enable_trading,
                max_offers_per_turn=max_offers_per_turn,
                max_cards_per_side=max_cards_per_side,
                max_turns=max_turns,
                enable_counter_offers=enable_counter_offers,
                enable_chat=enable_chat,
                enable_notes=enable_notes,
                decision_log_path=dlog,
                calls_log_path=calls_jsonl,
                max_budget_usd=max_budget_usd,
                spent_usd_ref=spent_usd_ref,
                verify_invariants_each_step=verify_invariants_each_step,
            )
        except (QuotaExhaustedError, BudgetCapExceededError, ArenaAPIError) as stop_exc:
            paused_reason = f"{type(stop_exc).__name__}: {stop_exc}"
            if progress_cb:
                progress_cb(
                    f"Paused cleanly mid-block at {game_id} (decision & call logs saved for exact resume): {paused_reason}"
                )
            break
        g_res["block_index"] = b_idx
        g_res["rotation_index"] = rot_idx
        completed_by_id[game_id] = g_res
        _append_log(games_jsonl, g_res)
        if progress_cb:
            done_cnt = sum(1 for gid in target_game_ids if gid in completed_by_id)
            progress_cb(
                f"[{done_cnt}/{total_target}] {game_id}: winner={g_res['winner_agent']} "
                f"({g_res['winner_color']}) turns={g_res['turns']} "
                f"trades={g_res['total_trades_completed']}/{g_res['total_trades_offered']} "
                f"counters={g_res['total_counters_completed']}/{g_res['total_counters_made']} "
                f"cost=${g_res['total_cost_usd']:.4f}"
            )

    ordered_games = [completed_by_id[gid] for gid in target_game_ids if gid in completed_by_id]
    summary = summarize_arena_blocks(ordered_games)

    all_calls = _load_jsonl(calls_jsonl, repair_torn_tail=True) if calls_jsonl else []
    target_set = set(target_game_ids)
    run_calls = [c for c in all_calls if c.get("game_id") in target_set]
    partial_games = 0
    if decisions_dir and decisions_dir.exists():
        for gid in target_game_ids:
            if gid not in completed_by_id and (decisions_dir / f"{gid}.jsonl").exists():
                partial_games += 1

    summary["enable_trading"] = enable_trading
    summary["enable_counter_offers"] = enable_counter_offers
    summary["enable_chat"] = enable_chat
    summary["enable_notes"] = enable_notes
    summary["config_hash"] = config_hash
    summary["paused_reason"] = paused_reason
    summary["partial_games_in_progress"] = partial_games
    summary["all_calls_count"] = len(run_calls)
    summary["all_calls_cost_usd"] = (
        round(sum(float(c.get("cost_usd", 0.0)) for c in run_calls), 6)
        if run_calls
        else summary["total_cost_usd"]
    )
    summary["all_calls_list_equiv_cost_usd"] = round(
        sum(float(c.get("list_equiv_cost_usd", 0.0)) for c in run_calls), 6
    )
    summary["all_calls_truncations"] = sum(1 for c in run_calls if c.get("truncated"))
    summary["complete"] = (len(ordered_games) == total_target) and not paused_reason

    report = {
        "schema_version": "2.1" if (enable_counter_offers or enable_chat or enable_notes) else "2.0",
        "prompt_version": prompt_ver,
        "config_hash": config_hash,
        "config": {**manifest_cfg, "min_interval_s": float(min_interval_s), "num_blocks": num_blocks},
        "summary": summary,
        "games": [
            {k: v for k, v in g.items() if k != "final_snapshot"} for g in ordered_games
        ],
    }
    if out_dir:
        (Path(out_dir) / "summary.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8", newline="\n"
        )
    return report
