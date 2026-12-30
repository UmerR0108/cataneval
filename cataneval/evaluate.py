"""Exam evaluation runner, caching, budget cap, and metrics aggregation."""

from __future__ import annotations

import json
import math
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .agents import AgentDecision, BaseAgent


def _mean_and_se(values: List[float]) -> tuple[float, float]:
    n = len(values)
    if n == 0:
        return (0.0, 0.0)
    mean = sum(values) / n
    if n == 1:
        return (mean, 0.0)
    var = sum((x - mean) ** 2 for x in values) / (n - 1)
    return (mean, math.sqrt(var / n))


def _load_cache(cache_path: Path) -> Dict[str, Dict[str, Any]]:
    if not cache_path.exists():
        return {}
    cached: Dict[str, Dict[str, Any]] = {}
    with cache_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            cached[row["position_id"]] = row
    return cached


def score_decision(
    position: Dict[str, Any],
    decision: AgentDecision,
    invalid_policy: str = "worst",
) -> Dict[str, Any]:
    """Score one AgentDecision against a position's precomputed move win probabilities.

    invalid_policy:
      - "worst": unparseable/out-of-range moves receive worst legal move's win_prob_loss
      - "random": unparseable/out-of-range moves receive random_expected_loss
    """
    scoring = position["scoring"]
    moves_by_num = {m["move_number"]: m for m in scoring["moves"]}
    chosen_num = decision.move_number

    if chosen_num is not None and chosen_num in moves_by_num:
        chosen = moves_by_num[chosen_num]
        loss = float(chosen["win_prob_loss"])
        wp = float(chosen["win_prob"])
        rank = int(chosen["rank"])
        is_valid = True
        label = chosen["label"]
    else:
        is_valid = False
        if invalid_policy == "random":
            loss = float(scoring["random_expected_loss"])
            wp = float(scoring["mean_win_prob"])
        else:
            loss = float(scoring["spread"])
            wp = float(scoring["worst_win_prob"])
        rank = int(scoring["num_moves"])
        label = "<INVALID>"

    return {
        "position_id": position["id"],
        "phase": position["phase"],
        "turn": position["turn"],
        "num_moves": scoring["num_moves"],
        "chosen_move_number": chosen_num,
        "chosen_label": label,
        "best_move_number": scoring["best_move_number"],
        "valid": is_valid,
        "parse_status": decision.parse_status,
        "win_prob": round(wp, 6),
        "best_win_prob": scoring["best_win_prob"],
        "win_prob_loss": round(loss, 6),
        "rank": rank,
        "top1_match": is_valid and loss <= 1e-9,
        "near_optimal_2pct": is_valid and loss <= 0.02,
        "blunder_10pct": loss >= 0.10,
        "input_tokens": decision.input_tokens,
        "output_tokens": decision.output_tokens,
        "latency_s": round(decision.latency_s, 4),
        "estimated_cost_usd": round(decision.estimated_cost_usd, 6),
        "raw_response": decision.raw_response,
    }


