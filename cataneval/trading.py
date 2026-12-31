"""External domestic trading engine, strict validation, sanitization, and trade-aware bot for CatanEval v2.0/v2.1.

Bypasses Catanatron 3.3.0's buggy OFFER_TRADE / ACCEPT_TRADE / REJECT_TRADE state machine
(which asks offerers in seats 1-3 to decide their own trades and fails to validate hands).
Negotiation runs cleanly in `TradeSession`; only accepted swaps commit to Catanatron via
`CONFIRM_TRADE` with `validate_action=False` after strict pre-commit verification.
"""

from __future__ import annotations

import random
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from catanatron.game import Game
from catanatron.models.enums import RESOURCES, Action, ActionPrompt, ActionRecord, ActionType
from catanatron.models.player import Color
from catanatron.players.value import get_value_fn
from catanatron.state_functions import (
    get_player_freqdeck,
    player_has_rolled,
    player_key,
    player_num_resource_cards,
    player_resource_freqdeck_contains,
)

RESOURCE_INDEX: Dict[str, int] = {res: i for i, res in enumerate(RESOURCES)}
MAX_CARDS_PER_SIDE_DEFAULT = 4
MAX_OFFERS_PER_TURN_DEFAULT = 2
BOT_PROPOSE_MARGIN_DEFAULT = 15.0
BOT_ACCEPT_MARGIN_DEFAULT = 1.5
BOT_COUNTER_MARGIN_DEFAULT = 12.0
MAX_CHAT_LEN = 160
MAX_NOTE_LEN = 500
TRADE_LEDGER_WINDOW = 15
TABLE_TALK_WINDOW = 20

_STRIP_DELIMS_RE = re.compile(r"[<>{}`]")
_COLLAPSE_EQ_RE = re.compile(r"=+")
_COLLAPSE_WS_RE = re.compile(r"\s+")


def _sanitize_untrusted_text(raw: Any, max_len: int) -> Tuple[str, bool]:
    """Sanitize untrusted chat/note text strictly and idempotently.

    Order prevents reconstructed delimiters (e.g. ``=`==`` -> ``===``):
      1. NFKC normalization
      2. Replace CR/LF/TAB with space and remove Unicode Cc/Cf/Cs control, zero-width & bidi chars
      3. Strip `<`, `>`, `{`, `}`, and backticks
      4. Collapse runs of `=` into a single `=`
      5. Collapse whitespace
      6. Cap length last

    Returns `(sanitized_text, dropped_invalid)`.
    """
    if raw is None:
        return ("", False)
    if not isinstance(raw, str):
        return ("", True)
    s = unicodedata.normalize("NFKC", raw)
    out_chars: List[str] = []
    for ch in s:
        if ch in ("\r", "\n", "\t"):
            out_chars.append(" ")
            continue
        if ord(ch) == 127:
            continue
        cat = unicodedata.category(ch)
        if cat in ("Cc", "Cf", "Cs"):
            continue
        out_chars.append(ch)
    s = "".join(out_chars)
    s = _STRIP_DELIMS_RE.sub("", s)
    s = _COLLAPSE_EQ_RE.sub("=", s)
    s = _COLLAPSE_WS_RE.sub(" ", s).strip()
    if len(s) > max_len:
        s = s[:max_len].rstrip()
    return (s, False)


def sanitize_table_talk(raw: Any, max_len: int = MAX_CHAT_LEN) -> Tuple[str, bool]:
    """Sanitize an optional public table-talk message (max 160 chars)."""
    return _sanitize_untrusted_text(raw, max_len=max_len)


def sanitize_private_note(raw: Any, max_len: int = MAX_NOTE_LEN) -> Tuple[Optional[str], bool]:
    """Sanitize an optional private scratchpad note (max 500 chars).

    Returns `(None, False)` when omitted, `(None, True)` when non-string/invalid,
    or `(sanitized_str, False)` when valid (including empty string to clear notes).
    """
    if raw is None:
        return (None, False)
    if not isinstance(raw, str):
        return (None, True)
    cleaned, _ = _sanitize_untrusted_text(raw, max_len=max_len)
    return (cleaned, False)


