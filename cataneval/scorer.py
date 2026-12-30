"""Paired Common Random Numbers (CRN) playout scorer with hidden-info redeals and cross-fit stats."""

from __future__ import annotations

import math
import os
import random
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from catanatron.game import TURNS_LIMIT, Game
from catanatron.models.enums import DEVELOPMENT_CARDS, RESOURCES, Action, ActionRecord, ActionType
from catanatron.models.player import Color
from catanatron.players import ValueFunctionPlayer
from catanatron.state_functions import player_key, player_num_dev_cards, player_num_resource_cards

from .fast_catan import install_fast_rollouts
from .render import format_action
from .replay import (
    GameSnapshot,
    derive_seed,
    replay_snapshot,
    serialize_action,
    shuffled_actions_for_position,
)

DEFAULT_DICE_LIST_LENGTH = 400
DEFAULT_CHUNK_SIZE = 16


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
    redeal_seed: int
    steal_base_seed: int
    decision_base_seed: int


def make_paired_rollout_specs(
    base_seed: int,
    num_playouts: int,
    start_index: int = 0,
    dice_length: int = DEFAULT_DICE_LIST_LENGTH,
) -> List[PairedRolloutSpec]:
    specs: List[PairedRolloutSpec] = []
    for r in range(start_index, start_index + num_playouts):
        specs.append(
            PairedRolloutSpec(
                rollout_index=r,
                dice_list=generate_dice_stream(derive_seed(base_seed, "dice", r), dice_length),
                extra_dice_seed=derive_seed(base_seed, "extra_dice", r),
                redeal_seed=derive_seed(base_seed, "redeal", r),
                steal_base_seed=derive_seed(base_seed, "steal", r),
                decision_base_seed=derive_seed(base_seed, "decision", r),
            )
        )
    return specs


def redeal_hidden_information(
    game: Game,
    active_color: Color,
    redeal_seed: int,
    max_attempts: int = 64,
) -> None:
    """Determinize hidden opponent hands, opponent unplayed dev cards, and dev deck.

    Preserves all public information:
      - active player's exact resource hand and dev cards
      - every opponent's exact resource card count and unplayed dev card count
      - exact total pool of resources held by opponents (consistent with public bank counts)
      - exact total pool of unplayed dev cards held by opponents + remaining dev deck
      - no opponent starts already at or above vps_to_win (since the game is still live)
    """
    state = game.state
    rng = random.Random(redeal_seed)
    opponents = [c for c in state.colors if c != active_color]

    # 1. Pool & redeal opponents' resource cards preserving each opponent's hand size.
    opp_res_counts: List[int] = []
    res_pool: List[str] = []
    for opp in opponents:
        k = player_key(state, opp)
        opp_res_counts.append(player_num_resource_cards(state, opp))
        for res in RESOURCES:
            cnt = state.player_state[f"{k}_{res}_IN_HAND"]
            if cnt > 0:
                res_pool.extend([res] * cnt)

    if len(res_pool) > 1:
        rng.shuffle(res_pool)
        pos = 0
        for opp, count in zip(opponents, opp_res_counts):
            k = player_key(state, opp)
            for res in RESOURCES:
                state.player_state[f"{k}_{res}_IN_HAND"] = 0
            for res in res_pool[pos : pos + count]:
                state.player_state[f"{k}_{res}_IN_HAND"] += 1
            pos += count

    # 2. Pool & redeal opponents' unplayed dev cards + remaining dev deck.
    opp_dev_counts: List[int] = []
    dev_pool: List[str] = list(state.development_listdeck)
    for opp in opponents:
        k = player_key(state, opp)
        opp_dev_counts.append(player_num_dev_cards(state, opp))
        for dev in DEVELOPMENT_CARDS:
            cnt = state.player_state[f"{k}_{dev}_IN_HAND"]
            if cnt > 0:
                dev_pool.extend([dev] * cnt)

    if len(dev_pool) <= 1:
        return

    # Save baseline visible VPs so we can reject deals that would push an opponent to >= vps_to_win.
    opp_vis_vps = [
        state.player_state[f"{player_key(state, opp)}_VICTORY_POINTS"] for opp in opponents
    ]
    total_opp_devs = sum(opp_dev_counts)

    chosen_pool: Optional[List[str]] = None
    for _ in range(max_attempts):
        trial = list(dev_pool)
        rng.shuffle(trial)
        valid = True
        pos = 0
        for vis_vp, count in zip(opp_vis_vps, opp_dev_counts):
            vp_cards = sum(1 for card in trial[pos : pos + count] if card == "VICTORY_POINT")
            if vis_vp + vp_cards >= game.vps_to_win:
                valid = False
                break
            pos += count
        if valid:
            chosen_pool = trial
            break

    if chosen_pool is None:
        # Fallback: just shuffle the remaining dev deck without changing opponent hands.
        rng.shuffle(state.development_listdeck)
        return

    pos = 0
    for opp, vis_vp, count in zip(opponents, opp_vis_vps, opp_dev_counts):
        k = player_key(state, opp)
        for dev in DEVELOPMENT_CARDS:
            state.player_state[f"{k}_{dev}_IN_HAND"] = 0
            if dev != "VICTORY_POINT":
                state.player_state[f"{k}_{dev}_OWNED_AT_START"] = False
        vp_cards = 0
        for card in chosen_pool[pos : pos + count]:
            state.player_state[f"{k}_{card}_IN_HAND"] += 1
            if card == "VICTORY_POINT":
                vp_cards += 1
            else:
                state.player_state[f"{k}_{card}_OWNED_AT_START"] = True
        state.player_state[f"{k}_ACTUAL_VICTORY_POINTS"] = vis_vp + vp_cards
        pos += count

    state.development_listdeck = chosen_pool[total_opp_devs:]


