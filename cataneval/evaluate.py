"""Exam evaluation runner with safe keyed caching, unbiased metrics, quota pause, and paired bootstrap."""

from __future__ import annotations

import hashlib
import json
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .agents import AgentDecision, BaseAgent, QuotaExhaustedError
from .dataset import compute_exam_hash
from .prompts import PROMPT_VERSION, parse_move_response


def _mean_and_se(values: Sequence[float]) -> Tuple[float, float]:
    n = len(values)
    if n == 0:
        return (0.0, 0.0)
    mean = sum(values) / n
    if n == 1:
        return (mean, 0.0)
    var = sum((x - mean) ** 2 for x in values) / (n - 1)
    return (mean, math.sqrt(var / n))


def bootstrap_mean_ci(
    values: Sequence[float],
    n_resamples: int = 2000,
    seed: int = 0,
    alpha: float = 0.05,
) -> Tuple[float, float]:
    """Percentile bootstrap confidence interval for the mean of `values`."""
    n = len(values)
    if n == 0:
        return (0.0, 0.0)
    if n == 1:
        return (float(values[0]), float(values[0]))
    rng = random.Random(seed)
    means: List[float] = []
    for _ in range(n_resamples):
        total = 0.0
        for _ in range(n):
            total += values[rng.randrange(n)]
        means.append(total / n)
    means.sort()
    lo_idx = max(0, int((alpha / 2.0) * n_resamples))
    hi_idx = min(n_resamples - 1, int((1.0 - alpha / 2.0) * n_resamples))
    return (means[lo_idx], means[hi_idx])


def _prompt_hash(prompt_text: str) -> str:
    return hashlib.sha256(prompt_text.encode("utf-8")).hexdigest()[:16]


def _make_cache_key(
    exam_hash: str,
    position: Dict[str, Any],
    agent: BaseAgent,
) -> str:
    return "|".join(
        [
            exam_hash,
            str(position["id"]),
            _prompt_hash(position["prompt"]),
            agent.name,
            agent.request_params_hash(),
        ]
    )


def _load_raw_cache(cache_path: Path) -> Dict[str, Dict[str, Any]]:
    """Load raw decision cache keyed by full composite key, tolerating a torn last line."""
    if not cache_path.exists():
        return {}
    cached: Dict[str, Dict[str, Any]] = {}
    lines = cache_path.read_text(encoding="utf-8").splitlines()
    for idx, raw in enumerate(lines):
        raw = raw.strip()
        if not raw:
            continue
        try:
            row = json.loads(raw)
        except json.JSONDecodeError:
            if idx == len(lines) - 1:
                break
            raise
        key = row.get("cache_key")
        if key:
            cached[key] = row
    return cached


def _decision_to_cache_entry(cache_key: str, position_id: str, decision: AgentDecision) -> Dict[str, Any]:
    """Store ONLY raw model response & usage — NEVER precomputed scores."""
    return {
        "cache_key": cache_key,
        "position_id": position_id,
        "raw_response": decision.raw_response,
        "parse_status": decision.parse_status,
        "stop_reason": decision.stop_reason,
        "resolved_model": decision.resolved_model,
        "error_message": decision.error_message,
        "input_tokens": decision.input_tokens,
        "output_tokens": decision.output_tokens,
        "thinking_tokens": decision.thinking_tokens,
        "cache_creation_tokens": decision.cache_creation_tokens,
        "cache_read_tokens": decision.cache_read_tokens,
        "latency_s": decision.latency_s,
        "estimated_cost_usd": decision.estimated_cost_usd,
        "list_equiv_cost_usd": decision.list_equiv_cost_usd,
    }


