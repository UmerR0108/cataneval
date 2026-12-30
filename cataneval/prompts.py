"""Prompt templates and move-number parser for CatanEval v1."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

SYSTEM_PROMPT = """You are an expert 4-player Settlers of Catan player competing to reach 10 Victory Points first.
No player-to-player trading is allowed in this evaluation; only bank/port maritime trades and normal Catan rules apply.
You will be given the full public board state, your private hand/dev cards, and a numbered list of legal moves.

Think briefly about the position (production, VP race, robber threat, port leverage, card efficiency), then output your final chosen move on the last line in this exact format:
MOVE: <number>

Only choose a single integer from the numbered LEGAL MOVES list."""

USER_PROMPT_TEMPLATE = """{position_text}

Choose the single strongest legal move (1 to {num_moves}). End your reply with:
MOVE: <number>"""

_EXACT_MOVE_RE = re.compile(r"(?im)^\s*(?:\*\*)?MOVE\s*:\s*#?(\d+)(?:\*\*)?\s*$")
_INLINE_MOVE_RE = re.compile(r"(?i)\bMOVE\s*[:=]\s*#?(\d+)\b")
_LAST_INT_RE = re.compile(r"\b(\d+)\b")


@dataclass(frozen=True)
class ParseResult:
    move_number: Optional[int]  # 1-based index into legal moves, or None if invalid
    status: str  # "exact", "inline", "fallback", "out_of_range", "invalid"
    raw_match: Optional[str] = None


def build_messages(position_text: str, num_moves: int) -> tuple[str, str]:
    """Return (system_prompt, user_prompt) for one exam position."""
    user = USER_PROMPT_TEMPLATE.format(
        position_text=position_text.strip(),
        num_moves=num_moves,
    )
    return SYSTEM_PROMPT, user


def parse_move_response(text: str, num_moves: int) -> ParseResult:
    """Extract a 1-based move number in [1, num_moves] from an LLM response."""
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

    # Fallback: check the final non-empty line for a standalone move number.
    non_empty = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if non_empty:
        tail_nums = _LAST_INT_RE.findall(non_empty[-1])
        if tail_nums:
            raw = tail_nums[-1]
            val = int(raw)
            if 1 <= val <= num_moves:
                return ParseResult(move_number=val, status="fallback", raw_match=raw)
            return ParseResult(move_number=None, status="out_of_range", raw_match=raw)

    return ParseResult(move_number=None, status="invalid")