def _choose_steal_resource(game: Game, victim: Color, steal_seed: int) -> Optional[str]:
    """Deterministically sample a stolen resource from victim's hand using an isolated RNG."""
    k = player_key(game.state, victim)
    hand: List[str] = []
    for res in RESOURCES:
        cnt = game.state.player_state[f"{k}_{res}_IN_HAND"]
        if cnt > 0:
            hand.extend([res] * cnt)
    if not hand:
        return None
    return random.Random(steal_seed).choice(hand)


def run_single_playout(
    game: Game,
    move: Action,
    spec: PairedRolloutSpec,
    active_color: Color,
    rollout_value_fn: str = "base",
    redeal_hidden_info: bool = True,
    use_fast_patch: bool = True,
) -> Tuple[int, bool]:
    """Execute one candidate move and play out to completion using tightly paired CRN streams.

    Separates bot decision RNG from world event RNG (dice & robber steals) so
    ValueFunctionPlayer's lookahead copies never perturb future dice or steal draws.
    Returns (won: 0 or 1, truncated: bool).
    """
    if use_fast_patch:
        install_fast_rollouts()

    sim = game.copy()
    # Clear history list so ValueFunctionPlayer's inner State.copy() doesn't copy 200+ records.
    sim.state.action_records = []

    if redeal_hidden_info:
        redeal_hidden_information(sim, active_color=active_color, redeal_seed=spec.redeal_seed)

    params = ValueFunctionPlayer.Params(value_fn=rollout_value_fn)
    sim.state.players = [ValueFunctionPlayer(c, params=params) for c in sim.state.colors]

    world_rng = random.Random(derive_seed(spec.steal_base_seed, "world"))
    sim.random = world_rng
    sim.state.random = world_rng

    dice_idx = 0
    steal_idx = 0
    decision_idx = 0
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

    def execute_action(act: Action) -> None:
        nonlocal steal_idx
        if act.action_type == ActionType.ROLL:
            d = next_dice()
            sim.execute(act, action_record=ActionRecord(action=act, result=d))
        elif act.action_type == ActionType.MOVE_ROBBER:
            _, victim = act.value
            if victim is not None:
                stolen = _choose_steal_resource(
                    sim, victim, derive_seed(spec.steal_base_seed, steal_idx)
                )
                steal_idx += 1
                sim.execute(act, action_record=ActionRecord(action=act, result=stolen))
            else:
                sim.execute(act)
        else:
            sim.execute(act)

    execute_action(move)

    while sim.winning_color() is None and sim.state.num_turns < TURNS_LIMIT:
        player = sim.state.current_player()
        # Give each bot decision its own isolated RNG so simulated lookaheads never shift world RNG.
        dec_rng = random.Random(derive_seed(spec.decision_base_seed, decision_idx))
        decision_idx += 1
        sim.random = dec_rng
        sim.state.random = dec_rng
        action = player.decide(sim, sim.playable_actions)

        sim.random = world_rng
        sim.state.random = world_rng
        execute_action(action)

    winner = sim.winning_color()
    if winner is None:
        return (0, True)
    return (1 if winner == active_color else 0, False)


