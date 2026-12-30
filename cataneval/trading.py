"""External domestic trading engine, strict validation, and trade-aware bot for CatanEval v2.

Bypasses Catanatron 3.3.0's buggy OFFER_TRADE / ACCEPT_TRADE / REJECT_TRADE state machine
(which asks offerers in seats 1-3 to decide their own trades and fails to validate hands).
Negotiation runs cleanly in `TradeSession`; only accepted swaps commit to Catanatron via
`CONFIRM_TRADE` with `validate_action=False` after strict pre-commit verification.
"""

from __future__ import annotations

import random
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


@dataclass(frozen=True)
class TradeOffer:
    """Validated 4-player domestic trade offer (offerer gives `give`, asks `ask`)."""

    offerer: Color
    give: Tuple[int, int, int, int, int]  # (WOOD, BRICK, SHEEP, WHEAT, ORE)
    ask: Tuple[int, int, int, int, int]
    message: str = ""  # reserved for v2.1 table talk (empty in v2.0 offer-only)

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
    """One opponent's response to a TradeOffer (schema reserves 'counter' for v2.1)."""

    responder: Color
    decision: str  # "accept" | "reject" | "counter" (v2.1)
    auto_rejected: bool = False  # True if silently rejected because responder couldn't afford ask
    message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "responder": self.responder.value,
            "decision": self.decision,
            "auto_rejected": self.auto_rejected,
            "message": self.message,
        }


@dataclass
class TradeRecord:
    """Complete public ledger entry for one domestic negotiation round."""

    turn: int
    offer: TradeOffer
    responses: List[TradeResponse] = field(default_factory=list)
    partner: Optional[Color] = None  # None if rejected by all or cancelled by offerer
    status: str = "pending"  # "completed" | "rejected_all" | "cancelled"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "turn": self.turn,
            "offer": self.offer.to_dict(),
            "responses": [r.to_dict() for r in self.responses],
            "partner": self.partner.value if self.partner is not None else None,
            "status": self.status,
        }

    def public_summary(self) -> str:
        """Public-only summary line (never reveals auto_rejected vs voluntary reject)."""
        offer_txt = self.offer.describe()
        if self.status == "completed" and self.partner is not None:
            return f"T{self.turn}: {offer_txt} -> ACCEPTED & CONFIRMED with {self.partner.value}"
        acc = [r.responder.value for r in self.responses if r.decision == "accept"]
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
    # At least one opponent must hold >= 1 card (public count).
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

    # Only check public total card counts of opponents (never which resources they hold!).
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


def responder_can_afford(game: Game, responder: Color, ask: Sequence[int]) -> bool:
    """Return True if `responder` holds all cards in `ask`."""
    return player_resource_freqdeck_contains(game.state, responder, list(ask))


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
    """Trade-aware heuristic baseline for v2 bot dry runs and mixed LLM/bot tables.

    Fixes Catanatron's ValueFunctionPlayer trade blind spot without peeking at opponents' hands
    for trade decisions (note: underlying ValueFunctionPlayer still simulates Monopoly on game state):
      - Evaluates ACCEPT by simulating the completed swap on `game.copy()` (own hand only).
      - Enforces card-ratio guard (`max_give_ratio`) so it can't be exploited 4-for-1.
      - Refuses to trade with any partner at `>= leader_vp_block` (default 8) visible VP,
        and stops proposing once it reaches `>= leader_vp_block` visible VP itself.
      - Proposes 1:1 (or 2:1 when holding >= 6 cards) offers whose heuristic value delta
        exceeds `propose_margin` (default 15.0, keeping offer volume realistic for LLM tables).
    """

    def __init__(
        self,
        value_fn: str = "base",
        accept_margin: float = BOT_ACCEPT_MARGIN_DEFAULT,
        propose_margin: float = BOT_PROPOSE_MARGIN_DEFAULT,
        max_give_ratio: float = 2.0,
        leader_vp_block: int = 8,
        propose_trades: bool = True,
    ) -> None:
        self.value_fn_name = value_fn
        self.accept_margin = accept_margin
        self.propose_margin = propose_margin
        self.max_give_ratio = max_give_ratio
        self.leader_vp_block = leader_vp_block
        self.propose_trades = propose_trades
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
        # Responder gives `offer.ask` and receives `offer.give`.
        give_cnt = sum(offer.ask)
        get_cnt = sum(offer.give)
        if give_cnt > get_cnt * self.max_give_ratio:
            return "reject"
        delta = self._eval_swap_delta(game, responder, give_me=offer.ask, get_me=offer.give)
        return "accept" if delta >= self.accept_margin else "reject"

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
        # Prefer trading with the opponent with the fewest visible VPs (anti-kingmaking).
        eligible.sort(key=lambda c: (self._partner_visible_vp(game, c), c.value))
        return eligible[0]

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
        # Avoid proposing spam when already at leader_vp_block (other bots refuse anyway).
        if self._partner_visible_vp(game, color) >= self.leader_vp_block:
            return None

        hand = get_player_freqdeck(game.state, color)
        best_offer: Optional[TradeOffer] = None
        best_delta = self.propose_margin

        # Check 1:1 offers across resources we hold vs resources we want.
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

        # If holding >= 6 cards, cap >= 2, and no strong 1:1 found, consider giving 2 excess for 1 needed.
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