@dataclass(frozen=True)
class TradeOffer:
    """Validated 4-player domestic trade offer (offerer gives `give`, asks `ask`)."""

    offerer: Color
    give: Tuple[int, int, int, int, int]  # (WOOD, BRICK, SHEEP, WHEAT, ORE)
    ask: Tuple[int, int, int, int, int]
    message: str = ""

    def as_10_tuple(self) -> Tuple[int, ...]:
        return (*self.give, *self.ask)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "offerer": self.offerer.value,
            "give": {res: self.give[i] for i, res in enumerate(RESOURCES) if self.give[i] > 0},
            "ask": {res: self.ask[i] for i, res in enumerate(RESOURCES) if self.ask[i] > 0},
            "message": self.message,
        }

    def describe(self) -> str:
        give_s = format_resource_counts(self.give)
        ask_s = format_resource_counts(self.ask)
        return f"{self.offerer.value} offers {give_s} for {ask_s}"


@dataclass(frozen=True)
class TradeResponse:
    """One opponent's response to a TradeOffer (`accept` | `reject` | `counter`).

    For `decision == 'counter'`, `counter_give` is what the RESPONDER gives and
    `counter_ask` is what the RESPONDER asks from the original offerer.
    """

    responder: Color
    decision: str  # "accept" | "reject" | "counter"
    auto_rejected: bool = False  # True if silently rejected when both chat & counters are off
    message: str = ""
    counter_give: Optional[Tuple[int, int, int, int, int]] = None
    counter_ask: Optional[Tuple[int, int, int, int, int]] = None

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "responder": self.responder.value,
            "decision": self.decision,
            "auto_rejected": self.auto_rejected,
            "message": self.message,
        }
        if self.decision == "counter" and self.counter_give is not None and self.counter_ask is not None:
            d["counter_give"] = {
                res: self.counter_give[i] for i, res in enumerate(RESOURCES) if self.counter_give[i] > 0
            }
            d["counter_ask"] = {
                res: self.counter_ask[i] for i, res in enumerate(RESOURCES) if self.counter_ask[i] > 0
            }
        return d


@dataclass
class TradeRecord:
    """Complete public ledger entry for one domestic negotiation round."""

    turn: int
    offer: TradeOffer
    responses: List[TradeResponse] = field(default_factory=list)
    partner: Optional[Color] = None  # None if rejected by all or no deal
    status: str = "pending"  # "completed" | "rejected_all" | "cancelled"
    resolution: str = "rejected_all"  # "original" | "counter" | "cancel" | "rejected_all"
    executed_give: Optional[Tuple[int, int, int, int, int]] = None  # from offerer perspective
    executed_ask: Optional[Tuple[int, int, int, int, int]] = None  # from offerer perspective

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "turn": self.turn,
            "offer": self.offer.to_dict(),
            "responses": [r.to_dict() for r in self.responses],
            "partner": self.partner.value if self.partner is not None else None,
            "status": self.status,
            "resolution": self.resolution,
        }
        if self.executed_give is not None and self.executed_ask is not None:
            d["executed_give"] = {
                res: self.executed_give[i] for i, res in enumerate(RESOURCES) if self.executed_give[i] > 0
            }
            d["executed_ask"] = {
                res: self.executed_ask[i] for i, res in enumerate(RESOURCES) if self.executed_ask[i] > 0
            }
        return d

    def public_summary(self) -> str:
        """Public-only summary line.

        NEVER reveals auto_rejected vs voluntary reject, and NEVER distinguishes
        skipped confirm (unaffordable counter) from cancelled confirm (no offerer-hand leak).
        """
        offer_txt = self.offer.describe()
        if self.status == "completed" and self.partner is not None:
            if (
                self.resolution == "counter"
                and self.executed_give is not None
                and self.executed_ask is not None
            ):
                return (
                    f"T{self.turn}: {offer_txt} -> COUNTERED & COMPLETED with {self.partner.value} "
                    f"({self.offer.offerer.value} gave {format_resource_counts(self.executed_give)} "
                    f"for {format_resource_counts(self.executed_ask)})"
                )
            return f"T{self.turn}: {offer_txt} -> ACCEPTED & CONFIRMED with {self.partner.value}"

        acc = [r.responder.value for r in self.responses if r.decision == "accept"]
        ctrs = [
            f"{r.responder.value} (gives {format_resource_counts(r.counter_give)} for {format_resource_counts(r.counter_ask)})"
            for r in self.responses
            if r.decision == "counter" and r.counter_give is not None and r.counter_ask is not None
        ]
        if ctrs:
            parts: List[str] = []
            if acc:
                parts.append(f"accepted by [{', '.join(acc)}]")
            parts.append(f"countered by [{'; '.join(ctrs)}]")
            return f"T{self.turn}: {offer_txt} -> {', '.join(parts)}; NO DEAL"
        if self.status == "cancelled":
            return f"T{self.turn}: {offer_txt} -> accepted by [{', '.join(acc)}], CANCELLED by {self.offer.offerer.value}"
        return f"T{self.turn}: {offer_txt} -> REJECTED by all"


