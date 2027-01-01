# CatanEval (v1 & v2.1)

**[Website: leaderboard, position explorer, and animated game replays](https://umerr0108.github.io/cataneval/)**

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

### v2.1 Negotiation & Local-Model Upgrades
All v2.1 flags default to **off** so v2.0 commands and manifest hashes remain byte-for-byte compatible (`prompt_version=2.1` for v2.0; `2.2` when any v2.1 feature is active):
- **Single-round counter-offers (`--counter-offers`, requires `--trading`):** Collected inside the parallel responder round (`give` = what responder gives, `ask` = what responder asks from the offerer). Offerer resolves with explicit `confirm` (original offer), `accept_counter` (affordable counter), or `cancel`. Unaffordable counters never leak in public ledgers (`NO DEAL` matches cancelled deals identically). `TradeValueFunctionBot` counter-offers cleanly using `--bot-counter-margin` (default `12.0`).
- **Sanitized table-talk chat (`--chat`):** Optional `message` field (max 160 chars; NFKC-normalized, control/bidi/zero-width stripped, `<>{}` and backticks stripped, `=` runs collapsed) JSON-encoded with harness-assigned speaker color in a bounded 20-line `TABLE TALK` section marked as untrusted dialogue; non-trade moves capped at 1 message/turn.
- **Private scratchpad notes (`--notes`):** Optional `note` field (max 500 chars, sanitized) persisted per seat across mid-game resumes and shown ONLY to its owner (`viewer == color`).
- **Strict v2.1 JSON parser:** Rejects truncated stops and never descends into malformed outer JSON objects (preventing quoted/nested chat injections from flipping actions), while using `strict=False` for raw newlines inside strings.
- **Native Ollama context sizing (`--ollama-num-ctx`, e.g. `16384`):** Routes Ollama seats through native `/api/chat` with `options.num_ctx`, `options.num_predict`, and `think: false` for `--effort none`, fixing Ollama's default 4096 context ceiling.

### Website (`web/`, built into `docs/`)
A 3D tour of the methodology, one scroll per stop, that ends on an interactive board for the leaderboard, 36 sample positions, and 4 game replays. Built with React, Three.js, and shadcn/ui. Terrain shapes, plants, pieces, water, and clouds are generated in code; ground, rock, wood, and brick surfaces and the sky light are CC0 scans from [Poly Haven](https://polyhaven.com), packed by `web/tools/assets.py`. Data comes from `scripts/export_web_data.py`.

```bash
cd web && npm install
npm run dev      # local development
npm run build    # writes docs/index.html and docs/assets/
node tools/check.mjs   # browser checks; needs Chrome and a running server (URL=... to override)
node tools/pace.mjs stops   # frame pacing at laptop resolution (intro, stops or board)
```

### Interactive HTML Replay Viewer (`cataneval/viewer.py`)
Export any v2.0 or v2.1 arena run to a self-contained, zero-CDN static HTML viewer (`cataneval export-replay <arena_dir>`) featuring an inline SVG VP-race chart, grouped trade/counter-offer cards, sanitized table-talk bubbles, per-seat filters, and toggleable private scratchpad notes (`--no-notes` strips private notes before publishing).

### Validation, Matched Pilots & Multi-LLM Showcase
- **Unit & regression suite:** 67/67 tests passing (`test_cataneval.py`, `test_v2_arena.py`, `test_v21_negotiation.py`, `test_viewer.py`, `test_web_export.py`), covering golden v2.0 manifest hashes, Blocker 1 malformed-chat parser defense, sanitizer fuzzing, 4-seat counter swaps, end-to-end affordability-leak invariance, hidden-info note fuzzing, byte-exact prompt resume across move/offer/response/confirm events, per-seat spec overrides, and XSS-safe HTML export.
- **Stress tests:** 1,000 v2.0 `random_trade` games (41,057 swaps) + 200 v2.1 `random_trade` games with `--counter-offers --chat --notes` enabled (6,411 original + 7,418 counter swaps, full responder polling) — **0** card-conservation, negative-hand, or snapshot-replay errors.
- **100-game matched 2v2 bot baseline (25 Williams blocks, seeds `8500–8524`, `trade_value_fn`×2 vs. `value_fn`×2):**
  - **Trading ON:** `60–40` wins (`+10.0 pp`/seat, `t=+3.10`, **`p=0.0049`**, `+0.43 VP` `p=0.0029`).
  - **Trading OFF:** `48–52` wins (`-2.0 pp`/seat, `p=0.425`, null).
  - **Difference-in-Differences (ON − OFF):** **`+12.0 pp`/seat** (`p=0.0047`).
- **Matched Seed-`9000` Pilots (1 Williams block = 4 games vs. 3 `trade_value_fn` bots; protocol checks):**

| Model & Mode | Wins | Mean VP | Mean Place | Mean Turns | Calls/G | Valid JSON | Truncs | Cost |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Gemini 3.8 Flash** (`--no-trading`) | **4/4 (100%)** | **10.00** | **1.00** | 74.5 | 43.5 | 174/174 | **0** | `$0.76` |
| **Gemini 3.8 Flash** (v2.0 `--trading`) | **2/4 (50%)** | **9.25** | **1.50** | 68.2 | 75.8 | 303/303 | **0** | `$1.34` |
| **Gemini 3.8 Flash** (v2.1 `--counter-offers --chat --notes`) | **3/4 (75%)** | **9.25** | **1.38** | 61.8 | 72.2 | 288/289 | **0** | `$1.18` |
| Local **Gemma4 12B** (v2.0, default 4k ctx) | 0/4 (0%) | 5.75 | 2.88 | 81.2 | 61.5 | 225/246 | 18 | `$0.00` |
| Local **Gemma4 12B** (v2.1 `--counter-offers`, `16k` native ctx) | 0/4 (0%) | 5.00 | 3.50 | 83.0 | 77.2 | 294/309 | **0** | `$0.00` |

- **Multi-LLM v2.1 Negotiation Showcase (1 Williams block = 4 games, seed `9100`, `--trading --counter-offers --chat --notes`, 990 total calls, `0` truncations, `0` invalid moves):**

| Rank | Seat | Wins | Mean VP | Mean Place | Offers/G | Trades O/P | Counters/G | Chat/G | Cost (Cash / Pro Equiv) |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **1** | **Claude Opus 5** (`claude-code`) | **3/4 (75%)** | **8.75** | **1.50** | 21.0 | 10.5 / 2.0 | 10.5 | 65.5 | `$0.00` / `$36.50` |
| **2** | **Gemini 3.8 Flash** (`gemini`) | **1/4 (25%)** | **7.00** | **2.00** | 12.8 | 5.0 / 2.2 | 2.8 | 38.5 | `$1.37` |
| **3** | `trade_value_fn` (bot) | 0/4 (0%) | 5.00 | 3.25 | 4.0 | 1.8 / 3.0 | 3.5 | 0.0 | `$0.00` |
| **4** | Local **Gemma4 12B** (`16k` ctx) | 0/4 (0%) | 4.75 | 3.25 | 1.5 | 1.0 / 11.0 | 19.0 | 48.5 | `$0.00` |

*(4-game blocks are protocol & negotiation showcases, not statistically powered rankings between frontier models.)*

### Running the v2 Arena & Replay Viewer

```bash
# Bot arena (25 Williams blocks = 100 matched games, trading enabled)
PYTHONHASHSEED=0 .venv/bin/python -m cataneval arena \
  --seats trade_value_fn,trade_value_fn,value_fn,value_fn \
  --blocks 25 --start-seed 8500 --trading --out results/v2_bots_100_trade

# v2.1 negotiation mode (counter-offers + chat + private notes)
PYTHONHASHSEED=0 .venv/bin/python -m cataneval arena \
  --seats gemini:gemini-3.8-flash,trade_value_fn,trade_value_fn,trade_value_fn \
  --blocks 1 --start-seed 9000 --trading --counter-offers --chat --notes \
  --max-tokens 6144 --max-budget-usd 4.00 --out results/v21_pilot_gemini

# Mixed multi-LLM table with per-seat ?key=val overrides
PYTHONHASHSEED=0 .venv/bin/python -m cataneval arena \
  --seats 'gemini:gemini-3.8-flash?max_tokens=6144,claude-code:claude-opus-5,ollama:gemma4:12b?effort=none&max_tokens=1536&num_ctx=16384,trade_value_fn' \
  --blocks 1 --start-seed 9100 --trading --counter-offers --chat --notes \
  --max-budget-usd 3.50 --out results/v21_showcase_3llm

# Export any arena run to a self-contained HTML replay viewer
PYTHONHASHSEED=0 .venv/bin/python -m cataneval export-replay results/v21_showcase_3llm
```

### Deferred to v2.2+
Multi-table Elo/Plackett-Luce ratings (once >4 models rotate through tables) and leader-feeding metrics.