def _decision_from_cache_entry(entry: Dict[str, Any], num_moves: int) -> AgentDecision:
    """Re-parse raw response from cache so parser fixes and new exam scores always apply."""
    raw = str(entry.get("raw_response", ""))
    saved_status = str(entry.get("parse_status", "invalid"))
    if saved_status == "api_error":
        move_num = None
        status = "api_error"
    else:
        parsed = parse_move_response(raw, num_moves)
        move_num = parsed.move_number
        status = parsed.status
        if move_num is None and saved_status in ("truncated", "refusal"):
            status = saved_status
    return AgentDecision(
        move_number=move_num,
        parse_status=status,
        raw_response=raw,
        stop_reason=str(entry.get("stop_reason", "")),
        resolved_model=str(entry.get("resolved_model", "")),
        error_message=str(entry.get("error_message", "")),
        input_tokens=int(entry.get("input_tokens", 0)),
        output_tokens=int(entry.get("output_tokens", 0)),
        thinking_tokens=int(entry.get("thinking_tokens", 0)),
        cache_creation_tokens=int(entry.get("cache_creation_tokens", 0)),
        cache_read_tokens=int(entry.get("cache_read_tokens", 0)),
        latency_s=float(entry.get("latency_s", 0.0)),
        estimated_cost_usd=float(entry.get("estimated_cost_usd", 0.0)),
        list_equiv_cost_usd=float(entry.get("list_equiv_cost_usd", 0.0)),
    )


def score_decision(
    position: Dict[str, Any],
    decision: AgentDecision,
    invalid_policy: str = "random",
) -> Dict[str, Any]:
    """Score one AgentDecision live against a position's current move win probabilities."""
    scoring = position["scoring"]
    moves_by_num = {m["move_number"]: m for m in scoring["moves"]}
    chosen_num = decision.move_number

    if chosen_num is not None and chosen_num in moves_by_num:
        chosen = moves_by_num[chosen_num]
        wp = float(chosen["win_prob"])
        mean_wp = float(scoring["mean_win_prob"])
        gain = float(chosen.get("gain_over_random", wp - mean_wp))
        loss = float(chosen["win_prob_loss"])
        cf_loss = float(chosen.get("crossfit_loss", loss))
        tied_best = bool(chosen.get("statistically_tied_best", loss <= 1e-9))
        rank = int(chosen["rank"])
        is_valid = True
        label = chosen["label"]
    else:
        is_valid = False
        tied_best = False
        rank = int(scoring["num_moves"])
        label = f"<{decision.parse_status.upper()}>"
        if invalid_policy == "worst":
            wp = float(scoring["worst_win_prob"])
            gain = wp - float(scoring["mean_win_prob"])
            loss = float(scoring["spread"])
            cf_loss = max(
                (float(m.get("crossfit_loss", m["win_prob_loss"])) for m in scoring["moves"]),
                default=loss,
            )
        else:
            wp = float(scoring["mean_win_prob"])
            gain = 0.0
            loss = float(scoring["random_expected_loss"])
            cf_loss = float(scoring.get("crossfit_random_loss", loss))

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
        "stop_reason": decision.stop_reason,
        "resolved_model": decision.resolved_model,
        "error_message": decision.error_message,
        "win_prob": round(wp, 6),
        "best_win_prob": scoring["best_win_prob"],
        "gain_over_random": round(gain, 6),
        "crossfit_loss": round(cf_loss, 6),
        "win_prob_loss": round(loss, 6),
        "rank": rank,
        "statistically_tied_best": tied_best,
        "blunder_10pct": is_valid and cf_loss >= 0.10,
        "input_tokens": decision.input_tokens,
        "output_tokens": decision.output_tokens,
        "thinking_tokens": decision.thinking_tokens,
        "cache_creation_tokens": decision.cache_creation_tokens,
        "cache_read_tokens": decision.cache_read_tokens,
        "latency_s": round(decision.latency_s, 4),
        "estimated_cost_usd": round(decision.estimated_cost_usd, 6),
        "list_equiv_cost_usd": round(decision.list_equiv_cost_usd, 6),
        "raw_response": decision.raw_response,
    }


