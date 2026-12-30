"""Prompt templates and strict move-number parser for CatanEval v1."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

PROMPT_VERSION = "1.1"

SYSTEM_PROMPT = """You are an expert 4-player Settlers of Catan player competing to reach 10 Victory Points first.
No player-to-player trading is allowed in this evaluation; only bank/port maritime trades and normal Catan rules apply.
Build costs: Road = 1 WOOD + 1 BRICK | Settlement = 1 WOOD + 1 BRICK + 1 SHEEP + 1 WHEAT | City = 2 WHEAT + 3 ORE | Dev Card = 1 SHEEP + 1 WHEAT + 1 ORE.
Bonuses: Longest Road (5+ continuous roads = +2 VP), Largest Army (3+ played knights = +2 VP).
You will be given the full public board state, your private hand/dev cards, and a numbered list of legal moves (in shuffled order).

Reason concisely about the position, then end your response with a final line in this exact format:
MOVE: <number>

Only output a single integer from the numbered LEGAL MOVES list."""

USER_PROMPT_TEMPLATE = """{position_text}

Choose the single strongest legal move (1 to {num_moves}). End your reply with:
MOVE: <number>"""

# Strict line-level MOVE marker: allows optional markdown bold/italic/backticks and brackets around number.
_EXACT_MOVE_RE = re.compile(
    r"(?im)^\s*[*_`]*MOVE[*_`]*\s*[:=]\s*[*_`]*\s*[\[\(#]*(\d+)[\]\)*_`]*\s*$"
)
# Inline MOVE marker: e.g. "**MOVE:** 3 (Build settlement...)" or "MOVE: [3]"
_INLINE_MOVE_RE = re.compile(
    r"(?i)(?:^|[\s(>])[*_`]*MOVE[*_`]*\s*[:=]\s*[*_`]*\s*[\[\(#]*(\d+)[\]\)*_`]*\b"
)


@dataclass(frozen=True)
class ParseResult:
    move_number: Optional[int]  # 1-based index into legal moves, or None if invalid
    status: str  # "exact", "inline", "out_of_range", "invalid"
    raw_match: Optional[str] = None


def build_messages(position_text: str, num_moves: int) -> tuple[str, str]:
    """Return (system_prompt, user_prompt) for one exam position."""
    user = USER_PROMPT_TEMPLATE.format(
        position_text=position_text.strip(),
        num_moves=num_moves,
    )
    return SYSTEM_PROMPT, user


def parse_move_response(text: str, num_moves: int) -> ParseResult:
    """Strictly extract a 1-based move number in [1, num_moves] from an explicit MOVE marker.

    Never falls back to arbitrary trailing integers (e.g. node IDs or pip counts in reasoning).
    """
    if not text or not text.strip():
        return ParseResult(move_number=None, status="invalid")

    exact_matches = list(_EXACT_MOVE_RE.finditer(text))
    if exact_matches:
        raw = exact_matches[-1].group(1)
        val = int(raw)
        if 1 <= val <= num_moves:
            return ParseResult(move_number=val, status="exact", raw_match=raw)
        return ParseResult(move_number=None, status="out_of_range", raw_match=raw)

    inline_matches = list(_INLINE_MOVE_RE.finditer(text))
    if inline_matches:
        raw = inline_matches[-1].group(1)
        val = int(raw)
        if 1 <= val <= num_moves:
            return ParseResult(move_number=val, status="inline", raw_match=raw)
        return ParseResult(move_number=None, status="out_of_range", raw_match=raw)

    return ParseResult(move_number=None, status="invalid")