def counts_dict_to_tuple(counts: Dict[str, Any]) -> Tuple[int, int, int, int, int]:
    """Convert {'WOOD': 1, 'ORE': 2} to a strict 5-tuple of non-negative ints."""
    if not isinstance(counts, dict):
        raise ValueError("Resource counts must be a dict")
    arr = [0, 0, 0, 0, 0]
    for raw_k, raw_v in counts.items():
        if not isinstance(raw_k, str):
            raise ValueError(f"Invalid resource key: {raw_k!r}")
        key = raw_k.strip().upper()
        if key not in RESOURCE_INDEX:
            raise ValueError(f"Unknown resource: {raw_k!r}")
        if isinstance(raw_v, bool) or not isinstance(raw_v, int) or raw_v < 0:
            raise ValueError(f"Resource count for {key} must be a non-negative int, got {raw_v!r}")
        arr[RESOURCE_INDEX[key]] += raw_v
    return (arr[0], arr[1], arr[2], arr[3], arr[4])


def format_resource_counts(counts: Sequence[int]) -> str:
    parts = [f"{counts[i]} {RESOURCES[i]}" for i in range(5) if counts[i] > 0]
    return ", ".join(parts) if parts else "nothing"


def can_offer_domestic_trade(
    game: Game,
    offers_this_turn: int,
    max_offers_per_turn: int = MAX_OFFERS_PER_TURN_DEFAULT,
) -> bool:
    """Return True if the active player is allowed to initiate a domestic trade right now.

    Checks strictly public conditions + active player's own hand size (never opponent hands).
    """
    state = game.state
    if state.current_prompt != ActionPrompt.PLAY_TURN:
        return False
    if state.is_road_building:
        return False
    active = state.current_color()
    if not player_has_rolled(state, active):
        return False
    if offers_this_turn >= max_offers_per_turn:
        return False
    if player_num_resource_cards(state, active) <= 0:
        return False
    return any(
        player_num_resource_cards(state, c) > 0 for c in state.colors if c != active
    )


def validate_trade_offer(
    game: Game,
    offerer: Color,
    give: Sequence[int],
    ask: Sequence[int],
    offers_this_turn: int = 0,
    max_offers_per_turn: int = MAX_OFFERS_PER_TURN_DEFAULT,
    max_cards_per_side: int = MAX_CARDS_PER_SIDE_DEFAULT,
    prior_offers_since_hand_change: Optional[set[Tuple[int, ...]]] = None,
) -> Tuple[bool, str]:
    """Strictly validate a domestic trade offer against Catan rules & v2 house rules.

    Never reveals opponent private hands in error messages.
    """
    state = game.state
    if state.current_color() != offerer:
        return False, "Not your turn to offer a trade."
    if state.current_prompt != ActionPrompt.PLAY_TURN:
        return False, "Trades may only be offered during main turn."
    if state.is_road_building:
        return False, "Cannot offer trades while placing Road Building free roads."
    if not player_has_rolled(state, offerer):
        return False, "You must roll the dice before offering a trade."
    if offers_this_turn >= max_offers_per_turn:
        return False, f"Reached the per-turn limit of {max_offers_per_turn} trade offers."

    if len(give) != 5 or len(ask) != 5:
        return False, "Trade offer must specify counts for all 5 resources."
    if any(isinstance(x, bool) or not isinstance(x, int) or x < 0 for x in (*give, *ask)):
        return False, "Trade counts must be non-negative integers."

    give_sum = sum(give)
    ask_sum = sum(ask)
    if give_sum < 1 or ask_sum < 1:
        return False, "Both give and ask sides must include at least 1 card."
    if give_sum > max_cards_per_side or ask_sum > max_cards_per_side:
        return False, f"Each side of a trade is capped at {max_cards_per_side} cards."

    for i in range(5):
        if give[i] > 0 and ask[i] > 0:
            return False, f"Cannot both give and ask for {RESOURCES[i]} in the same trade."

    if not player_resource_freqdeck_contains(state, offerer, list(give)):
        return False, "You do not hold all the resources you offered to give."

    max_opp_cards = max(
        (player_num_resource_cards(state, c) for c in state.colors if c != offerer),
        default=0,
    )
    if max_opp_cards < ask_sum:
        return False, f"No opponent holds at least {ask_sum} total resource card(s)."

    offer_key = tuple(give) + tuple(ask)
    if prior_offers_since_hand_change is not None and offer_key in prior_offers_since_hand_change:
        return False, "Duplicate identical offer in the same turn before hands changed."

    return True, ""


