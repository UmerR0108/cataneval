"""Exam position sampling, phase stratification, checkpointing, and dataset I/O."""

from __future__ import annotations

import json
import os
import random
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from catanatron.game import TURNS_LIMIT, Game
from catanatron.models.enums import ActionPrompt
from catanatron.models.player import Color
from catanatron.players import ValueFunctionPlayer

from .render import render_position
from .replay import GameSnapshot, canonical_sort_actions, check_hash_seed, replay_snapshot
from .scorer import derive_seed, score_position

EXAM_SCHEMA_VERSION = "1.0"

DEFAULT_PHASE_WEIGHTS: Dict[str, float] = {
    "initial_settlement": 0.12,
    "initial_road": 0.05,
    "mid_game": 0.43,
    "late_game": 0.20,
    "robber": 0.15,
    "discard": 0.05,
}


def classify_phase(game: Game) -> str:
    """Classify the current decision state into one of the six v1 exam phases."""
    state = game.state
    prompt = state.current_prompt
    if prompt == ActionPrompt.BUILD_INITIAL_SETTLEMENT:
        return "initial_settlement"
    if prompt == ActionPrompt.BUILD_INITIAL_ROAD:
        return "initial_road"
    if prompt == ActionPrompt.MOVE_ROBBER:
        return "robber"
    if prompt == ActionPrompt.DISCARD:
        return "discard"
    max_vis_vp = max(
        state.player_state[f"P{i}_VICTORY_POINTS"] for i in range(len(state.colors))
    )
    if max_vis_vp >= 7 or state.num_turns >= 45:
        return "late_game"
    return "mid_game"


def compute_phase_quotas(
    total_positions: int,
    phase_weights: Optional[Dict[str, float]] = None,
) -> Dict[str, int]:
    """Convert fractional phase weights into exact integer counts summing to total_positions."""
    weights = phase_weights or DEFAULT_PHASE_WEIGHTS
    weight_sum = sum(weights.values())
    if weight_sum <= 0:
        raise ValueError("phase_weights must sum to > 0")
    normalized = {k: v / weight_sum for k, v in weights.items()}
    raw = {k: normalized[k] * total_positions for k in normalized}
    quotas = {k: int(raw[k]) for k in normalized}
    remainder = total_positions - sum(quotas.values())
    for k in sorted(
        normalized,
        key=lambda name: (raw[name] - quotas[name], normalized[name]),
        reverse=True,
    ):
        if remainder <= 0:
            break
        quotas[k] += 1
        remainder -= 1
    return quotas


def sample_candidates_from_game(
    game_seed: int,
    target_phases: Iterable[str],
    exploration_epsilon: float = 0.05,
    max_per_phase: int = 1,
    min_moves: int = 2,
    max_moves: Optional[int] = None,
) -> List[Tuple[str, GameSnapshot]]:
    """Play one self-play game and harvest up to `max_per_phase` candidate snapshots per phase."""
    wanted = set(target_phases)
    if not wanted:
        return []

    vf_name = "contender" if (game_seed % 3 == 0) else "base"
    params = ValueFunctionPlayer.Params(value_fn=vf_name, epsilon=exploration_epsilon)
    players = [
        ValueFunctionPlayer(Color.RED, params=params),
        ValueFunctionPlayer(Color.BLUE, params=params),
        ValueFunctionPlayer(Color.ORANGE, params=params),
        ValueFunctionPlayer(Color.WHITE, params=params),
    ]
    game = Game(players=players, seed=game_seed)

    by_phase: Dict[str, List[GameSnapshot]] = {p: [] for p in wanted}

    while game.winning_color() is None and game.state.num_turns < TURNS_LIMIT:
        actions = game.playable_actions
        n_actions = len(actions)
        if n_actions >= min_moves and (max_moves is None or n_actions <= max_moves):
            phase = classify_phase(game)
            if phase in wanted:
                by_phase[phase].append(GameSnapshot.from_game(game))
        game.play_tick()

    rng = random.Random(derive_seed("sample_pick", game_seed))
    picked: List[Tuple[str, GameSnapshot]] = []
    for phase in sorted(wanted):
        pool = by_phase[phase]
        if not pool:
            continue
        k = min(max_per_phase, len(pool))
        for snap in rng.sample(pool, k):
            picked.append((phase, snap))
    return picked


def _score_candidate_worker(args: Tuple[Any, ...]) -> Dict[str, Any]:
    """Worker that scores one candidate snapshot and renders its prompt."""
    phase, snap_dict, num_playouts, rollout_value_fn, reshuffle_dev_deck = args
    snapshot = GameSnapshot.from_dict(snap_dict)
    game = replay_snapshot(snapshot)
    actions = canonical_sort_actions(game.playable_actions)
    prompt_text, _ = render_position(game, playable_actions=actions)
    score_data = score_position(
        snapshot=snapshot,
        num_playouts=num_playouts,
        rollout_value_fn=rollout_value_fn,
        reshuffle_dev_deck=reshuffle_dev_deck,
        max_workers=1,
    )
    return {
        "phase": phase,
        "turn": int(game.state.num_turns),
        "seed": snapshot.seed,
        "action_index": len(snapshot.action_records),
        "prompt": prompt_text,
        "snapshot": snap_dict,
        "scoring": score_data,
    }


