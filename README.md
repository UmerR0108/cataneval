# CatanEval (v1)

**CatanEval v1** is a 300-position Settlers of Catan decision benchmark for LLMs.

Instead of scoring models on noisy full games (where dice variance dominates and API cost blows up), v1 freezes 300 diverse 4-player Catan positions across opening placements, mid-game, late-game, robber moves, and discards. Every legal move in every position is scored via paired-dice (`Common Random Numbers`) `ValueFunctionPlayer` playouts to estimate its win probability. Models are evaluated on **mean win chance given up per move** (analogous to centipawn loss in chess).

> **Note:** Always run with `PYTHONHASHSEED=0` so Catanatron's internal set iterations remain deterministic.

## Quickstart

```bash
cd ~/cataneval
source .venv/bin/activate
pip install -e . --no-build-isolation --no-deps

# 1. Inspect a rendered board state + legal moves
PYTHONHASHSEED=0 cataneval render-sample --seed 3

# 2. Build a quick smoke exam (12 positions x 16 playouts)
PYTHONHASHSEED=0 cataneval build-exam --positions 12 --playouts 16 --out data/exam_smoke.json

# 3. Build the full 300-position v1 exam (checkpointed & resumable)
PYTHONHASHSEED=0 cataneval build-exam --positions 300 --playouts 48 --out data/exam_v1.json

# 4. Evaluate baselines or LLMs (hard $50 budget cap by default)
PYTHONHASHSEED=0 cataneval eval --exam data/exam_smoke.json --agent random
PYTHONHASHSEED=0 cataneval eval --exam data/exam_smoke.json --agent value_fn
PYTHONHASHSEED=0 cataneval eval --exam data/exam_smoke.json --agent anthropic:claude-sonnet-4-5 --cache results/sonnet.jsonl --out results/sonnet.json

# 5. Inspect any scored exam position
cataneval inspect --exam data/exam_smoke.json --index 0
```

## Architecture

- `cataneval/replay.py` — Lossless JSON snapshots via `(seed, action_records)` + canonical legal-move ordering.
- `cataneval/render.py` — Token-efficient, LLM-readable board renderer that strictly hides opponent hands, unplayed dev cards, and secret VP cards.
- `cataneval/scorer.py` — Paired Common Random Numbers (CRN) playout scorer with injected dice streams, per-rollout hidden dev-deck reshuffling, and paired-difference standard errors.
- `cataneval/dataset.py` — Phase-stratified position sampling, spread filtering, multiprocessing, and JSONL checkpoint/resume.
- `cataneval/prompts.py` & `cataneval/agents.py` — Prompt template, move parser, baseline agents, and zero-dependency HTTP adapters for Anthropic, OpenAI/OpenRouter/Ollama, and Gemini.
- `cataneval/evaluate.py` & `cataneval/cli.py` — Evaluation runner with JSONL response caching, USD budget cap, per-phase breakdown, and CLI.

## Tests

```bash
PYTHONHASHSEED=0 .venv/bin/python -m unittest discover -s tests -v
```
