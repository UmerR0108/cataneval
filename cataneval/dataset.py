"""Three-stage (screen -> confirm -> fresh final) exam builder with deterministic acceptance."""

from __future__ import annotations

import hashlib
import json
import os
import random
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from catanatron.game import TURNS_LIMIT, Game
from catanatron.models.enums import ActionPrompt
from catanatron.models.player import Color
from catanatron.players import ValueFunctionPlayer

from .fast_catan import install_fast_rollouts
from .prompts import PROMPT_VERSION
from .render import render_position
from .replay import (
    GameSnapshot,
    check_hash_seed,
    derive_seed,
    replay_snapshot,
    shuffled_actions_for_position,
)
from .scorer import (
    DEFAULT_CHUNK_SIZE,
    _score_chunk_worker,
    decode_outcomes_bits,
    summarize_move_outcomes,
)

EXAM_SCHEMA_VERSION = "2.0"
CANARY_STRING = "CATANEVAL_V1_CANARY_8F3A9C2E_DO_NOT_TRAIN"

DEFAULT_PHASE_WEIGHTS: Dict[str, float] = {
    "initial_settlement": 0.12,
    "initial_road": 0.05,
    "mid_game": 0.48,
    "late_game": 0.25,
    "robber": 0.05,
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
    late_robber_only: bool = True,
) -> List[Tuple[str, GameSnapshot]]:
    """Play one self-play game and harvest up to `max_per_phase` candidate snapshots for EACH needed phase."""
    install_fast_rollouts()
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
                if phase == "robber" and late_robber_only:
                    max_vis_vp = max(
                        game.state.player_state[f"P{i}_VICTORY_POINTS"]
                        for i in range(len(game.state.colors))
                    )
                    if max_vis_vp < 6 and game.state.num_turns < 40:
                        game.play_tick()
                        continue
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


