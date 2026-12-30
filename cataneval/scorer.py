"""Paired Common Random Numbers (CRN) playout scorer for CatanEval v1."""

from __future__ import annotations

import hashlib
import math
import os
import random
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from catanatron.game import TURNS_LIMIT, Game
from catanatron.models.enums import Action, ActionRecord, ActionType
from catanatron.models.player import Color
from catanatron.players import ValueFunctionPlayer

from .render import format_action
from .replay import (
    GameSnapshot,
    canonical_sort_actions,
    replay_snapshot,
    serialize_action,
)

DEFAULT_DICE_LIST_LENGTH = 400


def derive_seed(*parts: Any) -> int:
    """Deterministic 64-bit seed independent of PYTHONHASHSEED and process."""
    h = hashlib.blake2b(digest_size=8)
    for part in parts:
        h.update(str(part).encode("utf-8"))
        h.update(b"|")
    return int.from_bytes(h.digest(), "big")


def generate_dice_stream(
    seed: int,
    length: int = DEFAULT_DICE_LIST_LENGTH,
) -> Tuple[Tuple[int, int], ...]:
    """Pre-generate a deterministic sequence of 2d6 rolls."""
    rng = random.Random(seed)
    return tuple((rng.randint(1, 6), rng.randint(1, 6)) for _ in range(length))


@dataclass(frozen=True)
class PairedRolloutSpec:
    """Shared stochastic schedule for one paired rollout across all candidate moves."""

    rollout_index: int
    dice_list: Tuple[Tuple[int, int], ...]
    extra_dice_seed: int
    deck_seed: int
    sim_seed: int


def make_paired_rollout_specs(
    base_seed: int,
    num_playouts: int,
    dice_length: int = DEFAULT_DICE_LIST_LENGTH,
) -> List[PairedRolloutSpec]:
    specs: List[PairedRolloutSpec] = []
    for r in range(num_playouts):
        specs.append(
            PairedRolloutSpec(
                rollout_index=r,
                dice_list=generate_dice_stream(derive_seed(base_seed, "dice", r), dice_length),
                extra_dice_seed=derive_seed(base_seed, "extra_dice", r),
                deck_seed=derive_seed(base_seed, "deck", r),
                sim_seed=derive_seed(base_seed, "sim", r),
            )
        )
    return specs


def run_single_playout(
    game: Game,
    move: Action,
    spec: PairedRolloutSpec,
    active_color: Color,
    rollout_value_fn: str = "base",
    reshuffle_dev_deck: bool = True,
) -> Tuple[int, bool]:
    """Execute one candidate move and play out to completion using paired dice & deck.

    Returns (won: 0 or 1, truncated: bool).
    """
    sim = game.copy()
    sim_rng = random.Random(spec.sim_seed)
    sim.random = sim_rng
    sim.state.random = sim_rng

    params = ValueFunctionPlayer.Params(value_fn=rollout_value_fn)
    sim.state.players = [ValueFunctionPlayer(c, params=params) for c in sim.state.colors]

    if reshuffle_dev_deck and len(sim.state.development_listdeck) > 1:
        deck_rng = random.Random(spec.deck_seed)
        deck_rng.shuffle(sim.state.development_listdeck)

    dice_idx = 0
    dice_list = spec.dice_list
    extra_rng: Optional[random.Random] = None

    def next_dice() -> Tuple[int, int]:
        nonlocal dice_idx, extra_rng
        if dice_idx < len(dice_list):
            d = dice_list[dice_idx]
            dice_idx += 1
            return d
        if extra_rng is None:
            extra_rng = random.Random(spec.extra_dice_seed)
        return (extra_rng.randint(1, 6), extra_rng.randint(1, 6))

    if move.action_type == ActionType.ROLL:
        d = next_dice()
        sim.execute(move, action_record=ActionRecord(action=move, result=d))
    else:
        sim.execute(move)

    while sim.winning_color() is None and sim.state.num_turns < TURNS_LIMIT:
        player = sim.state.current_player()
        action = player.decide(sim, sim.playable_actions)
        if action.action_type == ActionType.ROLL:
            d = next_dice()
            sim.execute(action, action_record=ActionRecord(action=action, result=d))
        else:
            sim.execute(action)

    winner = sim.winning_color()
    if winner is None:
        return (0, True)
    return (1 if winner == active_color else 0, False)


def _score_move_worker(args: Tuple[Any, ...]) -> Tuple[int, List[int], int]:
    """Worker entrypoint for scoring a single candidate move across all paired specs."""
    snapshot_dict, move_index, base_seed, num_playouts, rollout_value_fn, reshuffle_dev_deck = args
    snapshot = GameSnapshot.from_dict(snapshot_dict)
    game = replay_snapshot(snapshot)
    actions = canonical_sort_actions(game.playable_actions)
    move = actions[move_index]
    active_color = game.state.current_color()
    specs = make_paired_rollout_specs(base_seed, num_playouts)

    outcomes: List[int] = []
    truncated = 0
    for spec in specs:
        won, is_trunc = run_single_playout(
            game=game,
            move=move,
            spec=spec,
            active_color=active_color,
            rollout_value_fn=rollout_value_fn,
            reshuffle_dev_deck=reshuffle_dev_deck,
        )
        outcomes.append(won)
        if is_trunc:
            truncated += 1
    return (move_index, outcomes, truncated)


