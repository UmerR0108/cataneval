# CatanEval (v1 & v2.0)

**CatanEval v1** is a 300-position Settlers of Catan decision benchmark for LLMs.

Instead of running noisy, expensive full games in v1 (saved for **v2** alongside player-to-player trading), v1 freezes **300 high-signal 4-player Catan positions** across all six decision phases, scores every legal move via **128 fresh paired playouts** with hidden-information redeals, and evaluates models on **Gain Over Random** (unbiased primary metric) and **Cross-Fit Loss** (unbiased loss vs. the best move).

---

## Official v1 Leaderboard (`N = 300`, `exam_hash: fce746adda28c4f8`)

*Expected random cross-fit loss: `15.47%` | `mean_moves = 15.03` | `128` fresh paired playouts/move | single-pass evaluation.*

| Rank | Agent | Valid | Gain vs. Random (Primary, 95% CI) | Cross-Fit Loss | Tied Best | Blunder ≥10% | Cost (Cash / Plan Equiv) |
|---:|---|---:|---:|---:|---:|---:|---:|
| **1 (tie)** | **Gemini 3.8 Flash** (`gemini:gemini-3.8-flash`) | 296/300 *(4 trunc)* | **`+9.45%`** `[+8.14%, +10.90%]` | **6.02%** | **71.0%** | **24.0%** | **$1.39** |
| **1 (tie)** | **Claude Opus 5** (`claude-code:claude-opus-5`) | 300/300 | **`+9.12%`** `[+7.72%, +10.67%]` | **6.35%** | **68.7%** | 27.7% | **$0.00** / $27.33 |
| **3** | Catanatron `value_fn(base)` | 300/300 | **`+6.80%`** `[+5.64%, +8.07%]` | 8.67% | 58.7% | 35.7% | $0.00 |
| **4** | Catanatron `value_fn(contender)` | 300/300 | **`+6.36%`** `[+5.18%, +7.67%]` | 9.11% | 57.0% | 36.7% | $0.00 |
| **5** | Local **Gemma4 12B** (`ollama:gemma4:12b`, `--effort none`) | 298/300 *(2 trunc)* | **`+5.88%`** `[+4.72%, +7.10%]` | 9.58% | 56.7% | 35.7% | $0.00 |
| **6** | Local **Qwen3 8B** (`ollama:qwen3:8b`, `--effort none`) | 300/300 | **`+3.23%`** `[+1.94%, +4.45%]` | 12.24% | 46.0% | 46.0% | $0.00 |
| **7** | `random(seed=0)` *(expected `0.00%`)* | 300/300 | `+0.66%` `[-0.36%, +1.70%]` | 14.81% | 38.7% | 52.3% | $0.00 |
| **8** | `first_legal` *(shuffled-order sanity check)* | 300/300 | `+0.58%` `[-0.44%, +1.66%]` | 14.89% | 36.7% | 50.0% | $0.00 |

### Paired Bootstrap Significance (`gain_over_random`, 300 shared positions)

| Comparison | Mean Diff | SE | 95% CI | p-value | Significant? |
|---|---:|---:|---:|---:|:---:|
| Gemini 3.8 Flash vs. Claude Opus 5 | `+0.32%` | `0.47%` | `[-0.60%, +1.24%]` | `0.5036` | No (tie; 64.7% exact move agreement) |
| Gemini 3.8 Flash vs. `value_fn(base)` | **`+2.65%`** | `0.62%` | `[+1.45%, +3.89%]` | **`0.0003`** | **Yes** |
| Claude Opus 5 vs. `value_fn(base)` | **`+2.32%`** | `0.72%` | `[+0.95%, +3.70%]` | **`0.0015`** | **Yes** |
| `value_fn(base)` vs. Gemma4 12B | `+0.91%` | `0.64%` | `[-0.30%, +2.16%]` | `0.1520` | No (competitive) |
| Gemma4 12B vs. Qwen3 8B | **`+2.65%`** | `0.77%` | `[+1.16%, +4.16%]` | **`0.0008`** | **Yes** |
| Qwen3 8B vs. `random(seed=0)` | **`+2.57%`** | `0.94%` | `[+0.72%, +4.48%]` | **`0.0062`** | **Yes** |

