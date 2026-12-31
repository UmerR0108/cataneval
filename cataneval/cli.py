"""Command-line interface for CatanEval v1."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

import click
from rich.console import Console
from rich.table import Table

from catanatron.game import Game

from .agents import create_agent
from .dataset import build_exam, load_exam
from .evaluate import compare_reports, evaluate_exam, evaluate_order_bias
from .render import render_position
from .replay import check_hash_seed, make_default_players

console = Console()


def _slug(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", text).strip("_")


@click.group()
def main() -> None:
    """CatanEval v1 — 300-position Catan decision benchmark for LLMs."""


@main.command("render-sample")
@click.option("--seed", default=3, type=int, help="Game seed.")
@click.option("--min-turns", default=35, type=int, help="Advance until at least this many turns.")
@click.option("--min-moves", default=5, type=int, help="Require at least this many legal moves.")
@click.option("--order-variant", default=0, type=int, help="Deterministic move-shuffle variant (0 or 1).")
def render_sample(seed: int, min_turns: int, min_moves: int, order_variant: int) -> None:
    """Render a sample mid-game position as seen by an LLM."""
    if not check_hash_seed():
        console.print("[yellow]Warning: PYTHONHASHSEED=0 is not set; game may not be reproducible.[/yellow]")
    game = Game(make_default_players(), seed=seed)
    while (
        game.winning_color() is None
        and (game.state.num_turns < min_turns or len(game.playable_actions) < min_moves)
    ):
        game.play_tick()
    text, _ = render_position(game, shuffle_moves=True, order_variant=order_variant)
    click.echo(text)


@main.command("build-exam")
@click.option("--positions", default=300, type=int, help="Total number of exam positions.")
@click.option("--screen-playouts", default=16, type=int, help="Stage 1 screening playouts per move.")
@click.option("--confirm-playouts", default=32, type=int, help="Stage 2 confirmation playouts per move.")
@click.option("--final-playouts", default=128, type=int, help="Stage 3 fresh-seed final playouts per move.")
@click.option("--screen-alpha", default=0.25, type=float, help="Stage 1 permutation p-value threshold.")
@click.option("--confirm-alpha", default=0.05, type=float, help="Stage 2 combined permutation p-value threshold.")
@click.option(
    "--min-cf-random-loss",
    default=0.03,
    type=float,
    help="Minimum cross-fit random loss (effect size) to accept in Stage 2.",
)
@click.option("--start-seed", default=1000, type=int, help="Starting game seed.")
@click.option("--workers", default=None, type=int, help="Parallel worker processes.")
@click.option("--out", "out_path", default="data/exam_v1.json", type=click.Path(), help="Output exam JSON.")
@click.option(
    "--prompts-out",
    "prompts_out",
    default=None,
    type=click.Path(),
    help="Optional public prompts-only JSON path (strips hidden snapshots & scores).",
)
@click.option(
    "--checkpoint",
    "checkpoint_path",
    default=None,
    type=click.Path(),
    help="Optional JSONL checkpoint file for pause/resume (defaults to <out>.jsonl).",
)
@click.option("--allow-unseeded-hash", is_flag=True, help="Allow running without PYTHONHASHSEED=0.")
def build_exam_cmd(
    positions: int,
    screen_playouts: int,
    confirm_playouts: int,
    final_playouts: int,
    screen_alpha: float,
    confirm_alpha: float,
    min_cf_random_loss: float,
    start_seed: int,
    workers: Optional[int],
    out_path: str,
    prompts_out: Optional[str],
    checkpoint_path: Optional[str],
    allow_unseeded_hash: bool,
) -> None:
    """Build (or resume) a stratified CatanEval v1 exam dataset via three-stage selection."""
    out = Path(out_path)
    ckpt = Path(checkpoint_path) if checkpoint_path else out.with_suffix(".jsonl")
    exam = build_exam(
        num_positions=positions,
        screen_playouts=screen_playouts,
        confirm_playouts=confirm_playouts,
        final_playouts=final_playouts,
        screen_alpha=screen_alpha,
        confirm_alpha=confirm_alpha,
        min_crossfit_random_loss=min_cf_random_loss,
        start_seed=start_seed,
        max_workers=workers,
        out_path=out,
        prompts_only_path=Path(prompts_out) if prompts_out else None,
        checkpoint_path=ckpt,
        strict_hash_seed=not allow_unseeded_hash,
        progress_cb=lambda msg: console.print(msg),
    )
    meta = exam["metadata"]
    console.print(f"\n[bold green]Saved {meta['num_positions']} positions to {out}[/bold green]")
    console.print(json.dumps(meta, indent=2))


@main.command("eval")
@click.option("--exam", "exam_path", required=True, type=click.Path(exists=True), help="Path to exam JSON.")
@click.option(
    "--agent",
    "agent_spec",
    required=True,
    help="Agent spec (random, first_legal, value_fn, claude-code:<m>, anthropic:<m>, openai:<m>, openrouter:<m>, gemini:<m>, ollama:<m>).",
)
@click.option("--limit", default=None, type=int, help="Evaluate only the first N positions.")
@click.option("--seed", default=0, type=int, help="Random seed for stochastic baselines.")
@click.option("--max-tokens", default=2048, type=int, help="Max output/completion tokens for LLM agents.")
@click.option("--temperature", default=None, type=float, help="Optional sampling temperature.")
@click.option("--effort", default=None, type=str, help="Optional reasoning effort (low/medium/high).")
@click.option("--input-cost-per-m", default=None, type=float, help="Override input USD per 1M tokens.")
@click.option("--output-cost-per-m", default=None, type=float, help="Override output USD per 1M tokens.")
@click.option("--free-tier", is_flag=True, help="Free-tier mode ($0 cost; pauses cleanly on HTTP 429 quota limits).")
@click.option("--batch-pricing", is_flag=True, help="Apply 50% OpenAI/Anthropic Batch API discount to cost estimates.")
@click.option("--min-interval-s", default=0.0, type=float, help="Minimum seconds between API calls (for free-tier RPM).")
@click.option("--allow-unpriced", is_flag=True, help="Allow unpriced cloud models ($0 cost tracking).")
@click.option(
    "--invalid-policy",
    default="random",
    type=click.Choice(["random", "worst"]),
    help="Score assigned to invalid/truncated/error responses.",
)
@click.option("--max-budget-usd", default=50.0, type=float, help="Hard USD budget cap.")
@click.option("--cache", "cache_path", default=None, type=click.Path(), help="Raw response JSONL cache.")
@click.option("--no-cache", is_flag=True, help="Disable default response caching.")
@click.option("--out", "out_path", default=None, type=click.Path(), help="Output results JSON.")
def eval_cmd(
    exam_path: str,
    agent_spec: str,
    limit: Optional[int],
    seed: int,
    max_tokens: int,
    temperature: Optional[float],
    effort: Optional[str],
    input_cost_per_m: Optional[float],
    output_cost_per_m: Optional[float],
    free_tier: bool,
    batch_pricing: bool,
    min_interval_s: float,
    allow_unpriced: bool,
    invalid_policy: str,
    max_budget_usd: float,
    cache_path: Optional[str],
    no_cache: bool,
    out_path: Optional[str],
) -> None:
    """Evaluate a baseline or LLM agent on a CatanEval exam."""
    exam = load_exam(Path(exam_path))
    agent = create_agent(
        agent_spec,
        seed=seed,
        max_tokens=max_tokens,
        temperature=temperature,
        effort=effort,
        input_cost_per_m=input_cost_per_m,
        output_cost_per_m=output_cost_per_m,
        allow_unpriced=allow_unpriced,
        free_tier=free_tier,
        batch_pricing=batch_pricing,
        min_interval_s=min_interval_s,
    )
    resolved_cache: Optional[Path] = None
    if not no_cache:
        if cache_path:
            resolved_cache = Path(cache_path)
        elif ":" in agent_spec and not agent_spec.startswith("value_fn"):
            resolved_cache = Path("results") / f"cache_{_slug(agent.name)}.jsonl"

    report = evaluate_exam(
        exam=exam,
        agent=agent,
        limit=limit,
        invalid_policy=invalid_policy,
        max_budget_usd=max_budget_usd,
        cache_path=resolved_cache,
        out_path=Path(out_path) if out_path else None,
        progress_cb=lambda msg: console.print(msg),
    )
    s = report["summary"]
    status_tag = ""
    if s.get("stopped_by_quota"):
        status_tag = " [PAUSED ON QUOTA — RESUME LATER]"
    elif not s["complete"]:
        status_tag = " [INCOMPLETE — DO NOT RANK]"

    table = Table(title=f"CatanEval Results: {s['agent']}{status_tag}")
    table.add_column("Metric")
    table.add_column("Value", justify="right")
    table.add_row("Positions", str(s["num_positions"]))
    g_lo, g_hi = s["ci95_gain_over_random"]
    table.add_row(
        "Gain Over Random (Primary)",
        f"{s['mean_gain_over_random']*100:+.2f}% (95% CI [{g_lo*100:+.2f}%, {g_hi*100:+.2f}%])",
    )
    cf_lo, cf_hi = s["ci95_crossfit_loss"]
    table.add_row(
        "Cross-Fit Loss (Secondary)",
        f"{s['mean_crossfit_loss']*100:.2f}% (95% CI [{cf_lo*100:.2f}%, {cf_hi*100:.2f}%])",
    )
    table.add_row("Statistically Tied Best", f"{s['statistically_tied_best_rate']*100:.1f}%")
    table.add_row("Blunder Rate (>=10% cf)", f"{s['blunder_10pct_rate']*100:.1f}%")
    table.add_row(
        "Invalid / Trunc / Error",
        f"{s['invalid_rate']*100:.1f}% / {s['truncated_rate']*100:.1f}% / {s['api_error_rate']*100:.1f}%",
    )
    table.add_row(
        "Tokens (in/out/think)",
        f"{s['total_input_tokens']:,} / {s['total_output_tokens']:,} / {s['total_thinking_tokens']:,}",
    )
    if s.get("total_list_equiv_cost_usd", 0.0) > 0:
        table.add_row(
            "Cost (Cash / Plan List-Equiv)",
            f"${s['total_estimated_cost_usd']:.4f} / ${s['total_list_equiv_cost_usd']:.4f}",
        )
    else:
        table.add_row("Estimated Cost", f"${s['total_estimated_cost_usd']:.4f}")
    console.print(table)

    phase_table = Table(title="Per-Phase Breakdown")
    phase_table.add_column("Phase")
    phase_table.add_column("N", justify="right")
    phase_table.add_column("Gain vs Rand", justify="right")
    phase_table.add_column("Cross-Fit Loss", justify="right")
    phase_table.add_column("Tied Best", justify="right")
    for phase, stats in s["by_phase"].items():
        phase_table.add_row(
            phase,
            str(stats["count"]),
            f"{stats['mean_gain_over_random']*100:+.2f}% ± {stats['se_gain_over_random']*100:.2f}%",
            f"{stats['mean_crossfit_loss']*100:.2f}% ± {stats['se_crossfit_loss']*100:.2f}%",
            f"{stats['statistically_tied_best_rate']*100:.1f}%",
        )
    console.print(phase_table)


@main.command("compare")
@click.argument("report_a", type=click.Path(exists=True))
@click.argument("report_b", type=click.Path(exists=True))
@click.option(
    "--metric",
    default="gain_over_random",
    type=click.Choice(["gain_over_random", "crossfit_loss"]),
)
def compare_cmd(report_a: str, report_b: str, metric: str) -> None:
    """Paired bootstrap significance comparison between two saved eval result JSONs."""
    a = json.loads(Path(report_a).read_text(encoding="utf-8"))
    b = json.loads(Path(report_b).read_text(encoding="utf-8"))
    res = compare_reports(a, b, metric=metric)
    console.print(json.dumps(res, indent=2))


@main.command("check-order-bias")
@click.option("--exam", "exam_path", required=True, type=click.Path(exists=True))
@click.option("--baseline", "baseline_path", required=True, type=click.Path(exists=True), help="Saved order_variant=0 results JSON.")
@click.option("--agent", "agent_spec", required=True)
@click.option("--limit", default=50, type=int)
@click.option("--max-tokens", default=2048, type=int)
@click.option("--effort", default=None, type=str)
@click.option("--max-budget-usd", default=10.0, type=float)
@click.option("--cache", "cache_path", default=None, type=click.Path())
@click.option("--out", "out_path", default=None, type=click.Path())
def check_order_bias_cmd(
    exam_path: str,
    baseline_path: str,
    agent_spec: str,
    limit: int,
    max_tokens: int,
    effort: Optional[str],
    max_budget_usd: float,
    cache_path: Optional[str],
    out_path: Optional[str],
) -> None:
    """Measure move-order sensitivity by re-running an agent on prompt_alt_order."""
    exam = load_exam(Path(exam_path))
    baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
    agent = create_agent(agent_spec, max_tokens=max_tokens, effort=effort)
    report = evaluate_order_bias(
        exam=exam,
        agent=agent,
        baseline_report=baseline,
        limit=limit,
        max_budget_usd=max_budget_usd,
        cache_path=Path(cache_path) if cache_path else None,
        out_path=Path(out_path) if out_path else None,
        progress_cb=lambda msg: console.print(msg),
    )
    console.print(json.dumps({k: v for k, v in report.items() if k != "alt_results"}, indent=2))


@main.command("validate-policy")
@click.option("--exam", "exam_path", required=True, type=click.Path(exists=True))
@click.option("--policy", default="contender", type=click.Choice(["base", "contender"]), help="Second rollout policy.")
@click.option("--playouts", default=64, type=int, help="Paired playouts per move under the second policy.")
@click.option("--limit", default=None, type=int, help="Validate only the first N positions.")
@click.option("--workers", default=16, type=int, help="Parallel worker processes.")
@click.option("--out", "out_path", default=None, type=click.Path(), help="Optional JSON report path.")
def validate_policy_cmd(
    exam_path: str,
    policy: str,
    playouts: int,
    limit: Optional[int],
    workers: int,
    out_path: Optional[str],
) -> None:
    """Re-score exam positions under a second rollout policy and report rank correlation."""
    from .replay import GameSnapshot
    from .scorer import score_position, spearman_rank_corr

    exam = load_exam(Path(exam_path))
    positions = exam["positions"][:limit] if limit is not None else exam["positions"]
    rows = []
    for idx, pos in enumerate(positions, start=1):
        snap = GameSnapshot.from_dict(pos["snapshot"])
        alt = score_position(
            snap,
            num_playouts=playouts,
            namespace=f"validate_{policy}",
            rollout_value_fn=policy,
            redeal_hidden_info=bool(pos["scoring"].get("redeal_hidden_info", True)),
            order_variant=int(pos["scoring"].get("order_variant", 0)),
            max_workers=workers,
        )
        base_wps = [m["win_prob"] for m in pos["scoring"]["moves"]]
        alt_wps = [m["win_prob"] for m in alt["moves"]]
        rho = spearman_rank_corr(base_wps, alt_wps)
        base_best_idx = int(pos["scoring"]["best_move_number"]) - 1
        alt_loss_of_base_best = float(alt["moves"][base_best_idx]["crossfit_loss"])
        rows.append(
            {
                "position_id": pos["id"],
                "phase": pos["phase"],
                "num_moves": len(base_wps),
                "spearman_rho": round(rho, 4),
                "base_best": pos["scoring"]["best_move_number"],
                "alt_best": alt["best_move_number"],
                "alt_cf_loss_of_base_best": round(alt_loss_of_base_best, 4),
            }
        )
        console.print(
            f"[{idx}/{len(positions)}] {pos['id']} ({pos['phase']}, K={len(base_wps)}): "
            f"spearman={rho:+.3f}, alt_cf_loss(base_best)={alt_loss_of_base_best*100:.2f}%"
        )

    mean_rho = sum(r["spearman_rho"] for r in rows) / max(1, len(rows))
    mean_cross_loss = sum(r["alt_cf_loss_of_base_best"] for r in rows) / max(1, len(rows))
    summary = {
        "exam": str(exam_path),
        "second_policy": policy,
        "playouts": playouts,
        "num_positions": len(rows),
        "mean_spearman_rho": round(mean_rho, 4),
        "mean_alt_cf_loss_of_base_best": round(mean_cross_loss, 4),
        "low_agreement_positions": [r["position_id"] for r in rows if r["spearman_rho"] < 0.3],
        "positions": rows,
    }
    console.print(json.dumps({k: v for k, v in summary.items() if k != "positions"}, indent=2))
    if out_path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(summary, indent=2), encoding="utf-8", newline="\n")


@main.command("arena")
@click.option(
    "--seats",
    required=True,
    help="Comma-separated list of 4 agent specs (e.g. trade_value_fn,trade_value_fn,value_fn,random).",
)
@click.option("--blocks", default=1, type=int, help="Number of 4-game Williams-square blocks.")
@click.option("--start-seed", default=5000, type=int, help="Starting board seed.")
@click.option("--trading/--no-trading", default=True, help="Enable or disable domestic player trading.")
@click.option(
    "--counter-offers/--no-counter-offers",
    default=False,
    help="Enable v2.1 single-round counter-offers (requires --trading).",
)
@click.option("--chat/--no-chat", default=False, help="Enable v2.1 sanitized table-talk chat.")
@click.option("--notes/--no-notes", default=False, help="Enable v2.1 private scratchpad notes.")
@click.option("--max-offers", default=2, type=int, help="Max domestic trade offers per turn.")
@click.option("--max-cards", default=4, type=int, help="Max cards per side in a domestic trade.")
@click.option("--max-turns", default=250, type=int, help="Turn safety cap per game.")
@click.option("--max-tokens", default=4096, type=int, help="Max output tokens per LLM call.")
@click.option("--effort", default=None, type=str, help="Optional reasoning effort (non-Gemini providers).")
@click.option("--free-tier", is_flag=True)
@click.option("--min-interval-s", default=0.0, type=float, help="Minimum seconds between Gemini calls.")
@click.option("--allow-unpriced", is_flag=True)
@click.option(
    "--ollama-num-ctx",
    default=None,
    type=click.IntRange(min=1),
    help="Explicit Ollama context length (uses native /api/chat when set, e.g. 16384).",
)
@click.option(
    "--bot-propose-margin",
    default=15.0,
    type=float,
    help="Minimum heuristic delta for trade_value_fn to propose a trade.",
)
@click.option(
    "--bot-counter-margin",
    default=12.0,
    type=float,
    help="Minimum heuristic delta for trade_value_fn to make a counter-offer (v2.1).",
)
@click.option("--max-budget-usd", default=50.0, type=float, help="Pre-call worst-case USD budget cap.")
@click.option(
    "--out",
    "out_dir",
    default="results/v2_arena",
    type=click.Path(),
    help="Output directory (manifest-checked; supports exact mid-game resume).",
)
def arena_cmd(
    seats: str,
    blocks: int,
    start_seed: int,
    trading: bool,
    counter_offers: bool,
    chat: bool,
    notes: bool,
    max_offers: int,
    max_cards: int,
    max_turns: int,
    max_tokens: int,
    effort: Optional[str],
    free_tier: bool,
    min_interval_s: float,
    allow_unpriced: bool,
    ollama_num_ctx: Optional[int],
    bot_propose_margin: float,
    bot_counter_margin: float,
    max_budget_usd: float,
    out_dir: str,
) -> None:
    """Run CatanEval v2.0/v2.1 4-player Williams-square arena blocks."""
    from .arena import run_williams_arena

    specs = [s.strip() for s in seats.split(",") if s.strip()]
    if len(specs) != 4:
        raise click.BadParameter("--seats must contain exactly 4 comma-separated agent specs")
    if counter_offers and not trading:
        raise click.BadParameter("--counter-offers cannot be enabled with --no-trading")

    report = run_williams_arena(
        agent_specs=specs,
        num_blocks=blocks,
        start_seed=start_seed,
        enable_trading=trading,
        max_offers_per_turn=max_offers,
        max_cards_per_side=max_cards,
        max_turns=max_turns,
        max_tokens=max_tokens,
        effort=effort,
        free_tier=free_tier,
        min_interval_s=min_interval_s,
        allow_unpriced=allow_unpriced,
        bot_propose_margin=bot_propose_margin,
        bot_counter_margin=bot_counter_margin,
        enable_counter_offers=counter_offers,
        enable_chat=chat,
        enable_notes=notes,
        ollama_num_ctx=ollama_num_ctx,
        max_budget_usd=max_budget_usd,
        out_dir=Path(out_dir),
        progress_cb=lambda msg: console.print(msg),
    )
    s = report["summary"]
    tag = "" if s["complete"] else f" [PAUSED: {s.get('paused_reason', 'incomplete')}]"
    flags = f"trading={trading}"
    if counter_offers or chat or notes:
        flags += f", counters={counter_offers}, chat={chat}, notes={notes}"
    table = Table(
        title=(
            f"CatanEval v2 Arena ({s['complete_blocks']} complete blocks / "
            f"{s['complete_games']} games, {flags}){tag}"
        )
    )
    table.add_column("Agent")
    table.add_column("Win %", justify="right")
    table.add_column("Mean VP", justify="right")
    table.add_column("Mean Place", justify="right")
    table.add_column("Offers/G", justify="right")
    table.add_column("Trades O/P", justify="right")
    if counter_offers:
        table.add_column("Ctrs/G", justify="right")
    table.add_column("Calls/G", justify="right")
    table.add_column("Cost $", justify="right")
    for row in s["standings"]:
        se_w = row["block_se_win_rate"]
        win_str = f"{row['win_rate']*100:.1f}% ± {se_w*100:.1f}%" if se_w is not None else f"{row['win_rate']*100:.1f}% (n/a)"
        cells = [
            row["agent"],
            win_str,
            f"{row['mean_vp']:.2f}",
            f"{row['mean_placement']:.2f}",
            f"{row['offers_per_game']:.1f}",
            f"{row['trades_as_offerer_per_game']:.1f}/{row['trades_as_partner_per_game']:.1f}",
        ]
        if counter_offers:
            cells.append(f"{row['counters_per_game']:.1f}")
        cells.extend([f"{row['calls_per_game']:.1f}", f"${row['total_cost_usd']:.3f}"])
        table.add_row(*cells)
    console.print(table)
    console.print(
        f"Summary: completed_games={s['all_completed_games']}, partial_in_progress={s['partial_games_in_progress']}, "
        f"truncated={s['truncated_games']}, invalid_moves={s['total_invalid_moves']}, "
        f"invalid_trades={s['total_invalid_trades']}, truncations={s['all_calls_truncations']}, "
        f"total_spend=${s['all_calls_cost_usd']:.4f} (list_equiv=${s['all_calls_list_equiv_cost_usd']:.4f})"
    )


@main.command("export-replay")
@click.argument("arena_dir", type=click.Path(exists=True, file_okay=False))
@click.option("--out", "html_out", default=None, type=click.Path(), help="Output HTML file path.")
@click.option("--game-id", default=None, type=str, help="Optional single game_id to export.")
@click.option(
    "--include-notes/--no-notes",
    default=True,
    help="Include private scratchpad notes in the HTML payload (use --no-notes to strip them before sharing).",
)
def export_replay_cmd(
    arena_dir: str, html_out: Optional[str], game_id: Optional[str], include_notes: bool
) -> None:
    """Export an arena run directory to a self-contained HTML negotiation & VP replay viewer."""
    from .viewer import export_replay_html

    src = Path(arena_dir)
    dst = Path(html_out) if html_out else (src / "replay.html")
    try:
        written = export_replay_html(src, dst, game_id=game_id, include_notes=include_notes)
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    console.print(f"Exported interactive replay viewer to {written}")


@main.command("inspect")
@click.option("--exam", "exam_path", required=True, type=click.Path(exists=True))
@click.option("--index", default=0, type=int, help="0-based position index.")
def inspect_cmd(exam_path: str, index: int) -> None:
    """Inspect a single exam position and its scored legal moves."""
    exam = load_exam(Path(exam_path))
    pos = exam["positions"][index]
    sc = pos["scoring"]
    console.print(
        f"[bold]{pos['id']}[/bold] | phase={pos['phase']} | seed={pos['seed']} | turn={pos['turn']} | "
        f"perm_p={sc.get('spread_pvalue')} | cf_rand_loss={sc.get('crossfit_random_loss', 0)*100:.2f}%"
    )
    click.echo(pos["prompt"])
    table = Table(title="Scored Moves (sorted by win prob)")
    table.add_column("#", justify="right")
    table.add_column("Rank", justify="right")
    table.add_column("Win %", justify="right")
    table.add_column("Gain vs Rand", justify="right")
    table.add_column("CF Loss", justify="right")
    table.add_column("Tied?", justify="center")
    table.add_column("Move")
    for m in sorted(sc["moves"], key=lambda x: (-x["win_prob"], x["move_number"])):
        table.add_row(
            str(m["move_number"]),
            str(m["rank"]),
            f"{m['win_prob']*100:.1f}%",
            f"{m.get('gain_over_random', 0)*100:+.1f}%",
            f"{m.get('crossfit_loss', m['win_prob_loss'])*100:.1f}%",
            "yes" if m.get("statistically_tied_best") else "no",
            m["label"],
        )
    console.print(table)


if __name__ == "__main__":
    main()