def summarize_results(rows: List[Dict[str, Any]], agent_name: str) -> Dict[str, Any]:
    """Aggregate per-position rows into unbiased headline + diagnostic metrics."""
    n = len(rows)
    gains = [r["gain_over_random"] for r in rows]
    cf_losses = [r["crossfit_loss"] for r in rows]
    naive_losses = [r["win_prob_loss"] for r in rows]
    valid_gains = [r["gain_over_random"] for r in rows if r["valid"]]

    mean_gain, se_gain = _mean_and_se(gains)
    gain_ci_lo, gain_ci_hi = bootstrap_mean_ci(gains, seed=101)
    mean_cf, se_cf = _mean_and_se(cf_losses)
    cf_ci_lo, cf_ci_hi = bootstrap_mean_ci(cf_losses, seed=202)
    mean_naive, se_naive = _mean_and_se(naive_losses)
    v_mean_gain, v_se_gain = _mean_and_se(valid_gains)

    by_phase_rows: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_phase_rows[r["phase"]].append(r)

    by_phase: Dict[str, Any] = {}
    for phase, p_rows in sorted(by_phase_rows.items()):
        p_gains = [x["gain_over_random"] for x in p_rows]
        p_cf = [x["crossfit_loss"] for x in p_rows]
        pg_mean, pg_se = _mean_and_se(p_gains)
        pcf_mean, pcf_se = _mean_and_se(p_cf)
        by_phase[phase] = {
            "count": len(p_rows),
            "mean_gain_over_random": round(pg_mean, 6),
            "se_gain_over_random": round(pg_se, 6),
            "mean_crossfit_loss": round(pcf_mean, 6),
            "se_crossfit_loss": round(pcf_se, 6),
            "statistically_tied_best_rate": round(
                sum(1 for x in p_rows if x["statistically_tied_best"]) / len(p_rows), 4
            ),
            "blunder_10pct_rate": round(
                sum(1 for x in p_rows if x["blunder_10pct"]) / len(p_rows), 4
            ),
            "invalid_rate": round(sum(1 for x in p_rows if not x["valid"]) / len(p_rows), 4),
        }

    resolved_models = sorted({r["resolved_model"] for r in rows if r.get("resolved_model")})

    return {
        "agent": agent_name,
        "resolved_models": resolved_models,
        "prompt_version": PROMPT_VERSION,
        "num_positions": n,
        "mean_gain_over_random": round(mean_gain, 6),
        "se_gain_over_random": round(se_gain, 6),
        "ci95_gain_over_random": [round(gain_ci_lo, 6), round(gain_ci_hi, 6)],
        "mean_crossfit_loss": round(mean_cf, 6),
        "se_crossfit_loss": round(se_cf, 6),
        "ci95_crossfit_loss": [round(cf_ci_lo, 6), round(cf_ci_hi, 6)],
        "median_crossfit_loss": round(statistics.median(cf_losses), 6) if cf_losses else 0.0,
        "mean_naive_loss": round(mean_naive, 6),
        "se_naive_loss": round(se_naive, 6),
        "valid_only_mean_gain_over_random": round(v_mean_gain, 6),
        "valid_only_se_gain_over_random": round(v_se_gain, 6),
        "statistically_tied_best_rate": round(
            sum(1 for r in rows if r["statistically_tied_best"]) / max(1, n), 4
        ),
        "blunder_10pct_rate": round(sum(1 for r in rows if r["blunder_10pct"]) / max(1, n), 4),
        "invalid_rate": round(sum(1 for r in rows if not r["valid"]) / max(1, n), 4),
        "truncated_rate": round(
            sum(1 for r in rows if r["parse_status"] == "truncated") / max(1, n), 4
        ),
        "refusal_rate": round(
            sum(1 for r in rows if r["parse_status"] == "refusal") / max(1, n), 4
        ),
        "api_error_rate": round(
            sum(1 for r in rows if r["parse_status"] == "api_error") / max(1, n), 4
        ),
        "total_input_tokens": sum(r["input_tokens"] for r in rows),
        "total_output_tokens": sum(r["output_tokens"] for r in rows),
        "total_thinking_tokens": sum(r["thinking_tokens"] for r in rows),
        "total_cache_creation_tokens": sum(r.get("cache_creation_tokens", 0) for r in rows),
        "total_cache_read_tokens": sum(r.get("cache_read_tokens", 0) for r in rows),
        "total_latency_s": round(sum(r["latency_s"] for r in rows), 2),
        "total_estimated_cost_usd": round(sum(r["estimated_cost_usd"] for r in rows), 4),
        "total_list_equiv_cost_usd": round(sum(r.get("list_equiv_cost_usd", 0.0) for r in rows), 4),
        "by_phase": by_phase,
    }