### Per-Phase Breakdown (`Gain Over Random`)

| Phase | N | Gemini 3.8 Flash | Claude Opus 5 | `value_fn(base)` | Gemma4 12B | Qwen3 8B |
|---|---:|---:|---:|---:|---:|---:|
| `initial_settlement` | 36 | `+20.15%` | **`+20.80%`** | `+16.35%` | `+13.77%` | `+4.06%` |
| `late_game` | 75 | **`+13.57%`** | `+12.91%` | `+7.62%` | `+6.81%` | `+5.25%` |
| `mid_game` | 144 | **`+6.59%`** | `+6.20%` | `+5.37%` | `+4.70%` | `+2.71%` |
| `initial_road` | 15 | **`+3.72%`** | `+3.45%` | `+1.42%` | `+1.32%` | `-1.65%` |
| `robber` *(late-game)* | 15 | `+3.38%` | **`+3.43%`** | `+3.33%` | `+1.35%` | `+1.03%` |
| `discard` | 15 | `+2.35%` | `+1.57%` | `+2.30%` | `+2.87%` | **`+3.18%`** |

Full structured results live in `docs/leaderboard_v1.json`.

---

## Methodology & Validation

1. **Three-stage selection with fresh final seeds (`cataneval/dataset.py`):**
   - Scanned **4,930 candidates** across 1,921 disjoint game seeds (`2000–3920`).
   - **Stage 1 (`screen`, 16 playouts/move):** Fast filter (`546` survivors).
   - **Stage 2 (`confirm`, +32 playouts/move):** Requires both a paired permutation test (`p ≤ 0.05`, correcting across all $K$ legal moves) and effect size (`cross-fit random loss ≥ 3.0%`).
   - **Stage 3 (`final`, 128 playouts/move):** Every legal move of the `300` accepted positions is scored using completely fresh `final` seeds (never filtered on), eliminating selection bias.