def _score_chunk_worker(args: Tuple[Any, ...]) -> Tuple[int, int, List[int], int]:
    """Worker entrypoint for scoring one (move_index, rollout_chunk) slice."""
    (
        snapshot_dict,
        move_index,
        order_variant,
        base_seed,
        start_idx,
        count,
        rollout_value_fn,
        redeal_hidden_info,
    ) = args
    install_fast_rollouts()
    snapshot = GameSnapshot.from_dict(snapshot_dict)
    game = replay_snapshot(snapshot)
    actions = shuffled_actions_for_position(
        game.playable_actions,
        game_seed=snapshot.seed,
        action_index=len(snapshot.action_records),
        order_variant=order_variant,
    )
    move = actions[move_index]
    active_color = game.state.current_color()
    specs = make_paired_rollout_specs(base_seed, num_playouts=count, start_index=start_idx)

    outcomes: List[int] = []
    truncated = 0
    for spec in specs:
        won, is_trunc = run_single_playout(
            game=game,
            move=move,
            spec=spec,
            active_color=active_color,
            rollout_value_fn=rollout_value_fn,
            redeal_hidden_info=redeal_hidden_info,
        )
        outcomes.append(won)
        if is_trunc:
            truncated += 1
    return (move_index, start_idx, outcomes, truncated)


def paired_diff_se(best_outcomes: Sequence[int], move_outcomes: Sequence[int]) -> float:
    n = len(best_outcomes)
    if n <= 1:
        return 0.0
    diffs = [b - m for b, m in zip(best_outcomes, move_outcomes)]
    mean = sum(diffs) / n
    var = sum((d - mean) ** 2 for d in diffs) / (n - 1)
    return math.sqrt(var / n)


def mcnemar_exact_pvalue(best_outcomes: Sequence[int], move_outcomes: Sequence[int]) -> float:
    """Two-sided exact binomial test on discordant paired outcomes (b: best won/move lost, c: reverse)."""
    b = 0
    c = 0
    for bo, mo in zip(best_outcomes, move_outcomes):
        if bo > mo:
            b += 1
        elif mo > bo:
            c += 1
    n_disc = b + c
    if n_disc == 0:
        return 1.0
    k = min(b, c)
    # Sum binomial tail P(X <= k) for Bin(n_disc, 0.5)
    denom = 2.0 ** n_disc
    tail = sum(math.comb(n_disc, i) for i in range(k + 1)) / denom
    return min(1.0, 2.0 * tail)


def paired_spread_pvalue(
    outcomes_matrix: Sequence[Sequence[int]],
    n_permutations: int = 2000,
    seed: int = 0,
) -> float:
    """Monte Carlo paired permutation p-value for the max-min win-prob spread across K moves.

    Permutes outcomes across moves *within* each rollout, preserving pairing and automatically
    correcting for multiple testing over all K legal moves.
    """
    k = len(outcomes_matrix)
    if k <= 1:
        return 1.0
    n = len(outcomes_matrix[0])
    if n == 0:
        return 1.0

    obs_sums = [sum(row) for row in outcomes_matrix]
    obs_spread = max(obs_sums) - min(obs_sums)
    if obs_spread == 0:
        return 1.0

    # Transpose to rollout columns; skip all-0 or all-1 rollouts (invariant under permutation!).
    active_cols: List[List[int]] = []
    for r in range(n):
        col = [outcomes_matrix[m][r] for m in range(k)]
        s = sum(col)
        if 0 < s < k:
            active_cols.append(col)

    if not active_cols:
        return 1.0

    rng = random.Random(seed)
    ge_count = 0
    for _ in range(n_permutations):
        totals = [0] * k
        for col in active_cols:
            perm = col[:]
            rng.shuffle(perm)
            for m, v in enumerate(perm):
                totals[m] += v
        if (max(totals) - min(totals)) >= obs_spread:
            ge_count += 1
    return (1 + ge_count) / (1 + n_permutations)


def crossfit_move_losses(outcomes_matrix: Sequence[Sequence[int]]) -> List[float]:
    """Unbiased split-half cross-fit loss per move (unclipped!).

    Picks reference best move on even rollouts, evaluates (Q_odd(ref) - Q_odd(m)) on odd rollouts,
    swaps halves, and averages. Avoids winner's curse without clipping distortion.
    """
    k = len(outcomes_matrix)
    if k == 0:
        return []
    n = len(outcomes_matrix[0])
    if n < 2:
        return [0.0] * k

    even_means = [sum(row[0::2]) / len(row[0::2]) for row in outcomes_matrix]
    odd_means = [sum(row[1::2]) / len(row[1::2]) for row in outcomes_matrix]

    ref_even = max(range(k), key=lambda m: even_means[m])
    ref_odd = max(range(k), key=lambda m: odd_means[m])

    losses: List[float] = []
    for m in range(k):
        loss_a = odd_means[ref_even] - odd_means[m]
        loss_b = even_means[ref_odd] - even_means[m]
        losses.append(0.5 * (loss_a + loss_b))
    return losses