def summarize_results(rows: List[Dict[str, Any]], agent_name: str) -> Dict[str, Any]:
    """Aggregate per-position rows into overall + per-phase benchmark metrics."""
    n = len(rows)
    losses = [r["win_prob_loss"] for r in rows]
    valid_losses = [r["win_prob_loss"] for r in rows if r["valid"]]
    mean_loss, se_loss = _mean_and_se(losses)
    valid_mean_loss, valid_se_loss = _mean_and_se(valid_losses)

    by_phase_rows: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_phase_rows[r["phase"]].append(r)

    by_phase: Dict[str, Any] = {}
    for phase, p_rows in sorted(by_phase_rows.items()):
        p_losses = [x["win_prob_loss"] for x in p_rows]
        p_mean, p_se = _mean_and_se(p_losses)
        by_phase[phase] = {
            "count": len(p_rows),
            "mean_win_prob_loss": round(p_mean, 6),
            "se_win_prob_loss": round(p_se, 6),
            "top1_rate": round(sum(1 for x in p_rows if x["top1_match"]) / len(p_rows), 4),
            "near_optimal_2pct_rate": round(
                sum(1 for x in p_rows if x["near_optimal_2pct"]) / len(p_rows), 4
            ),
            "blunder_10pct_rate": round(
                sum(1 for x in p_rows if x["blunder_10pct"]) / len(p_rows), 4
            ),
            "invalid_rate": round(sum(1 for x in p_rows if not x["valid"]) / len(p_rows), 4),
        }

    return {
        "agent": agent_name,
        "num_positions": n,
        "mean_win_prob_loss": round(mean_loss, 6),
        "se_win_prob_loss": round(se_loss, 6),
        "median_win_prob_loss": round(statistics.median(losses), 6) if losses else 0.0,
        "valid_only_mean_win_prob_loss": round(valid_mean_loss, 6),
        "valid_only_se_win_prob_loss": round(valid_se_loss, 6),
        "top1_rate": round(sum(1 for r in rows if r["top1_match"]) / max(1, n), 4),
        "near_optimal_2pct_rate": round(
            sum(1 for r in rows if r["near_optimal_2pct"]) / max(1, n), 4
        ),
        "blunder_10pct_rate": round(sum(1 for r in rows if r["blunder_10pct"]) / max(1, n), 4),
        "invalid_rate": round(sum(1 for r in rows if not r["valid"]) / max(1, n), 4),
        "total_input_tokens": sum(r["input_tokens"] for r in rows),
        "total_output_tokens": sum(r["output_tokens"] for r in rows),
        "total_latency_s": round(sum(r["latency_s"] for r in rows), 2),
        "total_estimated_cost_usd": round(sum(r["estimated_cost_usd"] for r in rows), 4),
        "by_phase": by_phase,
    }


def evaluate_exam(
    exam: Dict[str, Any],
    agent: BaseAgent,
    limit: Optional[int] = None,
    invalid_policy: str = "worst",
    max_budget_usd: Optional[float] = 50.0,
    cache_path: Optional[Path] = None,
    out_path: Optional[Path] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Evaluate `agent` across an exam, with optional JSONL resume cache and USD budget cap."""
    positions = exam["positions"][:limit] if limit is not None else exam["positions"]
    cached: Dict[str, Dict[str, Any]] = {}
    if cache_path is not None:
        cache_path = Path(cache_path)
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cached = _load_cache(cache_path)

    rows: List[Dict[str, Any]] = []
    spent_usd = 0.0
    stopped_by_budget = False

    for idx, pos in enumerate(positions, start=1):
        pid = pos["id"]
        if pid in cached:
            row = cached[pid]
            rows.append(row)
            spent_usd += float(row.get("estimated_cost_usd", 0.0))
            continue

        if max_budget_usd is not None and spent_usd >= max_budget_usd:
            stopped_by_budget = True
            if progress_cb:
                progress_cb(
                    f"Budget cap reached (${spent_usd:.2f} >= ${max_budget_usd:.2f}) at {idx}/{len(positions)}"
                )
            break

        decision = agent.decide_position(pos)
        row = score_decision(pos, decision, invalid_policy=invalid_policy)
        rows.append(row)
        spent_usd += row["estimated_cost_usd"]

        if cache_path is not None:
            with cache_path.open("a", encoding="utf-8") as cf:
                cf.write(json.dumps(row) + "\n")

        if progress_cb and (idx % 10 == 0 or idx == len(positions)):
            avg_loss = sum(r["win_prob_loss"] for r in rows) / len(rows)
            progress_cb(
                f"[{idx}/{len(positions)}] {agent.name}: avg_loss={avg_loss*100:.2f}% | "
                f"cost=${spent_usd:.3f}"
            )

    summary = summarize_results(rows, agent_name=agent.name)
    summary["stopped_by_budget"] = stopped_by_budget
    summary["invalid_policy"] = invalid_policy

    report = {
        "exam_metadata": exam.get("metadata", {}),
        "summary": summary,
        "results": rows,
    }
    if out_path is not None:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8", newline="\n")
    return report