def _load_checkpoint(checkpoint_path: Path) -> List[Dict[str, Any]]:
    if not checkpoint_path.exists():
        return []
    records: List[Dict[str, Any]] = []
    with checkpoint_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def build_exam(
    num_positions: int = 300,
    num_playouts: int = 48,
    min_spread: float = 0.08,
    min_moves: int = 2,
    max_moves: Optional[int] = None,
    start_seed: int = 1000,
    rollout_value_fn: str = "base",
    reshuffle_dev_deck: bool = True,
    phase_weights: Optional[Dict[str, float]] = None,
    max_workers: Optional[int] = None,
    out_path: Optional[Path] = None,
    checkpoint_path: Optional[Path] = None,
    strict_hash_seed: bool = True,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Generate, filter, score, and optionally save a stratified CatanEval v1 exam."""
    if strict_hash_seed and not check_hash_seed():
        raise RuntimeError(
            "PYTHONHASHSEED=0 is required for reproducible exam generation. "
            "Run with: PYTHONHASHSEED=0 ..."
        )

    quotas = compute_phase_quotas(num_positions, phase_weights=phase_weights)
    accepted: List[Dict[str, Any]] = []
    counts: Counter[str] = Counter()
    used_keys: set[Tuple[int, int]] = set()
    used_seeds: set[int] = set()

    if checkpoint_path is not None:
        checkpoint_path = Path(checkpoint_path)
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        for rec in _load_checkpoint(checkpoint_path):
            phase = rec["phase"]
            if counts[phase] < quotas.get(phase, 0):
                accepted.append(rec)
                counts[phase] += 1
                used_keys.add((rec["seed"], rec["action_index"]))
                used_seeds.add(rec["seed"])

    workers = max_workers or max(1, (os.cpu_count() or 2) - 2)
    next_seed = max(used_seeds) + 1 if used_seeds else start_seed
    t0 = time.perf_counter()

    if progress_cb:
        progress_cb(
            f"Building {num_positions}-position exam (playouts={num_playouts}, "
            f"min_spread={min_spread:.2f}, workers={workers}, resumed={len(accepted)})"
        )

    with ProcessPoolExecutor(max_workers=workers) as pool:
        while sum(counts.values()) < num_positions:
            remaining = num_positions - sum(counts.values())
            oversample = 1 if min_spread <= 0.0 else 2
            batch_size = min(max(workers * 2, 4), max(remaining * oversample, 1))
            needed_phases = [p for p, q in quotas.items() if counts[p] < q]
            if not needed_phases:
                break

            candidates: List[Tuple[str, Dict[str, Any]]] = []
            while len(candidates) < batch_size:
                picked = sample_candidates_from_game(
                    game_seed=next_seed,
                    target_phases=needed_phases,
                    min_moves=min_moves,
                    max_moves=max_moves,
                )
                next_seed += 1
                if picked:
                    picked.sort(
                        key=lambda item: (quotas[item[0]] - counts[item[0]])
                        / max(1, quotas[item[0]]),
                        reverse=True,
                    )
                    phase, snap = picked[0]
                    key = (snap.seed, len(snap.action_records))
                    if key not in used_keys:
                        used_keys.add(key)
                        candidates.append((phase, snap.to_dict()))

            futures = [
                pool.submit(
                    _score_candidate_worker,
                    (phase, snap_dict, num_playouts, rollout_value_fn, reshuffle_dev_deck),
                )
                for phase, snap_dict in candidates
            ]

            for fut in as_completed(futures):
                rec = fut.result()
                phase = rec["phase"]
                spread = rec["scoring"]["spread"]
                if counts[phase] >= quotas[phase]:
                    continue
                if spread < min_spread:
                    continue

                accepted.append(rec)
                counts[phase] += 1
                if checkpoint_path is not None:
                    with checkpoint_path.open("a", encoding="utf-8") as cf:
                        cf.write(json.dumps(rec) + "\n")
                if progress_cb:
                    elapsed = time.perf_counter() - t0
                    progress_cb(
                        f"[{len(accepted)}/{num_positions}] accepted {phase} "
                        f"(seed={rec['seed']}, turn={rec['turn']}, moves={rec['scoring']['num_moves']}, "
                        f"spread={spread:.3f}, elapsed={elapsed:.1f}s)"
                    )

    phase_order = list(DEFAULT_PHASE_WEIGHTS.keys())
    accepted.sort(
        key=lambda r: (
            phase_order.index(r["phase"]) if r["phase"] in phase_order else 99,
            r["seed"],
            r["action_index"],
        )
    )
    for idx, rec in enumerate(accepted, start=1):
        rec["id"] = f"pos_{idx:04d}"

    elapsed_total = time.perf_counter() - t0
    exam = {
        "schema_version": EXAM_SCHEMA_VERSION,
        "metadata": {
            "num_positions": len(accepted),
            "num_playouts_per_move": num_playouts,
            "min_spread": min_spread,
            "rollout_value_fn": rollout_value_fn,
            "reshuffle_dev_deck": reshuffle_dev_deck,
            "start_seed": start_seed,
            "last_seed_scanned": next_seed - 1,
            "phase_counts": dict(counts),
            "mean_moves_per_position": round(
                sum(r["scoring"]["num_moves"] for r in accepted) / max(1, len(accepted)), 2
            ),
            "mean_spread": round(
                sum(r["scoring"]["spread"] for r in accepted) / max(1, len(accepted)), 4
            ),
            "mean_random_expected_loss": round(
                sum(r["scoring"]["random_expected_loss"] for r in accepted) / max(1, len(accepted)),
                4,
            ),
            "mean_value_fn_loss": round(
                sum(r["scoring"]["value_fn_loss"] for r in accepted) / max(1, len(accepted)),
                4,
            ),
            "build_seconds": round(elapsed_total, 2),
        },
        "positions": accepted,
    }

    if out_path is not None:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(exam, indent=2), encoding="utf-8", newline="\n")

    return exam


def load_exam(path: Path) -> Dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))