def encode_outcomes_bits(outcomes: Sequence[int]) -> str:
    return "".join("1" if x else "0" for x in outcomes)


def decode_outcomes_bits(bits: str) -> List[int]:
    return [1 if ch == "1" else 0 for ch in bits]


def choose_value_fn_move_index(
    game: Game,
    actions: Sequence[Action],
    value_fn: str = "base",
    seed: int = 0,
) -> int:
    """Return the 0-based index into `actions` chosen by ValueFunctionPlayer."""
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
    raise RuntimeError(f"ValueFunctionPlayer returned unmatched action: {chosen!r}")


def summarize_move_outcomes(
    game: Game,
    actions: Sequence[Action],
    outcomes_by_move: Sequence[Sequence[int]],
    truncated_by_move: Sequence[int],
    base_seed: int,
    namespace: str,
    rollout_value_fn: str = "base",
    redeal_hidden_info: bool = True,
    order_variant: int = 0,
    n_permutations: int = 2000,
) -> Dict[str, Any]:
    """Assemble full statistical summary dict from per-move binary rollout outcome vectors."""
    k = len(actions)
    num_playouts = len(outcomes_by_move[0])
    active_color = game.state.current_color()

    win_probs = [sum(outcomes_by_move[i]) / num_playouts for i in range(k)]
    best_idx = max(range(k), key=lambda i: win_probs[i])
    best_wp = win_probs[best_idx]
    worst_wp = min(win_probs)
    mean_wp = sum(win_probs) / k

    sorted_wps = sorted(win_probs, reverse=True)
    top2_gap = (sorted_wps[0] - sorted_wps[1]) if len(sorted_wps) >= 2 else 0.0

    cf_losses = crossfit_move_losses(outcomes_by_move)
    cf_random_loss = sum(cf_losses) / k
    perm_p = paired_spread_pvalue(
        outcomes_by_move,
        n_permutations=n_permutations,
        seed=derive_seed(base_seed, "perm_p"),
    )

    unique_wps = sorted(set(win_probs), reverse=True)
    rank_of_wp = {wp: r for r, wp in enumerate(unique_wps, start=1)}

    move_scores: List[Dict[str, Any]] = []
    for idx, act in enumerate(actions):
        wins = sum(outcomes_by_move[idx])
        wp = win_probs[idx]
        se = math.sqrt(wp * (1.0 - wp) / num_playouts)
        loss = best_wp - wp
        gain = wp - mean_wp
        p_se = paired_diff_se(outcomes_by_move[best_idx], outcomes_by_move[idx])
        diff_p = mcnemar_exact_pvalue(outcomes_by_move[best_idx], outcomes_by_move[idx])
        move_scores.append(
            {
                "move_number": idx + 1,
                "action": serialize_action(act),
                "label": format_action(game, act),
                "wins": wins,
                "playouts": num_playouts,
                "truncated": int(truncated_by_move[idx]),
                "win_prob": round(wp, 6),
                "se": round(se, 6),
                "gain_over_random": round(gain, 6),
                "win_prob_loss": round(loss, 6),
                "crossfit_loss": round(cf_losses[idx], 6),
                "paired_diff_se": round(p_se, 6),
                "diff_vs_best_pvalue": round(diff_p, 6),
                "statistically_tied_best": bool(diff_p >= 0.05),
                "rank": rank_of_wp[wp],
                "outcomes_bits": encode_outcomes_bits(outcomes_by_move[idx]),
            }
        )

    vf_idx = choose_value_fn_move_index(
        game, actions, value_fn=rollout_value_fn, seed=derive_seed(base_seed, "vf_baseline")
    )

    return {
        "active_color": active_color.value,
        "num_moves": k,
        "num_playouts": num_playouts,
        "seed_namespace": namespace,
        "order_variant": order_variant,
        "rollout_value_fn": rollout_value_fn,
        "redeal_hidden_info": redeal_hidden_info,
        "score_seed": base_seed,
        "best_move_number": best_idx + 1,
        "best_win_prob": round(best_wp, 6),
        "worst_win_prob": round(worst_wp, 6),
        "mean_win_prob": round(mean_wp, 6),
        "spread": round(best_wp - worst_wp, 6),
        "top2_gap": round(top2_gap, 6),
        "spread_pvalue": round(perm_p, 6),
        "random_expected_loss": round(best_wp - mean_wp, 6),
        "crossfit_random_loss": round(cf_random_loss, 6),
        "value_fn_move_number": vf_idx + 1,
        "value_fn_gain_over_random": round(win_probs[vf_idx] - mean_wp, 6),
        "value_fn_loss": round(best_wp - win_probs[vf_idx], 6),
        "value_fn_crossfit_loss": round(cf_losses[vf_idx], 6),
        "moves": move_scores,
    }