def compare_reports(
    report_a: Dict[str, Any],
    report_b: Dict[str, Any],
    metric: str = "gain_over_random",
    n_resamples: int = 4000,
    seed: int = 0,
) -> Dict[str, Any]:
    """Paired bootstrap comparison of two evaluation reports over shared position IDs."""
    rows_a = {r["position_id"]: r for r in report_a["results"]}
    rows_b = {r["position_id"]: r for r in report_b["results"]}
    shared = sorted(set(rows_a.keys()) & set(rows_b.keys()))
    if not shared:
        raise ValueError("No overlapping position_ids between reports")

    diffs = [float(rows_a[pid][metric]) - float(rows_b[pid][metric]) for pid in shared]
    mean_diff, se_diff = _mean_and_se(diffs)
    ci_lo, ci_hi = bootstrap_mean_ci(diffs, n_resamples=n_resamples, seed=seed)

    rng = random.Random(seed + 1)
    n = len(diffs)
    centered = [d - mean_diff for d in diffs]
    ge_count = 0
    for _ in range(n_resamples):
        boot = sum(centered[rng.randrange(n)] for _ in range(n)) / n
        if abs(boot) >= abs(mean_diff):
            ge_count += 1
    p_val = (1 + ge_count) / (1 + n_resamples)

    return {
        "agent_a": report_a["summary"]["agent"],
        "agent_b": report_b["summary"]["agent"],
        "metric": metric,
        "shared_positions": n,
        "mean_diff_a_minus_b": round(mean_diff, 6),
        "se_diff": round(se_diff, 6),
        "ci95": [round(ci_lo, 6), round(ci_hi, 6)],
        "p_value": round(p_val, 6),
        "significant_at_05": bool(ci_lo > 0.0 or ci_hi < 0.0),
    }


