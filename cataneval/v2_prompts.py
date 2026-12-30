"""Strict single-JSON-object prompt builders and parsers for CatanEval v2 (with domestic trading)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, Optional, Sequence, Tuple

from catanatron.models.enums import RESOURCES
from catanatron.models.player import Color

from .trading import (
    MAX_CARDS_PER_SIDE_DEFAULT,
    MAX_OFFERS_PER_TURN_DEFAULT,
    TradeOffer,
    counts_dict_to_tuple,
    format_resource_counts,
)

V2_PROMPT_VERSION = "2.1"

V2_SYSTEM_PROMPT_TRADING = """You are an expert 4-player Settlers of Catan player competing to reach 10 Victory Points first.
Standard 4-player Catan rules apply, including domestic player-to-player trading on your turn after rolling (house rules: up to {max_offers} trade offer(s) per turn, up to {max_cards} card(s) per side, no giving/asking the same resource).
Build costs: Road = 1 WOOD + 1 BRICK | Settlement = 1 WOOD + 1 BRICK + 1 SHEEP + 1 WHEAT | City = 2 WHEAT + 3 ORE | Dev Card = 1 SHEEP + 1 WHEAT + 1 ORE.
Bonuses: Longest Road (5+ continuous roads = +2 VP), Largest Army (3+ played knights = +2 VP).