def score_position(
    snapshot: GameSnapshot,
    num_playouts: int = 128,
    base_seed: Optional[int] = None,
    namespace: str = "final",
    rollout_value_fn: str = "base",
    redeal_hidden_info: bool = True,
    order_variant: int = 0,
    max_workers: int = 1,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    n_permutations: int = 2000,
) -> Dict[str, Any]:
    """Score every legal move in a GameSnapshot via tightly paired CRN playouts."""
    if num_playouts < 1:
        raise ValueError("num_playouts must be >= 1")

    install_fast_rollouts()
    game = replay_snapshot(snapshot)
    actions = shuffled_actions_for_position(
        game.playable_actions,
        game_seed=snapshot.seed,
        action_index=len(snapshot.action_records),
        order_variant=order_variant,
    )
    if not actions:
        raise ValueError("Position has no playable actions")

    active_color = game.state.current_color()
    if base_seed is None:
        base_seed = derive_seed("cataneval_v1", namespace, snapshot.seed, len(snapshot.action_records))

    k = len(actions)
    outcomes_by_move: List[List[int]] = [[0] * num_playouts for _ in range(k)]
    truncated_by_move: List[int] = [0] * k

    if max_workers > 1:
        snap_dict = snapshot.to_dict()
        tasks = []
        eff_chunk = max(1, min(chunk_size, num_playouts))
        for m_idx in range(k):
            for start in range(0, num_playouts, eff_chunk):
                cnt = min(eff_chunk, num_playouts - start)
                tasks.append(
                    (
                        snap_dict,
                        m_idx,
                        order_variant,
                        base_seed,
                        start,
                        cnt,
                        rollout_value_fn,
                        redeal_hidden_info,
                    )
                )
        workers = min(max_workers, len(tasks), os.cpu_count() or 1)
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for m_idx, start, chunk_out, trunc in pool.map(_score_chunk_worker, tasks):
                outcomes_by_move[m_idx][start : start + len(chunk_out)] = chunk_out
                truncated_by_move[m_idx] += trunc
    else:
        specs = make_paired_rollout_specs(base_seed, num_playouts)
        for m_idx, move in enumerate(actions):
            for r, spec in enumerate(specs):
                won, is_trunc = run_single_playout(
                    game=game,
                    move=move,
                    spec=spec,
                    active_color=active_color,
                    rollout_value_fn=rollout_value_fn,
                    redeal_hidden_info=redeal_hidden_info,
                )
                outcomes_by_move[m_idx][r] = won
                if is_trunc:
                    truncated_by_move[m_idx] += 1

    return summarize_move_outcomes(
        game=game,
        actions=actions,
        outcomes_by_move=outcomes_by_move,
        truncated_by_move=truncated_by_move,
        base_seed=base_seed,
        namespace=namespace,
        rollout_value_fn=rollout_value_fn,
        redeal_hidden_info=redeal_hidden_info,
        order_variant=order_variant,
        n_permutations=n_permutations,
    )


def _average_ranks(values: Sequence[float]) -> List[float]:
    n = len(values)
    order = sorted(range(n), key=lambda i: values[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg_rank = 0.5 * (i + j) + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg_rank
        i = j + 1
    return ranks


def spearman_rank_corr(xs: Sequence[float], ys: Sequence[float]) -> float:
    """Compute Spearman rank correlation (handling ties with average ranks)."""
    if len(xs) != len(ys) or len(xs) < 2:
        return 0.0
    rx = _average_ranks(xs)
    ry = _average_ranks(ys)
    mx = sum(rx) / len(rx)
    my = sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    dx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    dy = math.sqrt(sum((b - my) ** 2 for b in ry))
    if dx == 0.0 or dy == 0.0:
        return 0.0
    return num / (dx * dy)
