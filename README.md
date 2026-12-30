# CatanEval (v1)

**CatanEval v1** is a 300-position Settlers of Catan decision benchmark for LLMs.

Rather than running noisy full LLM-vs-LLM games in v1 (deferred to v2 alongside player trading), v1 evaluates models on 300 high-signal 4-player Catan positions spanning opening placements, mid-game, late-game, robber moves, and discards.

## Methodology (v1)

1. **Three-stage selection with fresh final seeds** (`dataset.py`):
   - **Stage 1 (`screen`, 16 playouts/move):** Fast filter with independent `screen` seed namespace.
   - **Stage 2 (`confirm`, +32 playouts/move):** Combined paired permutation test (`p <= 0.05`, correcting for all $K$ legal moves) AND minimum cross-fit random loss (`>= 3 pp`) so noise-only positions are rejected.
   - **Stage 3 (`final`, 128 playouts/move):** Every legal move of accepted positions is scored with completely fresh `final` seeds (never filtered on), eliminating selection bias.
2. **Tightly paired CRN + hidden-information redeals** (`scorer.py`, `fast_catan.py`):
   - Every candidate move in rollout $r$ shares the exact same injected dice stream, steal event seeds, and determinized hidden state (opponents' resource hands, opponent unplayed dev cards, and remaining dev deck are redealt consistently with all public counts while rejecting deals where an opponent already has 10+ VP).
   - Bot decision RNG is isolated from world event RNG so lookahead copies never perturb future dice or steals.
   - Per-rollout outcome bitstrings are saved for exact re-analysis, paired permutation tests, and cross-fitting.
3. **Unbiased headline metrics** (`evaluate.py`):
   - **Primary:** `mean_gain_over_random` ($Q(\text{chosen}) - \text{mean}_m Q(m)$) — zero winner's curse, with 95% bootstrap CI.
   - **Secondary:** `mean_crossfit_loss` — unclipped split-half cross-fit loss against the best move.
   - **Model comparisons:** Paired bootstrap over shared positions (`cataneval compare`).
4. **Fair prompting & strict parsing** (`render.py`, `prompts.py`):
   - Strictly hides opponent hands, unplayed dev cards, and secret VP cards (verified by invariance fuzz tests).
   - Preserves clockwise hex corner ring order, adds 2-road lookahead, build costs, turn flags, and snake-draft context.
   - Shuffles legal move order deterministically per position (plus stores an alternate order to check position bias).
   - Strict `MOVE: <n>` parser with no arbitrary trailing-integer fallback; truncation, refusals, and API errors are tracked separately.

> **Always run with `PYTHONHASHSEED=0`** so Catanatron's internal set iterations stay deterministic.

## Quickstart

```bash
cd ~/cataneval

# 1. Inspect a rendered position
PYTHONHASHSEED=0 .venv/bin/python -m cataneval render-sample --seed 3

# 2. Run the 30-position go/no-go pilot before an overnight 300-position build
PYTHONHASHSEED=0 .venv/bin/python -m cataneval build-exam \
  --positions 30 --screen-playouts 16 --confirm-playouts 32 --final-playouts 128 \
  --workers 16 --out data/exam_pilot30.json --prompts-out data/exam_pilot30_prompts.json

# 3. Evaluate baselines & compare with paired bootstrap
PYTHONHASHSEED=0 .venv/bin/python -m cataneval eval --exam data/exam_pilot30.json --agent random --out results/random.json
PYTHONHASHSEED=0 .venv/bin/python -m cataneval eval --exam data/exam_pilot30.json --agent value_fn --out results/value_fn.json
PYTHONHASHSEED=0 .venv/bin/python -m cataneval compare results/value_fn.json results/random.json

# 4. Evaluate an LLM (enforces per-model pricing + $50 budget cap + safe raw caching)
PYTHONHASHSEED=0 .venv/bin/python -m cataneval eval \
  --exam data/exam_pilot30.json --agent anthropic:claude-sonnet-4-5 --out results/sonnet.json

# 5. Build the full 300-position v1 exam (checkpointed & resumable)
PYTHONHASHSEED=0 .venv/bin/python -m cataneval build-exam \
  --positions 300 --screen-playouts 16 --confirm-playouts 32 --final-playouts 128 \
  --workers 16 --out data/exam_v1.json --prompts-out data/exam_v1_prompts.json
```

## Tests

```bash
PYTHONHASHSEED=0 .venv/bin/python -m unittest discover -s tests -v
```