def _paired_diff_se(best_outcomes: Sequence[int], move_outcomes: Sequence[int]) -> float:
    n = len(best_outcomes)
    if n <= 1:
        return 0.0
    diffs = [b - m for b, m in zip(best_outcomes, move_outcomes)]
    mean = sum(diffs) / n
    var = sum((d - mean) ** 2 for d in diffs) / (n - 1)
    return math.sqrt(var / n)


def choose_value_fn_move_index(
    game: Game,
    actions: Sequence[Action],
    value_fn: str = "base",
    seed: int = 0,
) -> int:
    """Return the 0-based index into canonical `actions` chosen by ValueFunctionPlayer."""
    sim = game.copy()
    rng = random.Random(seed)
    sim.random = rng
    sim.state.random = rng
    active = sim.state.current_color()
    bot = ValueFunctionPlayer(active, params=ValueFunctionPlayer.Params(value_fn=value_fn))
    chosen = bot.decide(sim, list(actions))
    for i, act in enumerate(actions):
        if act == chosen:
            return i
    raise RuntimeError(f"ValueFunctionPlayer returned non-canonical action: {chosen!r}")


def score_position(
    snapshot: GameSnapshot,
    num_playouts: int = 48,
    base_seed: Optional[int] = None,
    rollout_value_fn: str = "base",
    reshuffle_dev_deck: bool = True,
    max_workers: int = 1,
) -> Dict[str, Any]:
    """Score every legal move in a GameSnapshot via paired-dice ValueFunction playouts."""
    if num_playouts < 1:
        raise ValueError("num_playouts must be >= 1")

    game = replay_snapshot(snapshot)
    actions = canonical_sort_actions(game.playable_actions)
    if not actions:
        raise ValueError("Position has no playable actions")

    active_color = game.state.current_color()
    if base_seed is None:
        base_seed = derive_seed("cataneval_v1", snapshot.seed, len(snapshot.action_records))

    outcomes_by_move: Dict[int, List[int]] = {}
    truncated_by_move: Dict[int, int] = {}

    if max_workers > 1 and len(actions) > 1:
        snap_dict = snapshot.to_dict()
        tasks = [
            (snap_dict, idx, base_seed, num_playouts, rollout_value_fn, reshuffle_dev_deck)
            for idx in range(len(actions))
        ]
        workers = min(max_workers, len(actions), os.cpu_count() or 1)
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for idx, outcomes, trunc in pool.map(_score_move_worker, tasks):
                outcomes_by_move[idx] = outcomes
                truncated_by_move[idx] = trunc
    else:
        specs = make_paired_rollout_specs(base_seed, num_playouts)
        for idx, move in enumerate(actions):
            outcomes: List[int] = []
            trunc = 0
            for spec in specs:
                won, is_trunc = run_single_playout(
                    game=game,
                    move=move,
                    spec=spec,
                    active_color=active_color,
                    rollout_value_fn=rollout_value_fn,
                    reshuffle_dev_deck=reshuffle_dev_deck,
                )
                outcomes.append(won)
                if is_trunc:
                    trunc += 1
            outcomes_by_move[idx] = outcomes
            truncated_by_move[idx] = trunc

    win_probs = [sum(outcomes_by_move[i]) / num_playouts for i in range(len(actions))]
    best_idx = max(range(len(actions)), key=lambda i: win_probs[i])
    best_wp = win_probs[best_idx]
    worst_wp = min(win_probs)
    mean_wp = sum(win_probs) / len(win_probs)

    sorted_wps = sorted(win_probs, reverse=True)
    top2_gap = (sorted_wps[0] - sorted_wps[1]) if len(sorted_wps) >= 2 else 0.0

    unique_wps = sorted(set(win_probs), reverse=True)
    rank_of_wp = {wp: r for r, wp in enumerate(unique_wps, start=1)}

    move_scores: List[Dict[str, Any]] = []
    for idx, act in enumerate(actions):
        wins = sum(outcomes_by_move[idx])
        wp = win_probs[idx]
        se = math.sqrt(wp * (1.0 - wp) / num_playouts)
        loss = best_wp - wp
        p_se = _paired_diff_se(outcomes_by_move[best_idx], outcomes_by_move[idx])
        move_scores.append(
            {
                "move_number": idx + 1,
                "action": serialize_action(act),
                "label": format_action(game, act),
                "wins": wins,
                "playouts": num_playouts,
                "truncated": truncated_by_move[idx],
                "win_prob": round(wp, 6),
                "se": round(se, 6),
                "win_prob_loss": round(loss, 6),
                "paired_diff_se": round(p_se, 6),
                "rank": rank_of_wp[wp],
            }
        )

    vf_idx = choose_value_fn_move_index(
        game, actions, value_fn=rollout_value_fn, seed=derive_seed(base_seed, "vf_baseline")
    )

    return {
        "active_color": active_color.value,
        "num_moves": len(actions),
        "num_playouts": num_playouts,
        "rollout_value_fn": rollout_value_fn,
        "reshuffle_dev_deck": reshuffle_dev_deck,
        "score_seed": base_seed,
        "best_move_number": best_idx + 1,
        "best_win_prob": round(best_wp, 6),
        "worst_win_prob": round(worst_wp, 6),
        "mean_win_prob": round(mean_wp, 6),
        "spread": round(best_wp - worst_wp, 6),
        "top2_gap": round(top2_gap, 6),
        "random_expected_loss": round(best_wp - mean_wp, 6),
        "value_fn_move_number": vf_idx + 1,
        "value_fn_loss": round(best_wp - win_probs[vf_idx], 6),
        "moves": move_scores,
    }