def evaluate_exam(
    exam: Dict[str, Any],
    agent: BaseAgent,
    limit: Optional[int] = None,
    invalid_policy: str = "random",
    max_budget_usd: Optional[float] = 50.0,
    cache_path: Optional[Path] = None,
    out_path: Optional[Path] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Evaluate `agent` across an exam with safe keyed raw caching, budget cap, and quota pause."""
    all_positions = exam["positions"]
    positions = all_positions[:limit] if limit is not None else all_positions
    exam_hash = exam.get("metadata", {}).get("exam_hash") or compute_exam_hash(exam)

    cached: Dict[str, Dict[str, Any]] = {}
    if cache_path is not None:
        cache_path = Path(cache_path)
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cached = _load_raw_cache(cache_path)

    rows: List[Dict[str, Any]] = []
    spent_usd = 0.0
    stopped_by_budget = False
    stopped_by_quota = False
    quota_message = ""

    for idx, pos in enumerate(positions, start=1):
        pid = pos["id"]
        num_moves = int(pos["scoring"]["num_moves"])
        ckey = _make_cache_key(exam_hash, pos, agent)

        if ckey in cached:
            decision = _decision_from_cache_entry(cached[ckey], num_moves=num_moves)
            row = score_decision(pos, decision, invalid_policy=invalid_policy)
            rows.append(row)
            spent_usd += row["estimated_cost_usd"]
            continue

        if max_budget_usd is not None and spent_usd >= max_budget_usd:
            stopped_by_budget = True
            if progress_cb:
                progress_cb(
                    f"Budget cap reached (${spent_usd:.2f} >= ${max_budget_usd:.2f}) at {idx}/{len(positions)}"
                )
            break

        try:
            decision = agent.decide_position(pos)
        except QuotaExhaustedError as qerr:
            stopped_by_quota = True
            quota_message = str(qerr)
            if progress_cb:
                progress_cb(
                    f"Quota/rate limit reached at {idx}/{len(positions)} — pausing cleanly (cached {len(rows)} positions): {quota_message[:200]}"
                )
            break
        except Exception as exc:
            decision = AgentDecision(
                move_number=None,
                parse_status="api_error",
                raw_response="",
                stop_reason="api_error",
                resolved_model="",
                error_message=f"{type(exc).__name__}: {exc}",
            )

        row = score_decision(pos, decision, invalid_policy=invalid_policy)
        rows.append(row)
        spent_usd += row["estimated_cost_usd"]

        if cache_path is not None and decision.parse_status != "api_error":
            entry = _decision_to_cache_entry(ckey, pid, decision)
            with cache_path.open("a", encoding="utf-8", newline="\n") as cf:
                cf.write(json.dumps(entry) + "\n")

        if progress_cb and (idx % 5 == 0 or idx == len(positions)):
            avg_gain = sum(r["gain_over_random"] for r in rows) / len(rows)
            avg_cf = sum(r["crossfit_loss"] for r in rows) / len(rows)
            progress_cb(
                f"[{idx}/{len(positions)}] {agent.name}: gain={avg_gain*100:+.2f}% | "
                f"cf_loss={avg_cf*100:.2f}% | cost=${spent_usd:.4f}"
            )

    summary = summarize_results(rows, agent_name=agent.name)
    summary["exam_hash"] = exam_hash
    summary["request_params"] = agent.request_params()
    summary["stopped_by_budget"] = stopped_by_budget
    summary["stopped_by_quota"] = stopped_by_quota
    summary["quota_message"] = quota_message
    summary["complete"] = (
        (len(rows) == len(all_positions)) and not stopped_by_budget and not stopped_by_quota
    )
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


def _alt_to_orig_move_map(position: Dict[str, Any]) -> Dict[int, int]:
    """Map 1-based move numbers in order_variant=1 back to 1-based move numbers in order_variant=0."""
    from .replay import GameSnapshot, replay_snapshot, shuffled_actions_for_position

    snap = GameSnapshot.from_dict(position["snapshot"])
    game = replay_snapshot(snap)
    acts0 = shuffled_actions_for_position(
        game.playable_actions,
        game_seed=snap.seed,
        action_index=len(snap.action_records),
        order_variant=int(position["scoring"].get("order_variant", 0)),
    )
    acts1 = shuffled_actions_for_position(
        game.playable_actions,
        game_seed=snap.seed,
        action_index=len(snap.action_records),
        order_variant=1,
    )
    idx0_by_act = {act: i + 1 for i, act in enumerate(acts0)}
    return {i + 1: idx0_by_act[act] for i, act in enumerate(acts1)}


def evaluate_order_bias(
    exam: Dict[str, Any],
    agent: BaseAgent,
    baseline_report: Dict[str, Any],
    limit: int = 50,
    invalid_policy: str = "random",
    max_budget_usd: Optional[float] = 10.0,
    cache_path: Optional[Path] = None,
    out_path: Optional[Path] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Evaluate an agent on `prompt_alt_order` (order_variant=1) and compare against order_variant=0."""
    positions = exam["positions"][:limit]
    exam_hash = exam.get("metadata", {}).get("exam_hash") or compute_exam_hash(exam)
    base_by_id = {r["position_id"]: r for r in baseline_report["results"]}

    cached: Dict[str, Dict[str, Any]] = {}
    if cache_path is not None:
        cache_path = Path(cache_path)
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cached = _load_raw_cache(cache_path)

    alt_rows: List[Dict[str, Any]] = []
    diffs: List[float] = []
    agreements = 0
    both_valid = 0
    spent_usd = 0.0
    pos_frac_0: List[float] = []
    pos_frac_1: List[float] = []

    for idx, pos in enumerate(positions, start=1):
        pid = pos["id"]
        alt_prompt = pos.get("prompt_alt_order")
        if not alt_prompt:
            raise ValueError(f"Position {pid} has no prompt_alt_order")
        alt_pos = dict(pos)
        alt_pos["prompt"] = alt_prompt
        num_moves = int(pos["scoring"]["num_moves"])
        ckey = _make_cache_key(exam_hash + ":alt1", alt_pos, agent)

        if ckey in cached:
            decision = _decision_from_cache_entry(cached[ckey], num_moves=num_moves)
        else:
            if max_budget_usd is not None and spent_usd >= max_budget_usd:
                break
            try:
                decision = agent.decide_position(alt_pos)
            except QuotaExhaustedError:
                break
            except Exception as exc:
                decision = AgentDecision(
                    move_number=None,
                    parse_status="api_error",
                    error_message=f"{type(exc).__name__}: {exc}",
                )
            if cache_path is not None and decision.parse_status != "api_error":
                with cache_path.open("a", encoding="utf-8", newline="\n") as cf:
                    cf.write(json.dumps(_decision_to_cache_entry(ckey, pid, decision)) + "\n")

        spent_usd += decision.estimated_cost_usd
        alt_move_num = decision.move_number
        mapping = _alt_to_orig_move_map(pos)
        mapped_move = mapping.get(alt_move_num) if alt_move_num is not None else None
        mapped_decision = AgentDecision(
            move_number=mapped_move,
            parse_status=decision.parse_status,
            raw_response=decision.raw_response,
            stop_reason=decision.stop_reason,
            resolved_model=decision.resolved_model,
            error_message=decision.error_message,
            input_tokens=decision.input_tokens,
            output_tokens=decision.output_tokens,
            thinking_tokens=decision.thinking_tokens,
            latency_s=decision.latency_s,
            estimated_cost_usd=decision.estimated_cost_usd,
        )
        row1 = score_decision(pos, mapped_decision, invalid_policy=invalid_policy)
        row1["alt_order_chosen_number"] = alt_move_num
        alt_rows.append(row1)

        row0 = base_by_id.get(pid)
        if row0 is not None:
            diffs.append(float(row0["gain_over_random"]) - float(row1["gain_over_random"]))
            if row0["valid"] and row1["valid"]:
                both_valid += 1
                if row0["chosen_move_number"] == row1["chosen_move_number"]:
                    agreements += 1
                if num_moves > 1:
                    pos_frac_0.append((row0["chosen_move_number"] - 1) / (num_moves - 1))
                    pos_frac_1.append((alt_move_num - 1) / (num_moves - 1))

        if progress_cb and (idx % 10 == 0 or idx == len(positions)):
            agree_pct = (agreements / max(1, both_valid)) * 100.0
            progress_cb(
                f"[{idx}/{len(positions)}] order-bias {agent.name}: "
                f"action_agreement={agree_pct:.1f}% | cost=${spent_usd:.4f}"
            )

    mean_diff, se_diff = _mean_and_se(diffs)
    ci_lo, ci_hi = bootstrap_mean_ci(diffs, seed=303)
    s1 = summarize_results(alt_rows, agent_name=agent.name)
    matched_0 = [base_by_id[r["position_id"]] for r in alt_rows if r["position_id"] in base_by_id]
    s0 = summarize_results(matched_0, agent_name=baseline_report["summary"]["agent"])

    report = {
        "agent": agent.name,
        "exam_hash": exam_hash,
        "num_positions": len(alt_rows),
        "both_valid": both_valid,
        "exact_action_agreement_rate": round(agreements / max(1, both_valid), 4),
        "mean_gain_order0": s0["mean_gain_over_random"],
        "mean_gain_order1": s1["mean_gain_over_random"],
        "mean_diff_order0_minus_order1": round(mean_diff, 6),
        "se_diff": round(se_diff, 6),
        "ci95_diff": [round(ci_lo, 6), round(ci_hi, 6)],
        "significant_order_bias_at_05": bool(ci_lo > 0.0 or ci_hi < 0.0),
        "mean_chosen_list_position_order0": round(sum(pos_frac_0) / max(1, len(pos_frac_0)), 4),
        "mean_chosen_list_position_order1": round(sum(pos_frac_1) / max(1, len(pos_frac_1)), 4),
        "estimated_cost_usd": round(spent_usd, 4),
        "alt_results": alt_rows,
    }
    if out_path is not None:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8", newline="\n")
    return report