def validate_counter_offer(
    game: Game,
    offer: TradeOffer,
    responder: Color,
    counter_give: Sequence[int],
    counter_ask: Sequence[int],
    max_cards_per_side: int = MAX_CARDS_PER_SIDE_DEFAULT,
    prior_counters_since_hand_change: Optional[set[Tuple[int, ...]]] = None,
) -> Tuple[bool, str]:
    """Validate a responder's counter-offer without ever checking the offerer's private hand.

    Direction is strictly from `responder`'s perspective:
      - `counter_give`: resources `responder` gives to `offer.offerer`
      - `counter_ask`: resources `responder` asks from `offer.offerer`
    """
    state = game.state
    if responder == offer.offerer or responder not in state.colors:
        return False, "Invalid counter-offer responder."
    if state.current_color() != offer.offerer or state.current_prompt != ActionPrompt.PLAY_TURN:
        return False, "Counter-offers are only valid during an active trade on the offerer's turn."

    if len(counter_give) != 5 or len(counter_ask) != 5:
        return False, "Counter-offer must specify counts for all 5 resources."
    if any(isinstance(x, bool) or not isinstance(x, int) or x < 0 for x in (*counter_give, *counter_ask)):
        return False, "Counter-offer counts must be non-negative integers."

    give_sum = sum(counter_give)
    ask_sum = sum(counter_ask)
    if give_sum < 1 or ask_sum < 1:
        return False, "Both give and ask sides must include at least 1 card."
    if give_sum > max_cards_per_side or ask_sum > max_cards_per_side:
        return False, f"Each side of a counter-offer is capped at {max_cards_per_side} cards."

    for i in range(5):
        if counter_give[i] > 0 and counter_ask[i] > 0:
            return False, f"Cannot both give and ask for {RESOURCES[i]} in the same counter-offer."

    if tuple(counter_give) == tuple(offer.ask) and tuple(counter_ask) == tuple(offer.give):
        return False, "Counter-offer matches the original offer; use action 'accept' instead."

    if not player_resource_freqdeck_contains(state, responder, list(counter_give)):
        return False, "You do not hold all the resources you offered to give in your counter-offer."

    # Only check public total card count of the offerer (never leak offerer's private hand!).
    offerer_cards = player_num_resource_cards(state, offer.offerer)
    if offerer_cards < ask_sum:
        return False, f"{offer.offerer.value} only holds {offerer_cards} total resource card(s)."

    counter_key = tuple(counter_give) + tuple(counter_ask)
    if prior_counters_since_hand_change is not None and counter_key in prior_counters_since_hand_change:
        return False, "Duplicate identical counter-offer in the same turn before hands changed."

    return True, ""


def responder_can_afford(game: Game, responder: Color, ask: Sequence[int]) -> bool:
    """Return True if `responder` holds all cards in `ask`."""
    return player_resource_freqdeck_contains(game.state, responder, list(ask))


def offerer_can_afford_counter(game: Game, offerer: Color, counter_ask: Sequence[int]) -> bool:
    """Return True if `offerer` holds all cards requested by a responder's counter-offer."""
    return player_resource_freqdeck_contains(game.state, offerer, list(counter_ask))


def commit_domestic_trade(game: Game, offer: TradeOffer, partner: Color) -> ActionRecord:
    """Atomically commit a validated domestic swap via Catanatron's CONFIRM_TRADE.

    Verifies BOTH players' hands before committing and asserts 19-card resource conservation.
    """
    state = game.state
    if partner == offer.offerer:
        raise ValueError("Cannot confirm a trade with yourself.")
    if partner not in state.colors:
        raise ValueError(f"Unknown trade partner: {partner!r}")
    if state.current_color() != offer.offerer or state.current_prompt != ActionPrompt.PLAY_TURN:
        raise ValueError("commit_domestic_trade must be called on offerer's PLAY_TURN.")
    if not player_resource_freqdeck_contains(state, offer.offerer, list(offer.give)):
        raise ValueError("Offerer no longer holds the offered resources.")
    if not player_resource_freqdeck_contains(state, partner, list(offer.ask)):
        raise ValueError("Partner does not hold the requested resources.")

    before_totals = _total_resource_conservation(game)
    confirm_action = Action(
        offer.offerer,
        ActionType.CONFIRM_TRADE,
        (*offer.give, *offer.ask, partner),
    )
    rec = game.execute(confirm_action, validate_action=False)
    after_totals = _total_resource_conservation(game)
    if before_totals != after_totals:
        raise RuntimeError(
            f"Resource conservation violated on trade commit: {before_totals} != {after_totals}"
        )
    return rec