2. **Tightly paired CRN + hidden-information redeals (`cataneval/scorer.py`, `cataneval/fast_catan.py`):**
   - Every candidate move in rollout $r$ shares the exact same injected 2d6 dice stream, steal event seeds, and determinized hidden state (opponents' resource hands, opponent unplayed dev cards, and remaining dev deck are redealt consistently with public counts while rejecting deals where any opponent already has ≥10 VP).
   - Bot decision RNG is isolated from world event RNG so lookahead copies never perturb future dice or steals.
   - All per-rollout outcome bitstrings are saved for exact cross-fitting and re-analysis.
3. **Unbiased metrics (`cataneval/evaluate.py`):**
   - **Primary:** `mean_gain_over_random` ($Q(\text{chosen}) - \text{mean}_m Q(m)$) — zero winner's curse.
   - **Secondary:** `mean_crossfit_loss` — unclipped split-half cross-fit loss against the best move.
4. **Validation checks:**
   - **Hidden-information invariance:** Automated fuzz test verifies shuffling opponent hands, dev cards, and remaining deck produces zero diff in rendered prompts.
   - **Second-policy agreement (`results/v1_policy_validation.json`):** Re-scoring 30 positions of `exam_v1.json` under `value_fn(contender)` (64 playouts/move) gives **Spearman `ρ = +0.737`** and **`-0.10%`** mean cross-policy loss for `base`'s best move under `contender`.
   - **Move-order bias check (`results/v1_orderbias_gemini38flash.json`):** Re-running Gemini 3.8 Flash on 50 reshuffled `prompt_alt_order` prompts gives **`73.5%`** exact underlying-action agreement, `-0.69%` gain shift (`95% CI [-2.76%, +1.00%]`, no significant bias), and centered list position (`0.44` / `0.50`).
   - **Shuffled-order sanity baseline:** `first_legal` scores `+0.58%` (`95% CI [-0.44%, +1.66%]`), consistent with `0.00%`.

---

## Dataset Release & Contamination Hygiene

- **Public prompts:** `data/exam_v1_prompts.json` contains all 300 prompts (canary: `CATANEVAL_V1_CANARY_8F3A9C2E_DO_NOT_TRAIN`), stripped of hidden snapshots and ground-truth move scores.
- **Full answer key:** `data/exam_v1.json` is kept out of git to avoid leaking ground-truth move scores and hidden game states into public training corpora; regenerate reproducibly with `PYTHONHASHSEED=0` using the exact command below.

---

## Quickstart

> Always run with `PYTHONHASHSEED=0` so Catanatron's internal set iterations stay deterministic (`catanatron==3.3.0`).

```bash
cd ~/cataneval

# 1. Inspect a rendered position
PYTHONHASHSEED=0 .venv/bin/python -m cataneval render-sample --seed 3

# 2. Rebuild the 300-position v1 exam (checkpointed & resumable)
PYTHONHASHSEED=0 .venv/bin/python -u -m cataneval build-exam \
  --positions 300 --screen-playouts 16 --confirm-playouts 32 --final-playouts 128 \
  --confirm-alpha 0.05 --min-cf-random-loss 0.03 --start-seed 2000 --workers 16 \
  --out data/exam_v1.json --prompts-out data/exam_v1_prompts.json

# 3. Evaluate baselines, local Ollama models, Claude Code (Pro), or cloud APIs
#    (Keys auto-load from ~/.config/cataneval/keys.env; never committed to repo)
PYTHONHASHSEED=0 .venv/bin/python -m cataneval eval --exam data/exam_v1.json --agent value_fn:base --out results/v1_vf_base.json
PYTHONHASHSEED=0 .venv/bin/python -m cataneval eval --exam data/exam_v1.json --agent gemini:gemini-3.8-flash --max-tokens 4096 --out results/v1_gemini38flash.json
PYTHONHASHSEED=0 .venv/bin/python -m cataneval eval --exam data/exam_v1.json --agent claude-code:claude-opus-5 --out results/v1_opus5.json
PYTHONHASHSEED=0 .venv/bin/python -m cataneval eval --exam data/exam_v1.json --agent ollama:qwen3:8b --effort none --max-tokens 1024 --out results/v1_qwen3_none.json
PYTHONHASHSEED=0 .venv/bin/python -m cataneval eval --exam data/exam_v1.json --agent openai:gpt-5.6-sol --batch-pricing --out results/v1_gpt56.json

# 4. Compare two runs with paired bootstrap
PYTHONHASHSEED=0 .venv/bin/python -m cataneval compare results/v1_gemini38flash.json results/v1_opus5.json

# 5. Validate rollout-policy agreement & move-order bias
PYTHONHASHSEED=0 .venv/bin/python -m cataneval validate-policy --exam data/exam_v1.json --policy contender --playouts 64 --limit 30
PYTHONHASHSEED=0 .venv/bin/python -m cataneval check-order-bias --exam data/exam_v1.json --baseline results/v1_gemini38flash.json --agent gemini:gemini-3.8-flash --limit 50
```

## Tests

```bash
PYTHONHASHSEED=0 .venv/bin/python -m unittest discover -s tests -v
```

---

## CatanEval v2.0 — Full 4-Player Arena & Domestic Trading

While **v1** isolates pure tactical Catan in 300 frozen positions, **v2.0** runs full 4-player games with working **domestic player-to-player trading**, balanced seat rotations, batched discards, and crash-safe mid-game checkpointing.

### Architecture Highlights
- **External `TradeSession` engine (`cataneval/trading.py`):** Bypasses Catanatron 3.3.0's buggy built-in trade state machine (which prompts offerers in seats 1–3 on their own trade and skips offerer hand checks). Negotiation runs outside Catanatron (`trade_offer` → parallel `trade_response` → `trade_confirm`), then atomically commits accepted swaps via `CONFIRM_TRADE` after strict validation and 19-card resource conservation checks.
- **House rules & protocol (`cataneval/v2_prompts.py`):**
  - Domestic trading is allowed on your turn after rolling (not during Road Building); default caps are **2 offers/turn** and **4 cards/side** (configurable via `--max-offers` and `--max-cards`).
  - Responders who cannot afford `ask` are silently auto-rejected in offer-only v2.0 (leaking nothing in public logs); affordable responders are polled in parallel without seeing each other's answers.
  - Strict single-JSON-object action protocol (selecting the final top-level JSON object by character position), word-based `accept`/`reject` responses, and batched discards on rolled 7s.
  - Official turn-owner-only victory rule.
- **Viewer-scoped rendering & replay (`cataneval/render.py`, `cataneval/replay.py`):** `render_position(..., viewer=color)` prevents offerer hands from leaking to trade responders; `replay_snapshot` supports fixed seating and hand-validated `CONFIRM_TRADE` replay.
- **Williams-square blocks (`cataneval/arena.py`):** Fixed seating (`RED, BLUE, ORANGE, WHITE`) inverted cleanly from Catanatron's constructor shuffle; 3 complementary 4×4 Williams squares balance seats and internal neighbor transitions in every 4-game block and balance cyclic `WHITE → RED` wraparound across every 3 blocks.
- **Crash-safe persistence & budget control:**
  - `manifest.json` (`config_hash` + `prompt_version`) prevents accidentally mixing runs in the same `--out` directory.
  - `decisions/<game_id>.jsonl` logs every phase (`discard`, `move`, `trade_offer`, per-responder `trade_response`, `trade_confirm`) with `flush + fsync` and automatic torn-tail truncation on load.
  - `calls.jsonl` records every individual LLM call (including failed retries, `raw_response`, `stop_reason`, `resolved_model`, truncations, and cash cost) as it returns; quota, API, and pre-call worst-case budget stops pause cleanly with zero fallback moves.

### Bot Validation (Gate 1 & Gate 2)
- **Unit & regression suite:** 40/40 tests passing (`tests/test_cataneval.py` + `tests/test_v2_arena.py`), covering hidden-info invariance on trade responder prompts, 4-seat swap commits, torn-log double-resumes, mid-trade phase interrupts, failed-retry cost/audit accounting, manifest config guards, and fenced-then-raw JSON parsing.
- **Gate 1 (1,000-game `random_trade` stress test):** 151,710 offers, 41,057 completed trades, **0** card-conservation or negative-hand errors, and 100/100 exact snapshot replays.
- **Gate 2 (Williams-square bot arena, 6 blocks = 24 games each, `bot_propose_margin=15.0`):**
  - **Null check (`trade_value_fn` × 4, trading on):** balanced win shares (`29.2%`, `25.0%`, `25.0%`, `20.8%`), mean turns `81.1`, `0` truncated games, `4.8` offers/game per bot (`36%` accept rate, `6.17` completed trades/game).
  - **Skill check (trading on):** `trade_value_fn` averaged `37.5%` win / `7.23` VP vs. non-trading `value_fn` `25.0%` / `6.17` VP vs. `random` `0.0%` / `2.67` VP.

### Running the v2 Arena

```bash
# Bot arena (6 Williams blocks = 24 matched games, trading enabled)
PYTHONHASHSEED=0 .venv/bin/python -m cataneval arena   --seats trade_value_fn,trade_value_fn,value_fn,random   --blocks 6 --start-seed 8100 --trading --out results/v2_bots_trade

# Mixed LLM + 3 trade bots (1 Williams block = 4 games, pre-call budget capped)
PYTHONHASHSEED=0 .venv/bin/python -m cataneval arena   --seats gemini:gemini-3.8-flash,trade_value_fn,trade_value_fn,trade_value_fn   --blocks 1 --start-seed 9000 --trading --max-tokens 4096 --max-budget-usd 3.00   --out results/v2_pilot_gemini
```

### Deferred to v2.1+
Table-talk chat, counter-offers (reserved in the v2 response schema), private scratchpad notes, multi-table Elo/Plackett-Luce ratings (once >4 models rotate through tables), and leader-feeding metrics.