def _score_batch_in_pool(
    pool: ProcessPoolExecutor,
    candidates: Sequence[Tuple[str, GameSnapshot]],
    num_playouts: int,
    namespace: str,
    rollout_value_fn: str,
    redeal_hidden_info: bool,
    order_variant: int = 0,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> List[Dict[str, Any]]:
    """Score a batch of candidates across a shared worker pool using granular (move, chunk) tasks.

    Returns scoring dicts strictly in the exact input order of `candidates`.
    """
    if not candidates:
        return []

    meta = []
    tasks = []
    task_map: List[int] = []  # parallel list mapping task_idx -> cand_idx

    eff_chunk = max(1, min(chunk_size, num_playouts))
    for c_idx, (phase, snap) in enumerate(candidates):
        game = replay_snapshot(snap)
        actions = shuffled_actions_for_position(
            game.playable_actions,
            game_seed=snap.seed,
            action_index=len(snap.action_records),
            order_variant=order_variant,
        )
        base_seed = derive_seed("cataneval_v1", namespace, snap.seed, len(snap.action_records))
        snap_dict = snap.to_dict()
        k = len(actions)
        meta.append((game, actions, base_seed, k))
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
                task_map.append(c_idx)

    outcomes_all = [
        [[0] * num_playouts for _ in range(k)] for (_, _, _, k) in meta
    ]
    trunc_all = [[0] * k for (_, _, _, k) in meta]

    for c_idx, (m_idx, start, chunk_out, trunc) in zip(
        task_map, pool.map(_score_chunk_worker, tasks)
    ):
        outcomes_all[c_idx][m_idx][start : start + len(chunk_out)] = chunk_out
        trunc_all[c_idx][m_idx] += trunc

    results: List[Dict[str, Any]] = []
    for c_idx, (game, actions, base_seed, _) in enumerate(meta):
        results.append(
            summarize_move_outcomes(
                game=game,
                actions=actions,
                outcomes_by_move=outcomes_all[c_idx],
                truncated_by_move=trunc_all[c_idx],
                base_seed=base_seed,
                namespace=namespace,
                rollout_value_fn=rollout_value_fn,
                redeal_hidden_info=redeal_hidden_info,
                order_variant=order_variant,
            )
        )
    return results


def _merge_stage_scores(
    snap: GameSnapshot,
    screen_score: Dict[str, Any],
    confirm_score: Dict[str, Any],
    rollout_value_fn: str,
    redeal_hidden_info: bool,
    order_variant: int = 0,
) -> Dict[str, Any]:
    """Combine independent screen + confirm outcome bitstrings for a higher-power selection test."""
    game = replay_snapshot(snap)
    actions = shuffled_actions_for_position(
        game.playable_actions,
        game_seed=snap.seed,
        action_index=len(snap.action_records),
        order_variant=order_variant,
    )
    merged_outcomes: List[List[int]] = []
    merged_trunc: List[int] = []
    for sm, cm in zip(screen_score["moves"], confirm_score["moves"]):
        merged_outcomes.append(
            decode_outcomes_bits(sm["outcomes_bits"]) + decode_outcomes_bits(cm["outcomes_bits"])
        )
        merged_trunc.append(int(sm["truncated"]) + int(cm["truncated"]))
    return summarize_move_outcomes(
        game=game,
        actions=actions,
        outcomes_by_move=merged_outcomes,
        truncated_by_move=merged_trunc,
        base_seed=derive_seed("cataneval_v1", "screen+confirm", snap.seed, len(snap.action_records)),
        namespace="screen+confirm",
        rollout_value_fn=rollout_value_fn,
        redeal_hidden_info=redeal_hidden_info,
        order_variant=order_variant,
    )


def _interleave_by_phase(records: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Round-robin interleave phases so partial slices (`--limit`) stay phase-balanced."""
    phase_order = list(DEFAULT_PHASE_WEIGHTS.keys())
    buckets: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for rec in records:
        buckets[rec["phase"]].append(rec)
    for phase in buckets:
        buckets[phase].sort(key=lambda r: (r["seed"], r["action_index"]))

    ordered_phases = sorted(
        buckets.keys(),
        key=lambda p: (phase_order.index(p) if p in phase_order else 99, p),
    )
    interleaved: List[Dict[str, Any]] = []
    cursors = {p: 0 for p in ordered_phases}
    total = len(records)
    while len(interleaved) < total:
        # Proportional interleaving: pick the phase with lowest progress ratio.
        best_p = min(
            (p for p in ordered_phases if cursors[p] < len(buckets[p])),
            key=lambda p: (cursors[p] / len(buckets[p]), ordered_phases.index(p)),
        )
        interleaved.append(buckets[best_p][cursors[best_p]])
        cursors[best_p] += 1
    return interleaved


def _load_checkpoint(
    checkpoint_path: Path,
    expected_config: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], set[Tuple[int, int]], int]:
    """Load config-validated JSONL checkpoint, tolerating a torn last line and skipping rejected keys."""
    if not checkpoint_path.exists():
        return [], set(), expected_config["start_seed"]

    accepted: List[Dict[str, Any]] = []
    seen_keys: set[Tuple[int, int]] = set()
    max_seed = expected_config["start_seed"] - 1

    lines = checkpoint_path.read_text(encoding="utf-8").splitlines()
    for idx, raw in enumerate(lines):
        raw = raw.strip()
        if not raw:
            continue
        try:
            row = json.loads(raw)
        except json.JSONDecodeError:
            # Tolerate a torn/half-written final line cleanly.
            if idx == len(lines) - 1:
                break
            raise
        rec_type = row.get("record_type")
        if rec_type == "config":
            saved = row.get("config", {})
            mismatches = [
                k for k in expected_config if saved.get(k) != expected_config.get(k)
            ]
            if mismatches:
                raise ValueError(
                    f"Checkpoint {checkpoint_path} config mismatch on {mismatches}. "
                    "Use a new checkpoint path or matching build flags."
                )
        elif rec_type == "accepted":
            rec = row["position"]
            accepted.append(rec)
            seen_keys.add((int(rec["seed"]), int(rec["action_index"])))
            max_seed = max(max_seed, int(rec["seed"]))
        elif rec_type == "rejected":
            seen_keys.add((int(row["seed"]), int(row["action_index"])))
            max_seed = max(max_seed, int(row["seed"]))

    return accepted, seen_keys, max_seed + 1


def _append_jsonl(path: Path, obj: Dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(obj) + "\n")


def compute_exam_hash(exam: Dict[str, Any]) -> str:
    """Compute a stable SHA-256 prefix over exam positions & final move scores for eval caching."""
    h = hashlib.sha256()
    h.update(str(exam.get("schema_version", "")).encode("utf-8"))
    for pos in exam.get("positions", []):
        h.update(str(pos.get("id", "")).encode("utf-8"))
        h.update(str(pos.get("seed", "")).encode("utf-8"))
        h.update(str(pos.get("action_index", "")).encode("utf-8"))
        h.update(str(pos.get("scoring", {}).get("score_seed", "")).encode("utf-8"))
        h.update(str(pos.get("scoring", {}).get("num_playouts", "")).encode("utf-8"))
    return h.hexdigest()[:16]


def build_exam(
    num_positions: int = 300,
    screen_playouts: int = 16,
    confirm_playouts: int = 32,
    final_playouts: int = 128,
    screen_alpha: float = 0.25,
    confirm_alpha: float = 0.05,
    min_crossfit_random_loss: float = 0.03,
    min_moves: int = 2,
    max_moves: Optional[int] = None,
    start_seed: int = 1000,
    rollout_value_fn: str = "base",
    redeal_hidden_info: bool = True,
    phase_weights: Optional[Dict[str, float]] = None,
    max_workers: Optional[int] = None,
    candidate_batch_size: int = 24,
    out_path: Optional[Path] = None,
    prompts_only_path: Optional[Path] = None,
    checkpoint_path: Optional[Path] = None,
    strict_hash_seed: bool = True,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Generate a stratified CatanEval v1 exam via three statistically separated stages.

    Stage 1 (screen): quick filter using seed namespace 'screen'.
    Stage 2 (confirm): independent confirmation ('confirm') requiring paired permutation
        p <= confirm_alpha AND cross-fit random loss >= min_crossfit_random_loss.
    Stage 3 (final): fresh-seed scoring ('final') on all legal moves; NEVER filtered on!

    Candidate harvesting and acceptance are strictly deterministic and independent of `max_workers`.
    """
    if strict_hash_seed and not check_hash_seed():
        raise RuntimeError(
            "PYTHONHASHSEED=0 is required for reproducible exam generation. "
            "Run with: PYTHONHASHSEED=0 ..."
        )

    install_fast_rollouts()
    quotas = compute_phase_quotas(num_positions, phase_weights=phase_weights)
    config = {
        "schema_version": EXAM_SCHEMA_VERSION,
        "prompt_version": PROMPT_VERSION,
        "num_positions": num_positions,
        "screen_playouts": screen_playouts,
        "confirm_playouts": confirm_playouts,
        "final_playouts": final_playouts,
        "screen_alpha": screen_alpha,
        "confirm_alpha": confirm_alpha,
        "min_crossfit_random_loss": min_crossfit_random_loss,
        "min_moves": min_moves,
        "max_moves": max_moves,
        "start_seed": start_seed,
        "rollout_value_fn": rollout_value_fn,
        "redeal_hidden_info": redeal_hidden_info,
        "quotas": quotas,
    }

    accepted: List[Dict[str, Any]] = []
    counts: Counter[str] = Counter()
    seen_keys: set[Tuple[int, int]] = set()
    next_seed = start_seed

    if checkpoint_path is not None:
        checkpoint_path = Path(checkpoint_path)
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        if checkpoint_path.exists() and checkpoint_path.stat().st_size > 0:
            loaded_acc, seen_keys, next_seed = _load_checkpoint(checkpoint_path, config)
            for rec in loaded_acc:
                phase = rec["phase"]
                if counts[phase] < quotas.get(phase, 0):
                    accepted.append(rec)
                    counts[phase] += 1
        else:
            _append_jsonl(checkpoint_path, {"record_type": "config", "config": config})

    workers = max_workers or max(1, min(16, (os.cpu_count() or 2) - 2))
    t0 = time.perf_counter()

    if progress_cb:
        progress_cb(
            f"Building {num_positions}-position exam (screen={screen_playouts}, "
            f"confirm={confirm_playouts}, final={final_playouts}, "
            f"alpha={confirm_alpha}, min_cf_rand_loss={min_crossfit_random_loss:.3f}, "
            f"workers={workers}, resumed={len(accepted)})"
        )

    # Fixed batch size independent of `workers` so acceptance order is 100% worker-count invariant!
    fixed_batch = max(1, candidate_batch_size)
    candidates_scanned = 0
    screen_passed = 0
    confirm_passed = 0

    with ProcessPoolExecutor(max_workers=workers) as pool:
        while sum(counts.values()) < num_positions:
            needed_phases = [p for p, q in quotas.items() if counts[p] < q]
            if not needed_phases:
                break

            # Harvest candidates across ALL needed phases from each game in deterministic seed order.
            # Reserve phase slots proportionally within the batch so no single phase monopolizes a wave.
            batch: List[Tuple[str, GameSnapshot]] = []
            batch_phase_counts: Counter[str] = Counter()
            phase_cap = {
                p: max(1, (quotas[p] - counts[p]) * 2) for p in needed_phases
            }

            while len(batch) < fixed_batch:
                active_needed = [
                    p for p in needed_phases if batch_phase_counts[p] < phase_cap[p]
                ]
                if not active_needed:
                    break
                picked = sample_candidates_from_game(
                    game_seed=next_seed,
                    target_phases=active_needed,
                    min_moves=min_moves,
                    max_moves=max_moves,
                )
                next_seed += 1
                for phase, snap in picked:
                    if len(batch) >= fixed_batch:
                        break
                    if batch_phase_counts[phase] >= phase_cap[phase]:
                        continue
                    key = (snap.seed, len(snap.action_records))
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    batch.append((phase, snap))
                    batch_phase_counts[phase] += 1

            if not batch:
                break

            candidates_scanned += len(batch)

            # Stage 1: Screen
            screen_scores = _score_batch_in_pool(
                pool,
                batch,
                num_playouts=screen_playouts,
                namespace="screen",
                rollout_value_fn=rollout_value_fn,
                redeal_hidden_info=redeal_hidden_info,
            )

            to_confirm: List[Tuple[str, GameSnapshot, Dict[str, Any]]] = []
            for (phase, snap), sc in zip(batch, screen_scores):
                # If confirm_alpha >= 1.0 and min_crossfit_random_loss <= 0.0, accept directly (fast test mode).
                passes_screen = (
                    confirm_alpha >= 1.0 and min_crossfit_random_loss <= 0.0
                ) or (
                    sc["spread_pvalue"] <= screen_alpha
                    and sc["crossfit_random_loss"] >= min_crossfit_random_loss * 0.5
                )
                if passes_screen:
                    to_confirm.append((phase, snap, sc))
                elif checkpoint_path is not None:
                    _append_jsonl(
                        checkpoint_path,
                        {
                            "record_type": "rejected",
                            "stage": "screen",
                            "phase": phase,
                            "seed": snap.seed,
                            "action_index": len(snap.action_records),
                            "spread_pvalue": sc["spread_pvalue"],
                            "crossfit_random_loss": sc["crossfit_random_loss"],
                        },
                    )

            screen_passed += len(to_confirm)
            if not to_confirm:
                continue

            # Stage 2: Independent confirmation
            if confirm_playouts > 0:
                confirm_scores = _score_batch_in_pool(
                    pool,
                    [(p, s) for p, s, _ in to_confirm],
                    num_playouts=confirm_playouts,
                    namespace="confirm",
                    rollout_value_fn=rollout_value_fn,
                    redeal_hidden_info=redeal_hidden_info,
                )
            else:
                confirm_scores = [sc for _, _, sc in to_confirm]

            # Deterministic acceptance in exact candidate order!
            to_finalize: List[Tuple[str, GameSnapshot, Dict[str, Any]]] = []
            for (phase, snap, sc), cc in zip(to_confirm, confirm_scores):
                if counts[phase] + sum(1 for fp, _, _ in to_finalize if fp == phase) >= quotas[phase]:
                    continue
                merged = (
                    _merge_stage_scores(
                        snap, sc, cc, rollout_value_fn=rollout_value_fn, redeal_hidden_info=redeal_hidden_info
                    )
                    if confirm_playouts > 0
                    else sc
                )
                passes_confirm = (
                    merged["spread_pvalue"] <= confirm_alpha
                    and merged["crossfit_random_loss"] >= min_crossfit_random_loss
                )
                if passes_confirm:
                    to_finalize.append((phase, snap, merged))
                elif checkpoint_path is not None:
                    _append_jsonl(
                        checkpoint_path,
                        {
                            "record_type": "rejected",
                            "stage": "confirm",
                            "phase": phase,
                            "seed": snap.seed,
                            "action_index": len(snap.action_records),
                            "spread_pvalue": merged["spread_pvalue"],
                            "crossfit_random_loss": merged["crossfit_random_loss"],
                        },
                    )

            confirm_passed += len(to_finalize)
            if not to_finalize:
                continue

            # Stage 3: Fresh-seed final scoring (NEVER filtered!)
            final_scores = _score_batch_in_pool(
                pool,
                [(p, s) for p, s, _ in to_finalize],
                num_playouts=final_playouts,
                namespace="final",
                rollout_value_fn=rollout_value_fn,
                redeal_hidden_info=redeal_hidden_info,
            )

            for (phase, snap, sel_stats), fin in zip(to_finalize, final_scores):
                if counts[phase] >= quotas[phase]:
                    continue
                game = replay_snapshot(snap)
                prompt_text, _ = render_position(game, shuffle_moves=True, order_variant=0)
                prompt_alt, _ = render_position(game, shuffle_moves=True, order_variant=1)
                rec = {
                    "phase": phase,
                    "turn": int(game.state.num_turns),
                    "seed": snap.seed,
                    "action_index": len(snap.action_records),
                    "prompt_version": PROMPT_VERSION,
                    "prompt": prompt_text,
                    "prompt_alt_order": prompt_alt,
                    "selection": {
                        "screen_confirm_playouts": sel_stats["num_playouts"],
                        "spread_pvalue": sel_stats["spread_pvalue"],
                        "crossfit_random_loss": sel_stats["crossfit_random_loss"],
                    },
                    "snapshot": snap.to_dict(),
                    "scoring": fin,
                }
                accepted.append(rec)
                counts[phase] += 1
                if checkpoint_path is not None:
                    _append_jsonl(
                        checkpoint_path, {"record_type": "accepted", "position": rec}
                    )
                if progress_cb:
                    elapsed = time.perf_counter() - t0
                    progress_cb(
                        f"[{len(accepted)}/{num_positions}] finalized {phase} "
                        f"(seed={rec['seed']}, turn={rec['turn']}, K={fin['num_moves']}, "
                        f"final_cf_rand={fin['crossfit_random_loss']*100:.2f}%, "
                        f"vf_gain={fin['value_fn_gain_over_random']*100:+.2f}%, "
                        f"elapsed={elapsed:.1f}s)"
                    )

    # Interleave phases so --limit / partial slices remain phase-balanced.
    interleaved = _interleave_by_phase(accepted)
    for idx, rec in enumerate(interleaved, start=1):
        rec["id"] = f"pos_{idx:04d}"

    elapsed_total = time.perf_counter() - t0
    n_acc = max(1, len(interleaved))
    exam: Dict[str, Any] = {
        "schema_version": EXAM_SCHEMA_VERSION,
        "canary": CANARY_STRING,
        "metadata": {
            "prompt_version": PROMPT_VERSION,
            "num_positions": len(interleaved),
            "screen_playouts": screen_playouts,
            "confirm_playouts": confirm_playouts,
            "final_playouts_per_move": final_playouts,
            "screen_alpha": screen_alpha,
            "confirm_alpha": confirm_alpha,
            "min_crossfit_random_loss": min_crossfit_random_loss,
            "rollout_value_fn": rollout_value_fn,
            "redeal_hidden_info": redeal_hidden_info,
            "start_seed": start_seed,
            "last_seed_scanned": next_seed - 1,
            "candidates_scanned": candidates_scanned,
            "screen_passed": screen_passed,
            "confirm_passed": confirm_passed,
            "phase_counts": dict(counts),
            "mean_moves_per_position": round(
                sum(r["scoring"]["num_moves"] for r in interleaved) / n_acc, 2
            ),
            "mean_final_spread": round(
                sum(r["scoring"]["spread"] for r in interleaved) / n_acc, 4
            ),
            "mean_final_crossfit_random_loss": round(
                sum(r["scoring"]["crossfit_random_loss"] for r in interleaved) / n_acc, 4
            ),
            "mean_final_value_fn_gain_over_random": round(
                sum(r["scoring"]["value_fn_gain_over_random"] for r in interleaved) / n_acc, 4
            ),
            "mean_final_value_fn_crossfit_loss": round(
                sum(r["scoring"]["value_fn_crossfit_loss"] for r in interleaved) / n_acc, 4
            ),
            "build_seconds": round(elapsed_total, 2),
        },
        "positions": interleaved,
    }
    exam["metadata"]["exam_hash"] = compute_exam_hash(exam)

    if out_path is not None:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(exam, indent=2), encoding="utf-8", newline="\n")

    if prompts_only_path is not None:
        export_prompts_only(exam, Path(prompts_only_path))

    return exam


def export_prompts_only(exam: Dict[str, Any], path: Path) -> None:
    """Export prompts without hidden snapshots or move scores (safe for public release)."""
    public_doc = {
        "schema_version": exam.get("schema_version"),
        "canary": exam.get("canary", CANARY_STRING),
        "metadata": {
            k: v
            for k, v in exam.get("metadata", {}).items()
            if k in ("prompt_version", "num_positions", "phase_counts", "exam_hash")
        },
        "positions": [
            {
                "id": p["id"],
                "phase": p["phase"],
                "turn": p["turn"],
                "num_moves": p["scoring"]["num_moves"],
                "prompt_version": p.get("prompt_version", PROMPT_VERSION),
                "prompt": p["prompt"],
            }
            for p in exam.get("positions", [])
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(public_doc, indent=2), encoding="utf-8", newline="\n")


def load_exam(path: Path) -> Dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))