def execute_counter_swap(
    game: Game,
    offerer: Color,
    responder: Color,
    counter_give: Sequence[int],
    counter_ask: Sequence[int],
) -> ActionRecord:
    """Commit an accepted counter-offer cleanly from offerer's perspective.

    `counter_give` is what `responder` gives; `counter_ask` is what `offerer` gives.
    """
    executed_offer = TradeOffer(
        offerer=offerer,
        give=(
            int(counter_ask[0]),
            int(counter_ask[1]),
            int(counter_ask[2]),
            int(counter_ask[3]),
            int(counter_ask[4]),
        ),
        ask=(
            int(counter_give[0]),
            int(counter_give[1]),
            int(counter_give[2]),
            int(counter_give[3]),
            int(counter_give[4]),
        ),
    )
    return commit_domestic_trade(game, executed_offer, responder)


def _total_resource_conservation(game: Game) -> Tuple[int, int, int, int, int]:
    """Sum bank + all players' hands for each of the 5 resources (always 19 each in base Catan)."""
    state = game.state
    totals = list(state.resource_freqdeck)
    for c in state.colors:
        hand = get_player_freqdeck(state, c)
        for i in range(5):
            if hand[i] < 0:
                raise RuntimeError(f"Negative hand detected for {c.value}: {hand}")
            totals[i] += hand[i]
    return (totals[0], totals[1], totals[2], totals[3], totals[4])


def verify_game_invariants(game: Game) -> None:
    """Assert every resource count is non-negative and total bank+hands == 19 per resource."""
    totals = _total_resource_conservation(game)
    if totals != (19, 19, 19, 19, 19):
        raise RuntimeError(f"Resource conservation invariant broken: totals={totals}")


