"""Command-line interface for CatanEval v1."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import click
from rich.console import Console
from rich.table import Table

from catanatron.game import Game

from .agents import create_agent
from .dataset import build_exam, load_exam
from .evaluate import evaluate_exam
from .render import render_position
from .replay import check_hash_seed, make_default_players

console = Console()


@click.group()
def main() -> None:
    """CatanEval v1 — 300-position Catan decision benchmark for LLMs."""


@main.command("render-sample")
@click.option("--seed", default=3, type=int, help="Game seed.")
@click.option("--min-turns", default=35, type=int, help="Advance until at least this many turns.")
@click.option("--min-moves", default=5, type=int, help="Require at least this many legal moves.")
def render_sample(seed: int, min_turns: int, min_moves: int) -> None:
    """Render a sample mid-game position as seen by an LLM."""
    if not check_hash_seed():
        console.print("[yellow]Warning: PYTHONHASHSEED=0 is not set; game may not be reproducible.[/yellow]")
    game = Game(make_default_players(), seed=seed)
    while (
        game.winning_color() is None
        and (game.state.num_turns < min_turns or len(game.playable_actions) < min_moves)
    ):
        game.play_tick()
    text, _ = render_position(game)
    click.echo(text)


@main.command("build-exam")
@click.option("--positions", default=300, type=int, help="Total number of exam positions.")
@click.option("--playouts", default=48, type=int, help="Paired playouts per legal move.")
@click.option("--min-spread", default=0.08, type=float, help="Minimum best-minus-worst win-prob spread.")
@click.option("--start-seed", default=1000, type=int, help="Starting game seed.")
@click.option("--workers", default=None, type=int, help="Parallel worker processes.")
@click.option("--out", "out_path", default="data/exam_v1.json", type=click.Path(), help="Output exam JSON.")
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
    playouts: int,
    min_spread: float,
    start_seed: int,
    workers: Optional[int],
    out_path: str,
    checkpoint_path: Optional[str],
    allow_unseeded_hash: bool,
) -> None:
    """Build (or resume) a stratified CatanEval v1 exam dataset."""
    out = Path(out_path)
    ckpt = Path(checkpoint_path) if checkpoint_path else out.with_suffix(".jsonl")
    exam = build_exam(
        num_positions=positions,
        num_playouts=playouts,
        min_spread=min_spread,
        start_seed=start_seed,
        max_workers=workers,
        out_path=out,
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
    help="Agent spec (random, first_legal, value_fn, anthropic:<m>, openai:<m>, openrouter:<m>, gemini:<m>, ollama:<m>).",
)
@click.option("--limit", default=None, type=int, help="Evaluate only the first N positions.")
@click.option("--seed", default=0, type=int, help="Random seed for stochastic baselines.")
@click.option("--max-budget-usd", default=50.0, type=float, help="Hard USD budget cap.")
@click.option("--cache", "cache_path", default=None, type=click.Path(), help="Optional JSONL response cache.")
@click.option("--out", "out_path", default=None, type=click.Path(), help="Output results JSON.")
def eval_cmd(
    exam_path: str,
    agent_spec: str,
    limit: Optional[int],
    seed: int,
    max_budget_usd: float,
    cache_path: Optional[str],
    out_path: Optional[str],
) -> None:
    """Evaluate a baseline or LLM agent on a CatanEval exam."""
    exam = load_exam(Path(exam_path))
    agent = create_agent(agent_spec, seed=seed)
    report = evaluate_exam(
        exam=exam,
        agent=agent,
        limit=limit,
        max_budget_usd=max_budget_usd,
        cache_path=Path(cache_path) if cache_path else None,
        out_path=Path(out_path) if out_path else None,
        progress_cb=lambda msg: console.print(msg),
    )
    s = report["summary"]
    table = Table(title=f"CatanEval Results: {s['agent']}")
    table.add_column("Metric")
    table.add_column("Value", justify="right")
    table.add_row("Positions", str(s["num_positions"]))
    table.add_row(
        "Mean Win-Chance Lost",
        f"{s['mean_win_prob_loss']*100:.2f}% ± {s['se_win_prob_loss']*100:.2f}%",
    )
    table.add_row("Median Win-Chance Lost", f"{s['median_win_prob_loss']*100:.2f}%")
    table.add_row("Top-1 Match Rate", f"{s['top1_rate']*100:.1f}%")
    table.add_row("Near-Optimal (<=2%)", f"{s['near_optimal_2pct_rate']*100:.1f}%")
    table.add_row("Blunder Rate (>=10%)", f"{s['blunder_10pct_rate']*100:.1f}%")
    table.add_row("Invalid Move Rate", f"{s['invalid_rate']*100:.1f}%")
    table.add_row("Estimated Cost", f"${s['total_estimated_cost_usd']:.4f}")
    console.print(table)

    phase_table = Table(title="Per-Phase Breakdown")
    phase_table.add_column("Phase")
    phase_table.add_column("N", justify="right")
    phase_table.add_column("Mean Loss", justify="right")
    phase_table.add_column("Top-1", justify="right")
    phase_table.add_column("Blunder>=10%", justify="right")
    for phase, stats in s["by_phase"].items():
        phase_table.add_row(
            phase,
            str(stats["count"]),
            f"{stats['mean_win_prob_loss']*100:.2f}% ± {stats['se_win_prob_loss']*100:.2f}%",
            f"{stats['top1_rate']*100:.1f}%",
            f"{stats['blunder_10pct_rate']*100:.1f}%",
        )
    console.print(phase_table)


@main.command("inspect")
@click.option("--exam", "exam_path", required=True, type=click.Path(exists=True))
@click.option("--index", default=0, type=int, help="0-based position index.")
def inspect_cmd(exam_path: str, index: int) -> None:
    """Inspect a single exam position and its scored legal moves."""
    exam = load_exam(Path(exam_path))
    pos = exam["positions"][index]
    console.print(f"[bold]{pos['id']}[/bold] | phase={pos['phase']} | seed={pos['seed']} | turn={pos['turn']}")
    click.echo(pos["prompt"])
    table = Table(title="Scored Moves (sorted by rank)")
    table.add_column("#", justify="right")
    table.add_column("Rank", justify="right")
    table.add_column("Win %", justify="right")
    table.add_column("Loss %", justify="right")
    table.add_column("Paired SE", justify="right")
    table.add_column("Move")
    for m in sorted(pos["scoring"]["moves"], key=lambda x: (-x["win_prob"], x["move_number"])):
        table.add_row(
            str(m["move_number"]),
            str(m["rank"]),
            f"{m['win_prob']*100:.1f}%",
            f"{m['win_prob_loss']*100:.1f}%",
            f"{m['paired_diff_se']*100:.1f}%",
            m["label"],
        )
    console.print(table)


if __name__ == "__main__":
    main()