Think briefly about the board, VP race, and resource needs, then end your reply with ONE valid JSON object on the final line (inside a ```json block or standalone) matching the exact schema requested by the user prompt. Do not output any text after the JSON object."""

V2_SYSTEM_PROMPT_NO_TRADING = """You are an expert 4-player Settlers of Catan player competing to reach 10 Victory Points first.
Standard 4-player Catan rules apply, except domestic player-to-player trading is DISABLED in this match (maritime/bank trades still work normally).
Build costs: Road = 1 WOOD + 1 BRICK | Settlement = 1 WOOD + 1 BRICK + 1 SHEEP + 1 WHEAT | City = 2 WHEAT + 3 ORE | Dev Card = 1 SHEEP + 1 WHEAT + 1 ORE.
Bonuses: Longest Road (5+ continuous roads = +2 VP), Largest Army (3+ played knights = +2 VP).

Think briefly about the board, VP race, and resource needs, then end your reply with ONE valid JSON object on the final line (inside a ```json block or standalone) matching the exact schema requested by the user prompt. Do not output any text after the JSON object."""


def build_v2_system_prompt(
    enable_trading: bool = True,
    max_offers: int = MAX_OFFERS_PER_TURN_DEFAULT,
    max_cards: int = MAX_CARDS_PER_SIDE_DEFAULT,
) -> str:
    if not enable_trading:
        return V2_SYSTEM_PROMPT_NO_TRADING
    return V2_SYSTEM_PROMPT_TRADING.format(max_offers=max_offers, max_cards=max_cards)


def build_turn_user_prompt(
    position_text: str,
    num_moves: int,
    can_trade: bool,
    offers_left: int,
    max_cards: int = MAX_CARDS_PER_SIDE_DEFAULT,
    retry_error: Optional[str] = None,
) -> str:
    parts = [position_text.strip(), ""]
    if can_trade:
        parts.append(
            f"You may EITHER choose a legal move (1 to {num_moves}) OR propose a domestic trade "
            f"({offers_left} offer(s) remaining this turn; 1 to {max_cards} card(s) per side, resources: {', '.join(RESOURCES)})."
        )
        parts.append("Respond with ONE final JSON object:")
        parts.append('  To pick a legal move: {"action": "move", "move": <integer 1..' + str(num_moves) + ">}")
        parts.append('  To offer a trade:     {"action": "trade", "give": {"WOOD": 1}, "ask": {"ORE": 1}}')
    else:
        parts.append(f"Choose the single strongest legal move (1 to {num_moves}).")
        parts.append("Respond with ONE final JSON object:")
        parts.append('  {"action": "move", "move": <integer 1..' + str(num_moves) + ">}")
    if retry_error:
        parts.append("")
        parts.append(f"PREVIOUS RESPONSE INVALID: {retry_error}. Please fix and output ONE valid JSON object.")
    return "\n".join(parts)


def build_trade_response_prompt(
    position_text: str,
    offer: TradeOffer,
    responder: Color,
    retry_error: Optional[str] = None,
) -> str:
    parts = [
        position_text.strip(),
        "",
        "=== DOMESTIC TRADE OFFER TO YOU ===",
        f"{offer.offerer.value} proposes a trade to the table:",
        f"  You RECEIVE: {format_resource_counts(offer.give)}",
        f"  You GIVE:    {format_resource_counts(offer.ask)}",
        f"Decide as {responder.value} whether to accept or reject this trade.",
        'Respond with ONE final JSON object (use the word "accept" or "reject"):',
        '  {"action": "accept"}  OR  {"action": "reject"}',
    ]
    if retry_error:
        parts.append("")
        parts.append(f"PREVIOUS RESPONSE INVALID: {retry_error}. Output ONE valid JSON object.")
    return "\n".join(parts)


def build_trade_confirm_prompt(
    position_text: str,
    offer: TradeOffer,
    acceptors: Sequence[Color],
    retry_error: Optional[str] = None,
) -> str:
    acc_names = [c.value for c in acceptors]
    parts = [
        position_text.strip(),
        "",
        "=== CONFIRM DOMESTIC TRADE ===",
        f"Your offer ({offer.describe()}) was ACCEPTED by: {', '.join(acc_names)}.",
        "Choose one accepting player to complete the swap with, or cancel the trade.",
        "Respond with ONE final JSON object:",
        f'  To confirm: {{"action": "confirm", "partner": "<one of: {", ".join(acc_names)}>"}}',
        '  To cancel:  {"action": "cancel"}',
    ]
    if retry_error:
        parts.append("")
        parts.append(f"PREVIOUS RESPONSE INVALID: {retry_error}. Output ONE valid JSON object.")
    return "\n".join(parts)


def build_batched_discard_prompt(
    position_text: str,
    discard_count: int,
    retry_error: Optional[str] = None,
) -> str:
    parts = [
        position_text.strip(),
        "",
        "=== BATCHED DISCARD (ROLLED 7) ===",
        f"You must discard EXACTLY {discard_count} resource card(s) from your hand in total.",
        f"Valid resource names: {', '.join(RESOURCES)}.",
        "Respond with ONE final JSON object specifying how many of each resource to discard:",
        '  {"action": "discard", "cards": {"WOOD": 2, "SHEEP": 1}}',
    ]
    if retry_error:
        parts.append("")
        parts.append(f"PREVIOUS RESPONSE INVALID: {retry_error}. Output ONE valid JSON object.")
    return "\n".join(parts)


def extract_final_json_object(text: str) -> Optional[Dict[str, Any]]:
    """Extract the last top-level valid JSON dict by character position (fenced or raw).

    Never prioritizes an earlier fenced block over a later raw JSON object.
    """
    if not text or not text.strip():
        return None

    decoder = json.JSONDecoder()
    last_dict: Optional[Dict[str, Any]] = None
    idx = 0
    n = len(text)
    while idx < n:
        brace = text.find("{", idx)
        if brace == -1:
            break
        try:
            obj, end = decoder.raw_decode(text, brace)
            if isinstance(obj, dict):
                last_dict = obj
            idx = end
        except json.JSONDecodeError:
            idx = brace + 1
    return last_dict


@dataclass(frozen=True)
class V2ParsedAction:
    kind: str  # "move" | "trade" | "accept" | "reject" | "confirm" | "cancel" | "discard" | "invalid"
    move_number: Optional[int] = None
    give: Optional[Tuple[int, int, int, int, int]] = None
    ask: Optional[Tuple[int, int, int, int, int]] = None
    partner: Optional[str] = None
    discard_cards: Optional[Tuple[int, int, int, int, int]] = None
    error: str = ""


def parse_turn_action(text: str, num_moves: int, allow_trade: bool) -> V2ParsedAction:
    obj = extract_final_json_object(text)
    if obj is None:
        return V2ParsedAction(kind="invalid", error="No valid JSON object found")
    action = str(obj.get("action", "")).strip().lower()
    if action == "move":
        mv = obj.get("move")
        if isinstance(mv, bool) or not isinstance(mv, int):
            return V2ParsedAction(kind="invalid", error="'move' must be an integer")
        if not (1 <= mv <= num_moves):
            return V2ParsedAction(kind="invalid", error=f"move {mv} out of range 1..{num_moves}")
        return V2ParsedAction(kind="move", move_number=mv)
    if action == "trade":
        if not allow_trade:
            return V2ParsedAction(kind="invalid", error="Domestic trading is not allowed right now")
        try:
            give = counts_dict_to_tuple(obj.get("give", {}))
            ask = counts_dict_to_tuple(obj.get("ask", {}))
        except ValueError as e:
            return V2ParsedAction(kind="invalid", error=str(e))
        return V2ParsedAction(kind="trade", give=give, ask=ask)
    return V2ParsedAction(kind="invalid", error=f"Unexpected action {action!r}")


def parse_trade_response_action(text: str) -> V2ParsedAction:
    obj = extract_final_json_object(text)
    if obj is None:
        return V2ParsedAction(kind="invalid", error="No valid JSON object found")
    action = str(obj.get("action", "")).strip().lower()
    if action in ("accept", "reject"):
        return V2ParsedAction(kind=action)
    if action == "counter":
        # Reserved in schema for v2.1; treat as invalid in v2.0.
        return V2ParsedAction(
            kind="invalid",
            error="Counter-offers are disabled in v2.0; choose accept or reject",
        )
    return V2ParsedAction(kind="invalid", error=f"Expected 'accept' or 'reject', got {action!r}")


def parse_trade_confirm_action(text: str, acceptors: Sequence[Color]) -> V2ParsedAction:
    obj = extract_final_json_object(text)
    if obj is None:
        return V2ParsedAction(kind="invalid", error="No valid JSON object found")
    action = str(obj.get("action", "")).strip().lower()
    if action == "cancel":
        return V2ParsedAction(kind="cancel")
    if action == "confirm":
        partner = str(obj.get("partner", "")).strip().upper()
        valid_names = {c.value for c in acceptors}
        if partner not in valid_names:
            return V2ParsedAction(
                kind="invalid",
                error=f"Partner {partner!r} did not accept; valid: {sorted(valid_names)}",
            )
        return V2ParsedAction(kind="confirm", partner=partner)
    return V2ParsedAction(kind="invalid", error=f"Expected 'confirm' or 'cancel', got {action!r}")


def parse_batched_discard_action(text: str, discard_count: int) -> V2ParsedAction:
    obj = extract_final_json_object(text)
    if obj is None:
        return V2ParsedAction(kind="invalid", error="No valid JSON object found")
    action = str(obj.get("action", "")).strip().lower()
    if action != "discard":
        return V2ParsedAction(kind="invalid", error=f"Expected action 'discard', got {action!r}")
    try:
        cards = counts_dict_to_tuple(obj.get("cards", {}))
    except ValueError as e:
        return V2ParsedAction(kind="invalid", error=str(e))
    if sum(cards) != discard_count:
        return V2ParsedAction(
            kind="invalid",
            error=f"Must discard exactly {discard_count} card(s), got {sum(cards)}",
        )
    return V2ParsedAction(kind="discard", discard_cards=cards)