class TradeValueFunctionBot:
    """Trade-aware heuristic baseline for v2.0/v2.1 bot dry runs and mixed LLM/bot tables.

    Fixes Catanatron's ValueFunctionPlayer trade blind spot without peeking at opponents' hands
    for trade decisions (note: underlying ValueFunctionPlayer still simulates Monopoly on game state):
      - Evaluates ACCEPT by simulating the completed swap on `game.copy()` (own hand only).
      - Enforces card-ratio guard (`max_give_ratio`) so it can't be exploited 4-for-1.
      - Refuses to trade with any partner at `>= leader_vp_block` (default 8) visible VP,
        and stops proposing/countering once at `>= leader_vp_block` visible VP.
      - Proposes 1:1 (or 2:1 when holding >= 6 cards) offers whose heuristic delta exceeds
        `propose_margin` (default 15.0).
      - Optionally counter-offers (v2.1) using `counter_margin` (default 12.0), asking only for
        resources the offerer publicly just offered in `offer.give`.
    """

    def __init__(
        self,
        value_fn: str = "base",
        accept_margin: float = BOT_ACCEPT_MARGIN_DEFAULT,
        propose_margin: float = BOT_PROPOSE_MARGIN_DEFAULT,
        counter_margin: float = BOT_COUNTER_MARGIN_DEFAULT,
        max_give_ratio: float = 2.0,
        leader_vp_block: int = 8,
        propose_trades: bool = True,
        allow_counters: bool = True,
    ) -> None:
        self.value_fn_name = value_fn
        self.accept_margin = accept_margin
        self.propose_margin = propose_margin
        self.counter_margin = counter_margin
        self.max_give_ratio = max_give_ratio
        self.leader_vp_block = leader_vp_block
        self.propose_trades = propose_trades
        self.allow_counters = allow_counters
        self._vf = get_value_fn("contender_fn" if value_fn == "contender" else "base_fn", None)

    def _partner_visible_vp(self, game: Game, color: Color) -> int:
        k = player_key(game.state, color)
        return int(game.state.player_state[f"{k}_VICTORY_POINTS"])

    def _eval_swap_delta(
        self,
        game: Game,
        me: Color,
        give_me: Sequence[int],
        get_me: Sequence[int],
    ) -> float:
        """Compute heuristic value delta of applying `(give_me -> get_me)` to `me`'s hand ONLY.

        Does NOT inspect or modify any opponent's private hand.
        """
        before = float(self._vf(game, me))
        sim = game.copy()
        k = player_key(sim.state, me)
        for i, res in enumerate(RESOURCES):
            sim.state.player_state[f"{k}_{res}_IN_HAND"] += get_me[i] - give_me[i]
        after = float(self._vf(sim, me))
        return after - before

    def decide_trade_response(self, game: Game, responder: Color, offer: TradeOffer) -> str:
        """Return 'accept' or 'reject' for `responder` facing `offer`."""
        if not responder_can_afford(game, responder, offer.ask):
            return "reject"
        if self._partner_visible_vp(game, offer.offerer) >= self.leader_vp_block:
            return "reject"
        give_cnt = sum(offer.ask)
        get_cnt = sum(offer.give)
        if give_cnt > get_cnt * self.max_give_ratio:
            return "reject"
        delta = self._eval_swap_delta(game, responder, give_me=offer.ask, get_me=offer.give)
        return "accept" if delta >= self.accept_margin else "reject"

    def decide_trade_response_with_counter(
        self,
        game: Game,
        responder: Color,
        offer: TradeOffer,
        allow_counter: bool = False,
        max_cards_per_side: int = MAX_CARDS_PER_SIDE_DEFAULT,
        prior_counters: Optional[set[Tuple[int, ...]]] = None,
    ) -> Tuple[str, Optional[Tuple[int, int, int, int, int]], Optional[Tuple[int, int, int, int, int]]]:
        """Return `(decision, counter_give, counter_ask)` for v2.1 responders.

        Only asks for 1 card of a resource the offerer publicly offered in `offer.give`
        (zero peeking at offerer's private hand).
        """
        if self.decide_trade_response(game, responder, offer) == "accept":
            return ("accept", None, None)
        if not allow_counter or not self.allow_counters:
            return ("reject", None, None)
        if self._partner_visible_vp(game, offer.offerer) >= self.leader_vp_block:
            return ("reject", None, None)
        if self._partner_visible_vp(game, responder) >= self.leader_vp_block:
            return ("reject", None, None)

        hand = get_player_freqdeck(game.state, responder)
        offered_idxs = [i for i in range(5) if offer.give[i] > 0]
        if not offered_idxs:
            return ("reject", None, None)

        best_pair: Optional[Tuple[Tuple[int, int, int, int, int], Tuple[int, int, int, int, int]]] = None
        best_delta = self.counter_margin
        for a_idx in offered_idxs:
            c_ask = tuple(1 if i == a_idx else 0 for i in range(5))
            for g_idx in range(5):
                if g_idx == a_idx or hand[g_idx] <= 0:
                    continue
                c_give = tuple(1 if i == g_idx else 0 for i in range(5))
                ok, _ = validate_counter_offer(
                    game,
                    offer,
                    responder,
                    c_give,
                    c_ask,
                    max_cards_per_side=max_cards_per_side,
                    prior_counters_since_hand_change=prior_counters,
                )
                if not ok:
                    continue
                delta = self._eval_swap_delta(game, responder, give_me=c_give, get_me=c_ask)
                if delta > best_delta:
                    best_delta = delta
                    best_pair = (c_give, c_ask)

        if best_pair is not None:
            return ("counter", best_pair[0], best_pair[1])
        return ("reject", None, None)

    def decide_trade_confirm(
        self,
        game: Game,
        offerer: Color,
        offer: TradeOffer,
        acceptors: Sequence[Color],
    ) -> Optional[Color]:
        """Choose which accepting opponent to confirm with (prefers lowest visible VP), or None."""
        eligible = [
            c for c in acceptors if self._partner_visible_vp(game, c) < self.leader_vp_block
        ]
        if not eligible:
            return None
        delta = self._eval_swap_delta(game, offerer, give_me=offer.give, get_me=offer.ask)
        if delta < self.accept_margin * 0.5:
            return None
        eligible.sort(key=lambda c: (self._partner_visible_vp(game, c), c.value))
        return eligible[0]

    def decide_trade_confirm_with_counters(
        self,
        game: Game,
        offerer: Color,
        offer: TradeOffer,
        acceptors: Sequence[Color],
        affordable_counters: Sequence[TradeResponse],
    ) -> Tuple[str, Optional[Color]]:
        """Choose between best original acceptor, best affordable counter, or cancel.

        Returns `('original', partner) | ('counter', partner) | ('cancel', None)`.
        """
        best_choice: Tuple[str, Optional[Color]] = ("cancel", None)
        best_key: Tuple[float, int, str] = (self.accept_margin * 0.5 - 1e-9, -999, "")

        # 1. Original offer acceptors
        orig_partner = self.decide_trade_confirm(game, offerer, offer, acceptors)
        if orig_partner is not None:
            orig_delta = self._eval_swap_delta(game, offerer, give_me=offer.give, get_me=offer.ask)
            cand_key = (orig_delta, -self._partner_visible_vp(game, orig_partner), orig_partner.value)
            if cand_key > best_key:
                best_key = cand_key
                best_choice = ("original", orig_partner)

        # 2. Affordable counter-offers (offerer gives counter_ask and receives counter_give)
        for resp in affordable_counters:
            if resp.counter_give is None or resp.counter_ask is None:
                continue
            if self._partner_visible_vp(game, resp.responder) >= self.leader_vp_block:
                continue
            give_cnt = sum(resp.counter_ask)
            get_cnt = sum(resp.counter_give)
            if give_cnt > get_cnt * self.max_give_ratio:
                continue
            delta = self._eval_swap_delta(game, offerer, give_me=resp.counter_ask, get_me=resp.counter_give)
            if delta < self.accept_margin * 0.5:
                continue
            cand_key = (delta, -self._partner_visible_vp(game, resp.responder), resp.responder.value)
            if cand_key > best_key:
                best_key = cand_key
                best_choice = ("counter", resp.responder)

        return best_choice

    def maybe_propose_trade(
        self,
        game: Game,
        color: Color,
        offers_this_turn: int,
        prior_offers: set[Tuple[int, ...]],
        max_offers_per_turn: int = MAX_OFFERS_PER_TURN_DEFAULT,
        max_cards_per_side: int = MAX_CARDS_PER_SIDE_DEFAULT,
    ) -> Optional[TradeOffer]:
        """Consider 1:1 (and 2:1 if holding >=6 cards) offers whose own heuristic delta > propose_margin.

        Strictly uses only own hand + public opponent card counts (never reads opponent hands).
        """
        if not self.propose_trades:
            return None
        if not can_offer_domestic_trade(game, offers_this_turn, max_offers_per_turn):
            return None
        if self._partner_visible_vp(game, color) >= self.leader_vp_block:
            return None

        hand = get_player_freqdeck(game.state, color)
        best_offer: Optional[TradeOffer] = None
        best_delta = self.propose_margin

        for g_idx in range(5):
            if hand[g_idx] <= 0:
                continue
            for a_idx in range(5):
                if a_idx == g_idx:
                    continue
                give = tuple(1 if i == g_idx else 0 for i in range(5))
                ask = tuple(1 if i == a_idx else 0 for i in range(5))
                ok, _ = validate_trade_offer(
                    game,
                    color,
                    give,
                    ask,
                    offers_this_turn=offers_this_turn,
                    max_offers_per_turn=max_offers_per_turn,
                    max_cards_per_side=max_cards_per_side,
                    prior_offers_since_hand_change=prior_offers,
                )
                if not ok:
                    continue
                delta = self._eval_swap_delta(game, color, give_me=give, get_me=ask)
                if delta > best_delta:
                    best_delta = delta
                    best_offer = TradeOffer(offerer=color, give=give, ask=ask)

        if best_offer is None and sum(hand) >= 6 and max_cards_per_side >= 2:
            for g_idx in range(5):
                if hand[g_idx] < 2:
                    continue
                for a_idx in range(5):
                    if a_idx == g_idx:
                        continue
                    give = tuple(2 if i == g_idx else 0 for i in range(5))
                    ask = tuple(1 if i == a_idx else 0 for i in range(5))
                    ok, _ = validate_trade_offer(
                        game,
                        color,
                        give,
                        ask,
                        offers_this_turn=offers_this_turn,
                        max_offers_per_turn=max_offers_per_turn,
                        max_cards_per_side=max_cards_per_side,
                        prior_offers_since_hand_change=prior_offers,
                    )
                    if not ok:
                        continue
                    delta = self._eval_swap_delta(game, color, give_me=give, get_me=ask)
                    if delta > best_delta + 1.0:
                        best_delta = delta
                        best_offer = TradeOffer(offerer=color, give=give, ask=ask)

        return best_offer

    def decide_batched_discard(
        self,
        game: Game,
        color: Color,
        discard_count: int,
    ) -> Tuple[int, int, int, int, int]:
        """Greedily pick `discard_count` cards minimizing heuristic value loss."""
        sim = game.copy()
        k = player_key(sim.state, color)
        discarded = [0, 0, 0, 0, 0]
        for _ in range(discard_count):
            best_res = None
            best_val = float("-inf")
            for i, res in enumerate(RESOURCES):
                if sim.state.player_state[f"{k}_{res}_IN_HAND"] <= 0:
                    continue
                sim.state.player_state[f"{k}_{res}_IN_HAND"] -= 1
                v = float(self._vf(sim, color))
                sim.state.player_state[f"{k}_{res}_IN_HAND"] += 1
                if v > best_val:
                    best_val = v
                    best_res = i
            if best_res is None:
                raise RuntimeError(f"Cannot discard {discard_count} cards from empty hand")
            sim.state.player_state[f"{k}_{RESOURCES[best_res]}_IN_HAND"] -= 1
            discarded[best_res] += 1
        return (discarded[0], discarded[1], discarded[2], discarded[3], discarded[4])


def random_valid_trade_offer(
    game: Game,
    color: Color,
    rng: random.Random,
    offers_this_turn: int,
    prior_offers: set[Tuple[int, ...]],
    max_offers_per_turn: int = MAX_OFFERS_PER_TURN_DEFAULT,
    max_cards_per_side: int = MAX_CARDS_PER_SIDE_DEFAULT,
) -> Optional[TradeOffer]:
    """Generate a random legal domestic trade offer (for stress-testing invariants)."""
    if not can_offer_domestic_trade(game, offers_this_turn, max_offers_per_turn):
        return None
    hand = get_player_freqdeck(game.state, color)
    held_idxs = [i for i in range(5) if hand[i] > 0]
    if not held_idxs:
        return None
    max_opp = max(
        (player_num_resource_cards(game.state, c) for c in game.state.colors if c != color),
        default=0,
    )
    if max_opp <= 0:
        return None

    for _ in range(20):
        g_idx = rng.choice(held_idxs)
        other_idxs = [i for i in range(5) if i != g_idx]
        a_idx = rng.choice(other_idxs)
        g_qty = rng.randint(1, min(hand[g_idx], max_cards_per_side))
        a_qty = rng.randint(1, min(max_opp, max_cards_per_side))
        give = tuple(g_qty if i == g_idx else 0 for i in range(5))
        ask = tuple(a_qty if i == a_idx else 0 for i in range(5))
        ok, _ = validate_trade_offer(
            game,
            color,
            give,
            ask,
            offers_this_turn=offers_this_turn,
            max_offers_per_turn=max_offers_per_turn,
            max_cards_per_side=max_cards_per_side,
            prior_offers_since_hand_change=prior_offers,
        )
        if ok:
            return TradeOffer(offerer=color, give=give, ask=ask)
    return None


def random_valid_counter_offer(
    game: Game,
    offer: TradeOffer,
    responder: Color,
    rng: random.Random,
    prior_counters: set[Tuple[int, ...]],
    max_cards_per_side: int = MAX_CARDS_PER_SIDE_DEFAULT,
) -> Optional[Tuple[Tuple[int, int, int, int, int], Tuple[int, int, int, int, int]]]:
    """Generate a random legal counter-offer from `responder` (for stress-testing invariants)."""
    hand = get_player_freqdeck(game.state, responder)
    held_idxs = [i for i in range(5) if hand[i] > 0]
    offerer_cards = player_num_resource_cards(game.state, offer.offerer)
    if not held_idxs or offerer_cards <= 0:
        return None

    for _ in range(20):
        g_idx = rng.choice(held_idxs)
        other_idxs = [i for i in range(5) if i != g_idx]
        a_idx = rng.choice(other_idxs)
        g_qty = rng.randint(1, min(hand[g_idx], max_cards_per_side))
        a_qty = rng.randint(1, min(offerer_cards, max_cards_per_side))
        c_give = tuple(g_qty if i == g_idx else 0 for i in range(5))
        c_ask = tuple(a_qty if i == a_idx else 0 for i in range(5))
        ok, _ = validate_counter_offer(
            game,
            offer,
            responder,
            c_give,
            c_ask,
            max_cards_per_side=max_cards_per_side,
            prior_counters_since_hand_change=prior_counters,
        )
        if ok:
            return (c_give, c_ask)
    return None
