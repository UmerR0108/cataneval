import { PLAYER_COLORS, renderCatanBoard } from "./board.js";

const RES_META = [
  { key: "WOOD", short: "W", cls: "res-wood" },
  { key: "BRICK", short: "B", cls: "res-brick" },
  { key: "SHEEP", short: "S", cls: "res-sheep" },
  { key: "WHEAT", short: "Wh", cls: "res-wheat" },
  { key: "ORE", short: "O", cls: "res-ore" },
];

const AGENT_DISPLAY = {
  "gemini:gemini-3.8-flash": { name: "Gemini 3.8 Flash", tier: "frontier" },
  "claude-code:claude-opus-5": { name: "Claude Opus 5", tier: "frontier" },
  "value_fn(base)": { name: "ValueFn Bot (base)", tier: "bot" },
  "value_fn(contender)": { name: "ValueFn Bot (contender)", tier: "bot" },
  trade_value_fn: { name: "Trade ValueFn Bot", tier: "bot", seat: "Trade ValueFn" },
  "ollama:gemma4:12b (effort=none)": { name: "Gemma 4 12B (local)", tier: "local" },
  "ollama:gemma4:12b": { name: "Gemma 4 12B (local)", tier: "local", seat: "Gemma 4 12B" },
  "ollama:qwen3:8b (effort=none)": { name: "Qwen3 8B (local)", tier: "local" },
  "random(seed=0)": { name: "Random Policy", tier: "bot" },
  first_legal: { name: "First Legal Move", tier: "bot" },
};

const MODEL_TAGS = {
  "gemini-3.8-flash": "GEM",
  "claude-opus-5": "OPUS",
  "gemma4-12b": "G4",
  "qwen3-8b": "Q3",
  value_fn: "VF",
};

function agentInfo(id) {
  if (AGENT_DISPLAY[id]) return AGENT_DISPLAY[id];
  const bot = /^trade_value_fn#(\d+)$/.exec(id);
  return { name: bot ? `Trade ValueFn #${bot[1]}` : id, tier: "bot" };
}

function fmtPct(v, signed = false, digits = 1) {
  if (v == null) return "—";
  return `${signed && v > 0 ? "+" : ""}${(v * 100).toFixed(digits)}%`;
}

const fmtPp = (v) => `${v > 0 ? "+" : ""}${v.toFixed(1)} pp`;

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtResMap(map) {
  const parts = Object.entries(map || {})
    .filter(([, v]) => v > 0)
    .map(([k, v]) => `${v} ${k}`);
  return parts.length ? parts.join(" + ") : "nothing";
}

const $ = (id) => document.getElementById(id);

// Motion follows the system's reduced-motion setting until the viewer picks for themselves. The replay
// is built around animation, so that choice sits next to the playback controls.
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const MOTION_KEY = "cataneval-motion";
function savedMotion() {
  try {
    return localStorage.getItem(MOTION_KEY);
  } catch {
    return null; // storage can be blocked
  }
}
let motionOn = savedMotion() ? savedMotion() === "on" : !reducedMotion.matches;
function applyMotion() {
  document.documentElement.dataset.motion = motionOn ? "on" : "off";
  $("arena-motion").setAttribute("aria-pressed", String(motionOn));
  $("arena-motion").textContent = `Motion ${motionOn ? "on" : "off"}`;
}
$("arena-motion").addEventListener("click", () => {
  motionOn = !motionOn;
  try {
    localStorage.setItem(MOTION_KEY, motionOn ? "on" : "off");
  } catch {
    // The choice still holds for this visit.
  }
  applyMotion();
});
reducedMotion.addEventListener("change", () => {
  if (savedMotion()) return;
  motionOn = !reducedMotion.matches;
  applyMotion();
});
applyMotion();

const dot = (color) => `<i class="color-dot" style="background:${PLAYER_COLORS[color]}"></i>`;

// =========================================================================
// Global State
// =========================================================================
const state = {
  lbData: null,
  lbSortKey: "mean_gain_over_random",
  lbSortDir: -1,

  positions: [],
  phaseFilter: "ALL",
  posIdx: 0,
  selectedModelKey: "gemini-3.8-flash",
  hoveredMoveNum: null,
  pinnedMoveNum: null,

  games: [],
  gameIdx: 0,
  stepIdx: 0,
  lastStepDir: 0,
  feedTab: "all",
  playTimer: null,
};

// =========================================================================
// Navigation
// =========================================================================
/** Click + arrow-key behaviour for a role="tablist". */
function wireTabs(tabs, onSelect) {
  const select = (tab, focus) => {
    for (const t of tabs) {
      const on = t === tab;
      t.classList.toggle("active", on);
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
    }
    if (focus) tab.focus();
    onSelect(tab);
  };
  tabs.forEach((tab, i) => {
    tab.addEventListener("click", () => select(tab, false));
    tab.addEventListener("keydown", (e) => {
      const to = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
      if (to === undefined || e.altKey || e.ctrlKey || e.metaKey) return;
      e.preventDefault();
      e.stopPropagation(); // the replay also listens for arrow keys
      select(tabs[(to + tabs.length) % tabs.length], true);
    });
  });
}

const navTabs = [...document.querySelectorAll(".nav-tab")];
wireTabs(navTabs, (tab) => {
  stopPlayback();
  document.querySelectorAll(".tab-view").forEach((sec) => {
    sec.classList.toggle("active", sec.id === `tab-${tab.dataset.tab}`);
  });
  syncUrl();
});

const activeTab = () => navTabs.find((t) => t.classList.contains("active")).dataset.tab;

// Keep the address bar shareable. Debounced: browsers rate-limit replaceState.
let urlTimer = null;
let urlReady = false;
function syncUrl() {
  if (!urlReady) return;
  clearTimeout(urlTimer);
  urlTimer = setTimeout(() => {
    const tab = activeTab();
    const q = new URLSearchParams({ tab });
    if (tab === "positions" && state.positions.length) q.set("pos", filteredPositions()[state.posIdx].id);
    if (tab === "arena" && state.games.length) {
      q.set("game", state.gameIdx);
      q.set("step", state.stepIdx);
    }
    history.replaceState(null, "", `?${q}`);
  }, 350);
}

// =========================================================================
// TAB 1: LEADERBOARD
// =========================================================================
/** Official order: by gain, with the two statistically inseparable leaders sharing rank 1. */
function officialRanks() {
  const rows = [...state.lbData.leaderboard].sort((a, b) => b.mean_gain_over_random - a.mean_gain_over_random);
  const topPair = state.lbData.comparisons.find((c) => c.a === rows[0].agent && c.b === rows[1].agent);
  const tie = topPair && !topPair.significant;
  return new Map(rows.map((r, i) => [r.agent, { n: tie && i === 1 ? 1 : i + 1, tied: Boolean(tie) && i < 2 }]));
}

function renderLeaderboardView() {
  const { exam_metadata: meta, leaderboard: rows, v2_validation: v2, comparisons } = state.lbData;
  const [top, second] = [...rows].sort((a, b) => b.mean_gain_over_random - a.mean_gain_over_random);
  const topPair = comparisons.find((c) => c.a === top.agent && c.b === second.agent);

  $("hero-kpis").innerHTML = `
    <div class="kpi">
      <div class="kpi-label">Best v1 gain over random</div>
      <div class="kpi-val gold">${fmtPct(top.mean_gain_over_random, true, 2)}</div>
      <div class="kpi-sub">${esc(agentInfo(top.agent).name)}, statistically tied with ${esc(agentInfo(second.agent).name)} (${fmtPct(second.mean_gain_over_random, true, 2)}, p = ${topPair.p_value.toFixed(2)})</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">Value of trading (v2.0 bots)</div>
      <div class="kpi-val emerald">${fmtPp(v2.did.pp_per_seat)}</div>
      <div class="kpi-sub">Win rate per seat, trading on minus off (p = ${v2.did.p_value}, ${v2.games_per_arm} games per arm)</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">Cost of a random move</div>
      <div class="kpi-val">${fmtPct(meta.mean_final_crossfit_random_loss, false, 2)}</div>
      <div class="kpi-sub">Average win probability lost vs. the best move, over ${meta.num_positions} positions</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">Cost of a full v1 run</div>
      <div class="kpi-val">$${top.total_estimated_cost_usd.toFixed(2)}</div>
      <div class="kpi-sub">${esc(agentInfo(top.agent).name)} in cash; local models run free</div>
    </div>
  `;

  renderLeaderboardTable();
  renderComparisons();
  renderPhaseHeatmap();
  renderLeaderboardScatter();

  $("v2-proof-callout").innerHTML = `
    <strong>Does trading matter?</strong> With trading on, seats that could trade beat seats that could not
    ${v2.trading_on.wins}–${v2.trading_on.losses} (${fmtPp(v2.trading_on.pp_per_seat)} per seat, p = ${v2.trading_on.p_value}).
    With trading off the same bots went ${v2.trading_off.wins}–${v2.trading_off.losses} (p = ${v2.trading_off.p_value}, no clear effect).
    Bots only: ${v2.games_per_arm} games per arm in ${v2.williams_blocks} seat-balanced blocks.
  `;
}

function renderLeaderboardTable() {
  const ranks = officialRanks();
  const { lbSortKey: key, lbSortDir: dir } = state;
  const cost = (r) => r.total_estimated_cost_usd || r.total_list_equiv_cost_usd / 1e6; // cash first, plan-equivalent breaks ties
  const rows = [...state.lbData.leaderboard].sort((a, b) => {
    if (key === "agent") return agentInfo(a.agent).name.localeCompare(agentInfo(b.agent).name) * dir;
    if (key === "total_estimated_cost_usd") return (cost(a) - cost(b)) * dir;
    return (a[key] - b[key]) * dir;
  });

  // Shared axis that includes zero and the negative side of the baseline intervals.
  const LO = -0.01;
  const HI = 0.12;
  const x = (v) => Math.max(0, Math.min(100, ((v - LO) / (HI - LO)) * 100));

  $("lb-tbody").innerHTML = rows
    .map((r) => {
      const info = agentInfo(r.agent);
      const rank = ranks.get(r.agent);
      const [lo, hi] = r.ci95_gain_over_random;
      const ciText = `95% CI ${fmtPct(lo, true, 2)} to ${fmtPct(hi, true, 2)}`;
      const costStr =
        r.total_estimated_cost_usd > 0
          ? `$${r.total_estimated_cost_usd.toFixed(2)}`
          : r.total_list_equiv_cost_usd > 0
          ? `$0 <span class="faint" title="Ran on a subscription; list-price equivalent">($${r.total_list_equiv_cost_usd.toFixed(2)} equiv.)</span>`
          : "$0";
      return `
        <tr>
          <td class="rank-num ${rank.n === 1 ? "rank-top" : ""}">${rank.n}${rank.tied ? `<span title="Statistically tied">=</span>` : ""}</td>
          <th scope="row"><div class="agent-cell"><span>${esc(info.name)}</span><span class="chip chip-${info.tier}">${info.tier}</span></div></th>
          <td class="num">
            <div class="ci-cell">
              <div class="ci-bar-wrap" role="img" aria-label="${ciText}" title="${ciText}">
                <div class="ci-zero" style="left:${x(0).toFixed(1)}%"></div>
                <div class="ci-whisker" style="left:${x(lo).toFixed(1)}%;width:${(x(hi) - x(lo)).toFixed(1)}%"></div>
                <div class="ci-dot" style="left:${x(r.mean_gain_over_random).toFixed(1)}%"></div>
              </div>
              <span class="mono gain-val ${rank.n === 1 ? "gold" : ""}">${fmtPct(r.mean_gain_over_random, true, 2)}</span>
            </div>
          </td>
          <td class="num mono">${fmtPct(r.mean_crossfit_loss, false, 2)}</td>
          <td class="num mono">${fmtPct(r.statistically_tied_best_rate)}</td>
          <td class="num mono">${fmtPct(r.blunder_10pct_rate)}</td>
          <td class="num mono">${fmtPct(r.invalid_rate)}</td>
          <td class="num mono">${costStr}</td>
        </tr>`;
    })
    .join("");

  document.querySelectorAll("#lb-table th[data-sort]").forEach((th) => {
    if (th.dataset.sort === key) th.setAttribute("aria-sort", dir > 0 ? "ascending" : "descending");
    else th.removeAttribute("aria-sort");
  });
}

document.querySelectorAll("#lb-table th[data-sort] button").forEach((btn) => {
  btn.addEventListener("click", () => {
    const k = btn.parentElement.dataset.sort;
    const lowFirst = ["agent", "mean_crossfit_loss", "blunder_10pct_rate", "invalid_rate", "total_estimated_cost_usd"];
    state.lbSortDir = state.lbSortKey === k ? -state.lbSortDir : lowFirst.includes(k) ? 1 : -1;
    state.lbSortKey = k;
    renderLeaderboardTable();
  });
});

function renderComparisons() {
  $("lb-comparisons").innerHTML =
    `<thead><tr><th>Comparison</th><th class="num">Gap</th><th class="num">95% CI</th><th class="num">p</th><th>Verdict</th></tr></thead><tbody>` +
    state.lbData.comparisons
      .map(
        (c) => `
        <tr>
          <th scope="row">${esc(agentInfo(c.a).name)} <span class="faint">vs</span> ${esc(agentInfo(c.b).name)}</th>
          <td class="num mono">${fmtPct(c.mean_diff, true, 2)}</td>
          <td class="num mono">${fmtPct(c.ci95[0], true, 2)} to ${fmtPct(c.ci95[1], true, 2)}</td>
          <td class="num mono">${c.p_value.toFixed(4)}</td>
          <td>${c.significant ? `<span class="badge-ok">Real gap</span>` : `<span class="badge-warn">No clear gap</span>`}</td>
        </tr>`
      )
      .join("") +
    "</tbody>";
}

function renderPhaseHeatmap() {
  const phases = [
    ["initial_settlement", "Init. settle"],
    ["initial_road", "Init. road"],
    ["mid_game", "Mid game"],
    ["late_game", "Late game"],
    ["robber", "Robber"],
    ["discard", "Discard"],
  ];
  const counts = state.lbData.exam_metadata.phase_counts;
  let html = `<thead><tr><th scope="col">Agent</th>${phases.map(([k, l]) => `<th scope="col">${l}<br/><span class="faint">n=${counts[k]}</span></th>`).join("")}</tr></thead><tbody>`;
  for (const r of state.lbData.leaderboard) {
    html += `<tr><th scope="row" class="hm-agent">${esc(agentInfo(r.agent).name)}</th>`;
    for (const [k] of phases) {
      const { mean_gain_over_random: val, se_gain_over_random: se } = r.by_phase[k];
      // Diverging around zero: red only when the agent did worse than random.
      const bg = val < 0 ? `rgba(229,99,92,${(0.16 + Math.min(0.4, -val * 8)).toFixed(2)})` : `rgba(76,195,138,${(0.06 + Math.min(1, val / 0.21) * 0.6).toFixed(2)})`;
      html += `<td class="hm-cell ${Math.abs(val) < 1.96 * se ? "hm-noise" : ""}" style="background:${bg}" title="${fmtPct(val, true, 2)} ± ${(se * 100).toFixed(2)} (SE)">${val >= 0 ? "+" : ""}${(val * 100).toFixed(1)}</td>`;
    }
    html += "</tr>";
  }
  $("phase-heatmap").innerHTML = html + "</tbody>";
}

function renderLeaderboardScatter() {
  const rows = state.lbData.leaderboard;
  const W = 540, H = 310;
  const pad = { l: 60, r: 24, t: 20, b: 42 };
  const xMin = 30, xMax = 76; // Tied Best %
  const yMin = -0.8, yMax = 11.2; // Gain %
  const sx = (v) => pad.l + ((v - xMin) / (xMax - xMin)) * (W - pad.l - pad.r);
  const sy = (v) => H - pad.b - ((v - yMin) / (yMax - yMin)) * (H - pad.t - pad.b);

  let out = "";
  for (const yv of [0, 2.5, 5, 7.5, 10]) {
    const yy = sy(yv);
    out += `<line x1="${pad.l}" y1="${yy}" x2="${W - pad.r}" y2="${yy}" stroke="rgba(214,188,142,0.12)"/>`;
    out += `<text x="${pad.l - 8}" y="${yy + 4}" text-anchor="end" class="axis-num">${yv ? `+${yv}%` : "0%"}</text>`;
  }
  for (const xv of [35, 45, 55, 65, 75]) {
    out += `<text x="${sx(xv)}" y="${H - 22}" text-anchor="middle" class="axis-num">${xv}%</text>`;
  }
  out += `<text x="${(pad.l + W - pad.r) / 2}" y="${H - 5}" text-anchor="middle" class="axis-title">Moves statistically tied with the best</text>`;
  out += `<text x="12" y="${(pad.t + H - pad.b) / 2}" text-anchor="middle" class="axis-title" transform="rotate(-90 12 ${(pad.t + H - pad.b) / 2})">Gain over random</text>`;

  const offsets = {
    "gemini:gemini-3.8-flash": [-11, -9, "end"],
    "claude-code:claude-opus-5": [-11, 14, "end"],
    "value_fn(base)": [10, -5, "start"],
    "value_fn(contender)": [11, 5, "start"],
    "ollama:gemma4:12b (effort=none)": [-10, 14, "end"],
    "ollama:qwen3:8b (effort=none)": [10, 4, "start"],
    "random(seed=0)": [10, -5, "start"],
    first_legal: [-4, 20, "middle"],
  };
  for (const r of rows) {
    const info = agentInfo(r.agent);
    const front = info.tier === "frontier";
    const col = front ? "#d9a75a" : info.tier === "local" ? "#5ca4f7" : "#8b97ab";
    const cx = sx(r.statistically_tied_best_rate * 100);
    const cy = sy(r.mean_gain_over_random * 100);
    const [dx, dy, anchor] = offsets[r.agent] || [10, 4, "start"];
    out += `<circle cx="${cx}" cy="${cy}" r="${front ? 7 : 5.5}" fill="${col}" stroke="#111621" stroke-width="1.6"><title>${esc(info.name)}: ${fmtPct(r.mean_gain_over_random, true, 2)}</title></circle>`;
    out += `<text x="${cx + dx}" y="${cy + dy}" text-anchor="${anchor}" class="pt-label ${front ? "strong" : ""}">${esc(info.name)}</text>`;
  }
  $("lb-scatter").innerHTML = out;
}

// =========================================================================
// TAB 2: POSITION EXPLORER
// =========================================================================
const PHASE_LABELS = {
  ALL: "All phases",
  initial_settlement: "Initial settlement",
  initial_road: "Initial road",
  mid_game: "Mid game",
  late_game: "Late game",
  robber: "Robber",
  discard: "Discard",
};

function filteredPositions() {
  if (state.phaseFilter === "ALL") return state.positions;
  return state.positions.filter((p) => p.phase === state.phaseFilter);
}

function showPosition(idx) {
  const list = filteredPositions();
  state.posIdx = (idx + list.length) % list.length;
  state.hoveredMoveNum = null;
  state.pinnedMoveNum = null;
  $("pos-select").value = String(state.posIdx);
  renderPositionView();
  syncUrl();
}

function initPositionControls() {
  const host = $("phase-filters");
  host.innerHTML = Object.entries(PHASE_LABELS)
    .map(([p, label]) => {
      const n = p === "ALL" ? state.positions.length : state.positions.filter((x) => x.phase === p).length;
      return `<button class="pill-btn ${p === "ALL" ? "active" : ""}" aria-pressed="${p === "ALL"}" data-phase="${p}">${label} <span class="faint">${n}</span></button>`;
    })
    .join("");
  host.querySelectorAll(".pill-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.phaseFilter = btn.dataset.phase;
      host.querySelectorAll(".pill-btn").forEach((b) => {
        b.classList.toggle("active", b === btn);
        b.setAttribute("aria-pressed", String(b === btn));
      });
      populatePositionSelect();
      showPosition(0);
    });
  });
  $("pos-select").addEventListener("change", (e) => showPosition(Number(e.target.value)));
  $("pos-prev").addEventListener("click", () => showPosition(state.posIdx - 1));
  $("pos-next").addEventListener("click", () => showPosition(state.posIdx + 1));
  populatePositionSelect();
}

function populatePositionSelect() {
  $("pos-select").innerHTML = filteredPositions()
    .map((p, idx) => `<option value="${idx}">${p.id} · ${PHASE_LABELS[p.phase]} (spread ${fmtPct(p.spread)})</option>`)
    .join("");
}

function renderPositionBoard(pos) {
  const byNum = (n) => pos.moves.find((m) => m.move_number === n);
  const selected = pos.models.find((m) => m.key === state.selectedModelKey);
  const shown = byNum(state.hoveredMoveNum ?? state.pinnedMoveNum ?? selected?.chosen_move);

  const markers = [];
  const stacked = new Map();
  const addMarker = (moveNum, tag, color) => {
    const mv = byNum(moveNum);
    if (!mv || mv.target.kind === "other") return;
    const key = JSON.stringify(mv.target);
    const offsetIdx = stacked.get(key) || 0;
    stacked.set(key, offsetIdx + 1);
    markers.push({ target: mv.target, tag, color, offsetIdx });
  };
  addMarker(pos.best_move_number, "BEST", "#4cc38a");
  addMarker(pos.models.find((m) => m.key === "gemini-3.8-flash")?.chosen_move, "GEM", "#5ca4f7");
  addMarker(pos.models.find((m) => m.key === "claude-opus-5")?.chosen_move, "OPUS", "#d9a75a");

  const svg = $("pos-board-svg");
  svg.setAttribute("aria-label", `Catan board for ${pos.id}. ${pos.active_color} to move. Highlighted: ${shown ? shown.label : "none"}`);
  renderCatanBoard(svg, pos.geometry, pos.state, { highlightTarget: shown ? shown.target : null, modelMarkers: markers });
}

function modelVerdict(m) {
  if (!m.valid) return { cls: "badge-bad", text: m.parse_status.toUpperCase(), meta: "scored as a random move" };
  const meta = `rank ${m.rank} · ${fmtPct(m.win_prob)}`;
  if (m.tied_best) return { cls: "badge-ok", text: "Tied best", meta };
  const loss = `${fmtPct(Math.max(0, m.crossfit_loss))} lost`;
  return m.blunder ? { cls: "badge-bad", text: `Blunder, ${loss}`, meta } : { cls: "badge-warn", text: loss, meta };
}

function resChips(hand, prevHand = null) {
  return RES_META.map((rm, i) => {
    const diff = prevHand ? hand[i] - prevHand[i] : 0;
    const cls = `${rm.cls} ${hand[i] ? "" : "res-empty"} ${diff > 0 ? "chip-gain" : diff < 0 ? "chip-spend" : ""}`;
    return `<span class="res-chip ${cls}" title="${hand[i]} ${rm.key}">${rm.short}:${hand[i]}</span>`;
  }).join("");
}

function renderPositionView() {
  const pos = filteredPositions()[state.posIdx];
  if (!pos) return;

  $("pos-phase-badge").textContent = PHASE_LABELS[pos.phase];
  $("pos-title").textContent = `Position ${pos.id}`;
  $("pos-turn-meta").innerHTML = `
    Turn ${pos.turn} &middot; <strong style="color:${PLAYER_COLORS[pos.active_color]}">${pos.active_color}</strong> to move<br/>
    Best move wins <strong>${fmtPct(pos.best_win_prob)}</strong> &middot; average move ${fmtPct(pos.mean_win_prob)}
  `;
  renderPositionBoard(pos);

  $("pos-players-strip").innerHTML = pos.state.players
    .map((pl) => {
      const active = pl.color === pos.active_color;
      return `
      <div class="mini-player ${active ? "active-turn" : ""}">
        <div class="mini-player-top"><span>${dot(pl.color)}${pl.color}</span><span class="mono">${active ? pl.actual_vp : pl.vp} VP</span></div>
        <div class="mini-player-sub">${pl.hand_total} cards &middot; ${pl.dev_cards} dev &middot; ${pl.knights} knight${pl.knights === 1 ? "" : "s"}${pl.longest_road ? " · Longest Road" : ""}${pl.largest_army ? " · Largest Army" : ""}</div>
        ${active ? `<div class="res-chips">${resChips(pl.hand)}</div>` : ""}
      </div>`;
    })
    .join("");

  // Model picks
  const mHost = $("pos-models-grid");
  mHost.innerHTML = pos.models
    .map((m) => {
      const v = modelVerdict(m);
      const sel = m.key === state.selectedModelKey;
      const move = m.valid ? esc(m.chosen_label) : "No usable answer: the reply hit its token limit before naming a move.";
      return `
        <div class="model-pick-card ${sel ? "selected" : ""}" data-model="${m.key}">
          <button class="mp-head" aria-expanded="${sel}">
            <span class="mp-top">
              <span class="mp-name">${esc(m.label)}</span>
              <span class="mp-badges"><span class="dim">${v.meta}</span><span class="${v.cls}">${v.text}</span></span>
            </span>
            <span class="mp-move">${move}</span>
          </button>
          <div class="mp-reasoning" tabindex="0" role="region" aria-label="${esc(m.label)} raw answer">${esc(m.reasoning || (m.key === "value_fn" ? "Heuristic bot: it scores each move with a fixed formula and writes no explanation." : "(empty response)"))}</div>
        </div>`;
    })
    .join("");
  mHost.querySelectorAll(".mp-head").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedModelKey = btn.parentElement.dataset.model;
      state.pinnedMoveNum = null;
      mHost.querySelectorAll(".mp-head").forEach((b) => {
        b.setAttribute("aria-expanded", String(b === btn));
        b.parentElement.classList.toggle("selected", b === btn);
      });
      markPinned();
      renderPositionBoard(pos);
    });
  });

  // Every legal move, so no model's pick is ever missing from the list.
  const picksByMove = new Map();
  for (const m of pos.models) {
    if (m.valid) picksByMove.set(m.chosen_move, [...(picksByMove.get(m.chosen_move) || []), MODEL_TAGS[m.key]]);
  }
  const tied = pos.moves.filter((m) => m.tied_best).length;
  $("pos-moves-sub").textContent = `${pos.moves.length} legal moves, 128 playouts each. ${tied === 1 ? "One move stands alone at the top." : `The green ${tied} are statistically tied for best.`}`;

  const listEl = $("pos-moves-list");
  listEl.innerHTML = pos.moves
    .map((mv) => {
      const picks = picksByMove.get(mv.move_number) || [];
      const barW = (mv.win_prob / Math.max(pos.best_win_prob, 0.01)) * 100;
      return `
        <button class="move-row ${mv.tied_best ? "tied-move" : ""}" data-move="${mv.move_number}" aria-pressed="false">
          <span class="move-idx">${mv.rank}</span>
          <span class="move-label">${esc(mv.label)}${picks.map((p) => `<span class="pick-tag">${p}</span>`).join("")}</span>
          <span class="move-prob-col">
            <span title="± ${fmtPct(mv.se)} standard error">${fmtPct(mv.win_prob)}</span>
            <span class="move-bar-bg"><span class="move-bar-fill" style="width:${barW.toFixed(1)}%"></span></span>
          </span>
        </button>`;
    })
    .join("");
  listEl.scrollTop = 0;

  const markPinned = () =>
    listEl.querySelectorAll(".move-row").forEach((r) => r.setAttribute("aria-pressed", String(Number(r.dataset.move) === state.pinnedMoveNum)));
  listEl.querySelectorAll(".move-row").forEach((row) => {
    const num = Number(row.dataset.move);
    const preview = (n) => () => {
      if (state.hoveredMoveNum === n) return;
      state.hoveredMoveNum = n;
      renderPositionBoard(pos);
    };
    row.addEventListener("mouseenter", preview(num));
    row.addEventListener("focus", preview(num));
    row.addEventListener("mouseleave", preview(null));
    row.addEventListener("blur", preview(null));
    row.addEventListener("click", () => {
      state.pinnedMoveNum = state.pinnedMoveNum === num ? null : num; // tap-to-pin: touch has no hover
      markPinned();
      renderPositionBoard(pos);
    });
  });
}

// =========================================================================
// TAB 3: ARENA REPLAY
// =========================================================================
const EVENT_ICONS = {
  START: "🏝️",
  ROLL: "🎲",
  BUILD_SETTLEMENT: "🏠",
  BUILD_CITY: "🏰",
  BUILD_ROAD: "🛤️",
  MOVE_ROBBER: "🏴‍☠️",
  TRADE_OFFER: "📣",
  TRADE_RESPONSES: "💬",
  TRADE_CANCEL: "🚫",
  CONFIRM_TRADE: "🤝",
  MARITIME_TRADE: "⚓",
  BUY_DEVELOPMENT_CARD: "🃏",
  DISCARD: "📉",
};
const eventIcon = (type) => EVENT_ICONS[type] || (type.startsWith("PLAY_") ? "⚡" : "▸");
const AWARD_NAMES = { longest_road: "Longest Road", largest_army: "Largest Army" };

/** Undo the exporter's delta encoding and precompute the running tallies the UI shows per step. */
function hydrateGame(g) {
  let full = {};
  let roll = null;
  const deals = Object.fromEntries(g.seats.map((s) => [s.color, 0]));
  for (const step of g.steps) {
    full = { ...full, ...step.state };
    step.state = full;
    if (step.event.type === "ROLL") roll = { turn: step.turn, number: step.event.dice[2], robber: full.robber };
    step.roll = roll && roll.turn === step.turn ? roll : null;
    if (step.event.type === "CONFIRM_TRADE") {
      deals[step.event.color]++;
      deals[step.event.partner]++;
    }
    step.deals = { ...deals };
    if (step.event.trade !== undefined) g.trades[step.event.trade].end_step = step.idx;
  }
  return g;
}

const curGame = () => state.games[state.gameIdx];

function stopPlayback() {
  if (!state.playTimer) return;
  clearTimeout(state.playTimer);
  state.playTimer = null;
  $("arena-play-btn").innerHTML = "&#9654; Play";
  $("arena-move-banner").setAttribute("aria-live", "polite");
  syncUrl();
}

function stepDurationMs(step, baseMs) {
  const ev = step.event;
  const weight =
    { TRADE_OFFER: 1.6, TRADE_RESPONSES: 2, TRADE_CANCEL: 1.3, CONFIRM_TRADE: 1.9, MOVE_ROBBER: 1.4, BUILD_CITY: 1.25, BUILD_ROAD: 0.85 }[ev.type] ||
    (ev.gains ? 1.3 : 1);
  return Math.round(baseMs * weight * (step.talk ? 1.35 : 1));
}

function scheduleNextPlayTick() {
  const g = curGame();
  const delay = stepDurationMs(g.steps[state.stepIdx], Number($("arena-speed").value));
  state.playTimer = setTimeout(() => {
    goToStep(state.stepIdx + 1, 1);
    if (state.stepIdx >= g.steps.length - 1) stopPlayback();
    else scheduleNextPlayTick();
  }, delay);
}

function togglePlayback() {
  if (state.playTimer) {
    stopPlayback();
    return;
  }
  const last = curGame().steps.length - 1;
  if (state.stepIdx >= last) goToStep(0, 0);
  $("arena-play-btn").innerHTML = "&#10074;&#10074; Pause";
  $("arena-move-banner").setAttribute("aria-live", "off"); // autoplay would flood a screen reader
  goToStep(state.stepIdx + 1, 1); // move immediately, so Play never feels dead
  scheduleNextPlayTick();
}

/** dir 1 animates the arrival; 0 or -1 shows the finished state. */
function goToStep(nextIdx, dir = 0) {
  const g = curGame();
  const clamped = Math.max(0, Math.min(g.steps.length - 1, Math.trunc(nextIdx) || 0));
  if (clamped === state.stepIdx) return;
  state.stepIdx = clamped;
  state.lastStepDir = dir;
  renderArenaStep();
  if (!state.playTimer) syncUrl();
}

/** Manual navigation always takes over from autoplay. */
function manualStep(idx, dir) {
  stopPlayback();
  goToStep(idx, dir);
}

function jumpTurn(delta) {
  const { steps } = curGame();
  const cur = steps[state.stepIdx].turn;
  const startOf = (t) => steps.findIndex((s) => s.turn === t);
  if (delta > 0) {
    const idx = steps.findIndex((s) => s.turn > cur);
    manualStep(idx >= 0 ? idx : steps.length - 1, 1);
  } else {
    // First press rewinds to the start of this turn, the next one goes to the turn before.
    const idx = state.stepIdx > startOf(cur) || cur === 0 ? startOf(cur) : startOf(steps[startOf(cur) - 1].turn);
    manualStep(idx, -1);
  }
}

function jumpNextTrade() {
  const { trades } = curGame();
  if (!trades.length) return;
  const next = trades.find((t) => t.step > state.stepIdx) || trades[0]; // wraps to the first negotiation
  manualStep(next.step, 1);
}

function selectGame(idx) {
  stopPlayback();
  state.gameIdx = idx;
  state.stepIdx = 0;
  state.lastStepDir = 0;
  document.querySelectorAll("#arena-game-switcher .pill-btn").forEach((b, i) => {
    b.classList.toggle("active", i === idx);
    b.setAttribute("aria-pressed", String(i === idx));
  });
  renderArenaGameMeta();
  renderArenaStep();
  syncUrl();
}

function initArenaControls() {
  const sw = $("arena-game-switcher");
  sw.innerHTML = state.games
    .map((g, idx) => {
      const winner = agentInfo(g.winner_agent).name;
      const siblings = state.games.filter((x) => x.suite === g.suite);
      const title = siblings.length > 1 ? `${g.suite}, game ${siblings.indexOf(g) + 1}` : g.suite;
      return `<button class="pill-btn game-btn" data-gidx="${idx}"><strong>${esc(title)}</strong><span class="faint">${esc(winner)} wins &middot; ${g.total_trades_completed} deals</span></button>`;
    })
    .join("");
  sw.querySelectorAll(".pill-btn").forEach((btn) => btn.addEventListener("click", () => selectGame(Number(btn.dataset.gidx))));

  // Scrubbing can fire far faster than a frame; draw only the latest position.
  let scrubFrame = 0;
  $("arena-scrubber").addEventListener("input", (e) => {
    stopPlayback();
    const target = Number(e.target.value);
    cancelAnimationFrame(scrubFrame);
    scrubFrame = requestAnimationFrame(() => goToStep(target, target === state.stepIdx + 1 ? 1 : 0));
  });
  $("arena-play-btn").addEventListener("click", togglePlayback);
  $("arena-first").addEventListener("click", () => manualStep(0, -1));
  $("arena-prev-turn").addEventListener("click", () => jumpTurn(-1));
  $("arena-step-back").addEventListener("click", () => manualStep(state.stepIdx - 1, -1));
  $("arena-step-fwd").addEventListener("click", () => manualStep(state.stepIdx + 1, 1));
  $("arena-next-turn").addEventListener("click", () => jumpTurn(1));
  $("arena-next-trade").addEventListener("click", jumpNextTrade);
  $("arena-speed").addEventListener("change", () => {
    if (!state.playTimer) return;
    clearTimeout(state.playTimer);
    scheduleNextPlayTick();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stopPlayback();
  });
  $("arena-vp-svg").addEventListener("click", (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const relX = ((e.clientX - rect.left) / rect.width) * VP.W;
    const frac = Math.max(0, Math.min(1, (relX - VP.l) / (VP.W - VP.l - VP.r)));
    manualStep(Math.round(frac * (curGame().steps.length - 1)), 0);
  });

  const feedTabs = [...document.querySelectorAll(".feed-tab")];
  wireTabs(feedTabs, (tab) => {
    state.feedTab = tab.dataset.feed;
    $("arena-feed-body").setAttribute("aria-labelledby", tab.id);
    renderArenaFeed();
  });
  $("arena-feed-body").addEventListener("click", (e) => {
    const el = e.target.closest("[data-step]");
    if (el) manualStep(Number(el.dataset.step), 1);
  });

  window.addEventListener("keydown", (e) => {
    if (activeTab() !== "arena" || e.ctrlKey || e.metaKey || e.altKey) return; // leave Alt+Left etc. to the browser
    const el = e.target;
    if (["INPUT", "SELECT", "TEXTAREA"].includes(el.tagName)) return;
    const actions = {
      ArrowRight: () => (e.shiftKey ? jumpTurn(1) : manualStep(state.stepIdx + 1, 1)),
      ArrowLeft: () => (e.shiftKey ? jumpTurn(-1) : manualStep(state.stepIdx - 1, -1)),
      Home: () => manualStep(0, -1),
      End: () => manualStep(curGame().steps.length - 1, 0),
      KeyT: jumpNextTrade,
    };
    if (e.code === "Space") {
      // A keyboard user pressing Space on a focused control means that control, not Play.
      if (el.tagName === "BUTTON" && el.matches(":focus-visible")) return;
      e.preventDefault();
      if (!e.repeat) togglePlayback();
    } else if (actions[e.code]) {
      e.preventDefault();
      actions[e.code]();
    }
  });
}

function renderArenaGameMeta() {
  const g = curGame();
  const winner = agentInfo(g.winner_agent).name;
  $("arena-headline").textContent = `${winner} (${g.winner_color}) wins in ${g.turns} turns`;
  const pills = [`${g.version} · seed ${g.board_seed}`, `${g.total_trades_offered} offers → ${g.total_trades_completed} deals`];
  if (g.features.counter_offers) pills.push(`${g.total_counters_made} counters (${g.total_counters_completed} taken)`);
  pills.push(`$${g.total_cost_usd.toFixed(2)} cash${g.total_list_equiv_cost_usd ? ` + $${g.total_list_equiv_cost_usd.toFixed(2)} plan equiv.` : ""}`);
  $("arena-game-pills").innerHTML = pills.map((p) => `<span class="meta-pill">${esc(p)}</span>`).join("");

  const complete = g.run_games_completed >= g.run_games_planned;
  const off = [!g.features.counter_offers && "counter-offers", !g.features.chat && "table talk", !g.features.notes && "private notes"].filter(Boolean);
  $("arena-disclosure").textContent =
    `Recorded game, ${complete ? `picked from a ${g.run_games_planned}-game run` : `from an exhibition run that finished ${g.run_games_completed} of ${g.run_games_planned} planned games`}. ` +
    `One game says little about which model is stronger.` +
    (off.length ? ` This run had ${new Intl.ListFormat("en").format(off)} switched off.` : "");

  $("arena-scrubber").max = String(g.steps.length - 1);
  renderVPChart(g);
}

const DIE_PIPS = {
  1: [[12, 12]],
  2: [[7, 7], [17, 17]],
  3: [[7, 7], [12, 12], [17, 17]],
  4: [[7, 7], [17, 7], [7, 17], [17, 17]],
  5: [[7, 7], [17, 7], [12, 12], [7, 17], [17, 17]],
  6: [[7, 6.5], [17, 6.5], [7, 12], [17, 12], [7, 17.5], [17, 17.5]],
};

function renderCatanDie(val, isRed) {
  const [bg, rim, pip] = isRed ? ["#c92b28", "#7c1412", "#fff7e8"] : ["#eab838", "#9c7012", "#9c1919"];
  const dots = DIE_PIPS[val].map(([x, y]) => `<circle cx="${x}" cy="${y}" r="2.1" fill="${pip}"/>`).join("");
  return `<svg class="die-svg" viewBox="0 0 24 24" aria-hidden="true"><rect x="1" y="1" width="22" height="22" rx="4.5" fill="${bg}" stroke="${rim}" stroke-width="1.4"/><rect x="2.2" y="2.2" width="19.6" height="4" rx="2" fill="#ffffff" opacity="0.16"/>${dots}</svg>`;
}

function eventDetail(ev) {
  const parts = [];
  if (ev.type === "ROLL" && ev.dice[2] !== 7 && !Object.keys(ev.gains).length) parts.push("Nobody collects");
  if (ev.type === "CONFIRM_TRADE") parts.push(`${fmtResMap(ev.give)} ↔ ${fmtResMap(ev.ask)}`);
  if (ev.type === "DISCARD") parts.push(fmtResMap(ev.cards));
  if (ev.type === "BUY_DEVELOPMENT_CARD") parts.push(`Drew ${ev.card}`);
  if (ev.type === "MOVE_ROBBER") parts.push(ev.stolen ? `Steals 1 ${ev.stolen} from ${ev.victim}` : "Nothing to steal");
  if (ev.gains) for (const [col, m] of Object.entries(ev.gains)) parts.push(`${col} +${fmtResMap(m)}`);
  for (const a of ev.awards || []) {
    parts.push(a.color ? `${a.color} takes ${AWARD_NAMES[a.award]}${a.from ? ` from ${a.from}` : ""} (+2 VP)` : `${a.from} loses ${AWARD_NAMES[a.award]}`);
  }
  return parts.join(" · ");
}

function renderArenaStep() {
  const g = curGame();
  const step = g.steps[state.stepIdx];
  const prevStep = state.stepIdx > 0 ? g.steps[state.stepIdx - 1] : null;
  const ev = step.event;
  const animate = state.lastStepDir > 0 && motionOn;
  const nameOf = new Map(g.seats.map((s) => [s.color, agentInfo(s.agent)]));

  $("arena-turn-badge").textContent = `${step.setup ? "Setup" : `Turn ${step.turn}`} · ${step.active_color}`;
  const scrub = $("arena-scrubber");
  scrub.value = String(state.stepIdx);
  scrub.setAttribute("aria-valuetext", `Step ${state.stepIdx} of ${g.steps.length - 1}, turn ${step.turn}: ${ev.label}`);
  $("arena-frame-readout").textContent = `Step ${state.stepIdx} / ${g.steps.length - 1} · T${step.turn}`;

  const diceBox = $("arena-dice-box");
  diceBox.classList.remove("dice-animate");
  if (step.dice_roll) {
    const [d1, d2, sum] = step.dice_roll;
    diceBox.innerHTML = `${renderCatanDie(d1, true)}${renderCatanDie(d2, false)}<span class="die-sum" aria-label="Rolled ${sum}">${sum}</span>`;
    if (ev.type === "ROLL" && animate) {
      void diceBox.offsetWidth; // restart the tumble
      diceBox.classList.add("dice-animate");
    }
  } else {
    diceBox.innerHTML = `<span class="faint">${step.setup ? "Placement" : "Before the roll"}</span>`;
  }

  // Labels start with the seat color; the banner names the agent instead of saying it twice.
  const actor = ev.type === "TRADE_RESPONSES" || ev.type === "START" ? null : ev.color;
  const who = actor ? `<strong style="color:${PLAYER_COLORS[actor]}">${esc(nameOf.get(actor).name)}</strong> ` : "";
  const what = actor && ev.label.startsWith(`${actor} `) ? ev.label.slice(actor.length + 1) : ev.label;
  const detail = eventDetail(ev);
  const quotes = (step.talk || [])
    .map((m) => `<p class="banner-quote"><strong style="color:${PLAYER_COLORS[m.speaker]}">${esc(nameOf.get(m.speaker).name)}</strong> “${esc(m.msg)}”</p>`)
    .join("");
  const banner = $("arena-move-banner");
  banner.innerHTML = `
    <div class="banner-inner ${animate ? "banner-pop" : ""}">
      <p class="banner-main"><span class="move-icon" aria-hidden="true">${eventIcon(ev.type)}</span>${who}<span>${esc(what)}</span></p>
      ${detail ? `<p class="banner-sub">${esc(detail)}</p>` : ""}
      ${quotes}
    </div>`;
  banner.scrollTop = 0;

  const plByColor = new Map(step.state.players.map((p) => [p.color, p]));
  const board = $("arena-board-svg");
  board.setAttribute("aria-label", `Catan board, ${step.setup ? "setup" : `turn ${step.turn}`}. ${ev.label}`);
  renderCatanBoard(board, g.geometry, step.state, {
    roll: step.roll,
    anim: { event: ev, animateForward: animate },
    table: {
      activeColor: step.active_color,
      trade: ev.trade === undefined ? null : g.trades[ev.trade],
      seats: g.seats.map((s) => ({
        color: s.color,
        name: nameOf.get(s.color).seat || nameOf.get(s.color).name,
        vp: plByColor.get(s.color).actual_vp,
        cards: plByColor.get(s.color).hand_total,
      })),
    },
  });
  renderArenaSeats(g, step, animate ? prevStep : null);
  moveVPCursor(g);
  renderArenaFeed();
}

function renderArenaSeats(g, step, prevStep) {
  const isOver = state.stepIdx === g.steps.length - 1;
  const partner = step.event.type === "CONFIRM_TRADE" ? step.event.partner : null;
  $("arena-seats-grid").innerHTML = g.seats
    .map((s) => {
      const pl = step.state.players.find((p) => p.color === s.color);
      const prev = prevStep && prevStep.state.players.find((p) => p.color === s.color);
      const vpDelta = prev ? pl.actual_vp - prev.actual_vp : 0;
      const hidden = pl.actual_vp - pl.vp;
      const won = isOver && s.won;
      const isActive = step.active_color === s.color || partner === s.color;
      return `
        <div class="seat-card ${isActive ? "active-seat" : ""} ${won ? "winner-seat" : ""}">
          <div class="seat-head">
            <span class="seat-agent">${dot(s.color)}${esc(agentInfo(s.agent).name)}</span>
            <span class="seat-vp">${pl.actual_vp} VP${vpDelta ? `<span class="vp-delta ${vpDelta < 0 ? "vp-loss" : ""}">${vpDelta > 0 ? "+" : ""}${vpDelta}</span>` : ""}</span>
          </div>
          <div class="vp-bar"><div class="vp-bar-fill" style="width:${Math.min(100, pl.actual_vp * 10)}%;background:${PLAYER_COLORS[s.color]}"></div></div>
          <div class="res-chips">${resChips(pl.hand, prev ? prev.hand : null)}</div>
          <div class="seat-badges">
            <span>${pl.hand_total} cards</span>
            <span>${pl.dev_cards} dev</span>
            <span>${pl.knights} knight${pl.knights === 1 ? "" : "s"}</span>
            <span>${step.deals[s.color]} deals</span>
            ${hidden ? `<span class="crown-badge" title="Victory point cards the other players cannot see">${hidden} VP hidden</span>` : ""}
            ${pl.longest_road ? `<span class="crown-badge">Longest Road</span>` : ""}
            ${pl.largest_army ? `<span class="crown-badge">Largest Army</span>` : ""}
            ${won ? `<span class="crown-badge">Winner</span>` : ""}
          </div>
        </div>`;
    })
    .join("");
}

// The VP lines are fixed per game; only the cursor moves with the replay.
const VP = { W: 640, H: 180, l: 28, r: 16, t: 12, b: 34 };
const vpX = (g, i) => VP.l + (i / (g.steps.length - 1)) * (VP.W - VP.l - VP.r);

function renderVPChart(g) {
  const top = Math.max(10, ...g.seats.map((s) => s.final_vp)) + 0.5;
  const sy = (vp) => VP.H - VP.b - (vp / top) * (VP.H - VP.t - VP.b);
  let out = "";
  for (const vp of [0, 5, 10]) {
    out += `<line x1="${VP.l}" y1="${sy(vp)}" x2="${VP.W - VP.r}" y2="${sy(vp)}" stroke="${vp === 10 ? "rgba(217,167,90,0.5)" : "rgba(214,188,142,0.14)"}"/>`;
    out += `<text x="${VP.l - 7}" y="${sy(vp) + 3.5}" text-anchor="end" class="axis-num">${vp}</text>`;
  }
  for (let turn = 10; turn < g.turns; turn += 10) {
    const i = g.steps.findIndex((s) => s.turn >= turn);
    out += `<text x="${vpX(g, i).toFixed(1)}" y="${VP.H - 6}" text-anchor="middle" class="axis-num">T${turn}</text>`;
  }
  for (const t of g.trades) {
    if (t.deal_step === undefined) continue;
    const x = vpX(g, t.deal_step).toFixed(1);
    out += `<line x1="${x}" x2="${x}" y1="${VP.H - VP.b + 4}" y2="${VP.H - VP.b + 11}" stroke="#4cc38a" stroke-width="2"/>`;
  }
  // Step lines, nudged apart so tied players stay visible.
  g.seats.forEach((s, k) => {
    const nudge = (k - 1.5) * 1.7;
    let d = "";
    let last = null;
    g.steps.forEach((st, i) => {
      const vp = st.state.players.find((p) => p.color === s.color).actual_vp;
      if (vp === last) return;
      const y = (sy(vp) + nudge).toFixed(1);
      d += last === null ? `M${vpX(g, i).toFixed(1)},${y}` : `H${vpX(g, i).toFixed(1)}V${y}`;
      last = vp;
    });
    out += `<path fill="none" stroke="${PLAYER_COLORS[s.color]}" stroke-width="${s.won ? 2.8 : 1.7}" stroke-opacity="${s.won ? 1 : 0.8}" d="${d}H${VP.W - VP.r}"/>`;
  });
  out += `<line id="arena-vp-cursor" y1="${VP.t - 4}" y2="${VP.H - VP.b + 12}" stroke="#eef1f6" stroke-width="1.4"/>`;
  $("arena-vp-svg").innerHTML = out;
}

function moveVPCursor(g) {
  const cursor = $("arena-vp-cursor");
  cursor.setAttribute("x1", vpX(g, state.stepIdx));
  cursor.setAttribute("x2", vpX(g, state.stepIdx));
}

/** Trade card showing only what has happened by `uptoStep`, so the replay never spoils an outcome. */
function renderTradeCard(g, tr, uptoStep) {
  const seats = new Map(g.seats.map((s) => [s.color, agentInfo(s.agent).name]));
  const answered = uptoStep > tr.step;
  const settled = uptoStep >= tr.end_step;
  const done = settled && tr.deal_step !== undefined;
  const badge = !answered
    ? `<span class="badge-warn">Waiting for answers</span>`
    : !settled
    ? `<span class="badge-warn">Deciding</span>`
    : done
    ? `<span class="badge-ok">${tr.resolution === "counter" ? "Counter accepted" : "Deal"} with ${tr.partner}</span>`
    : `<span class="badge-bad">${tr.resolution === "cancel" ? "Walked away" : "No takers"}</span>`;

  const verbs = { accept: "accepts", reject: "declines", counter: "counters" };
  const resps = !answered
    ? ""
    : tr.responses
        .map((r) => {
          const verb = r.auto_rejected ? "can't pay (not asked)" : verbs[r.decision];
          const terms = r.decision === "counter" ? ` <span class="mono gold">gives ${fmtResMap(r.counter_give)} for ${fmtResMap(r.counter_ask)}</span>` : "";
          return `<div class="trade-resp" style="border-color:${PLAYER_COLORS[r.responder]}"><strong>${esc(seats.get(r.responder))}</strong> ${verb}${terms}${r.message ? `<span class="resp-quote">“${esc(r.message)}”</span>` : ""}</div>`;
        })
        .join("");
  const closing = g.steps[tr.end_step];
  const closingTalk = settled && closing.event.type !== "TRADE_RESPONSES" ? closing.talk || [] : [];

  return `
    <div class="trade-card ${done ? "completed" : ""}">
      <div class="trade-head">
        <span>${dot(tr.offerer)}<strong>${esc(seats.get(tr.offerer))}</strong> <span class="faint">offers</span></span>${badge}
      </div>
      <div class="trade-swap">Gives <strong>${fmtResMap(tr.give)}</strong> &harr; wants <strong>${fmtResMap(tr.ask)}</strong></div>
      ${tr.message ? `<div class="talk-msg">“${esc(tr.message)}”</div>` : ""}
      ${resps}
      ${done && tr.resolution === "counter" ? `<div class="trade-swap final-terms">Final terms: gave <strong>${fmtResMap(tr.executed_give)}</strong> &harr; got <strong>${fmtResMap(tr.executed_ask)}</strong></div>` : ""}
      ${closingTalk.map((m) => `<div class="talk-msg">“${esc(m.msg)}”</div>`).join("")}
    </div>`;
}

function renderTurnFeed(g, step) {
  const cur = state.stepIdx;
  const turnSteps = g.steps.filter((s) => s.turn === step.turn && s.setup === step.setup);
  const names = new Map(g.seats.map((s) => [s.color, agentInfo(s.agent).name]));
  let html = `<h4 class="feed-section-label">${step.setup ? "Setup" : `Turn ${step.turn}`} &middot; ${esc(names.get(step.active_color))}</h4>`;
  for (const s of turnSteps) {
    const isTrade = s.event.trade !== undefined;
    html += `<button class="step-row ${s.idx === cur ? "current-step" : s.idx > cur ? "future-step" : ""}" data-step="${s.idx}" ${s.idx === cur ? 'aria-current="step"' : ""}><span><span aria-hidden="true">${eventIcon(s.event.type)}</span> ${esc(s.idx > cur && isTrade && s.event.type !== "TRADE_OFFER" ? "…" : s.event.label)}</span><span class="mono faint">#${s.idx}</span></button>`;
    if (s.idx > cur) continue;
    // One card per negotiation, placed at its latest revealed step.
    if (isTrade) {
      const next = g.steps[s.idx + 1];
      if (s.idx === cur || !next || next.event.trade !== s.event.trade) html += renderTradeCard(g, g.trades[s.event.trade], cur);
    }
    for (const m of (s.talk || []).filter((x) => !x.event.startsWith("trade_"))) {
      html += `<div class="talk-bubble" style="border-color:${PLAYER_COLORS[m.speaker]}"><strong>${esc(names.get(m.speaker))}</strong> <span class="talk-msg">“${esc(m.msg)}”</span></div>`;
    }
  }
  return html;
}

function renderNotesFeed(g) {
  if (!g.features.notes) return `<p class="feed-empty">This run did not give models a private notepad.</p>`;
  const latest = {};
  for (let i = 0; i <= state.stepIdx; i++) {
    for (const [color, text] of Object.entries(g.steps[i].notes || {})) latest[color] = { text, step: i };
  }
  const seats = g.seats.filter((s) => latest[s.color]);
  if (!seats.length) return `<p class="feed-empty">No notes yet. Each model can keep a short private note that only it sees.</p>`;
  return seats
    .map((s) => {
      const n = latest[s.color];
      return `
        <div class="note-box ${n.step === state.stepIdx ? "note-fresh" : ""}">
          <div class="note-box-head"><span>${dot(s.color)}${esc(agentInfo(s.agent).name)}</span><button class="link-btn" data-step="${n.step}">written at step ${n.step}</button></div>
          <div class="note-text">${esc(n.text)}</div>
        </div>`;
    })
    .join("");
}

function renderLedgerFeed(g) {
  if (!g.trades.length) return `<p class="feed-empty">No trades in this game.</p>`;
  const names = new Map(g.seats.map((s) => [s.color, agentInfo(s.agent).name]));
  return (
    `<h4 class="feed-section-label">All ${g.trades.length} negotiations (contains spoilers)</h4>` +
    g.trades
      .map((t) => {
        const deal = t.deal_step !== undefined;
        const [give, ask] = deal ? [t.executed_give, t.executed_ask] : [t.give, t.ask];
        const result = deal ? `${t.resolution === "counter" ? "counter from" : "deal with"} ${names.get(t.partner)}` : t.resolution === "cancel" ? "walked away" : "no takers";
        return `<button class="ledger-row ${deal ? "deal" : ""}" data-step="${t.step}"><span class="mono faint">T${t.turn}</span><span>${dot(t.offerer)}${esc(names.get(t.offerer))}: ${fmtResMap(give)} &harr; ${fmtResMap(ask)}</span><span class="${deal ? "emerald" : "faint"}">${esc(result)}</span></button>`;
      })
      .join("")
  );
}

function renderArenaFeed() {
  const g = curGame();
  const step = g.steps[state.stepIdx];
  const body = $("arena-feed-body");
  const keepScroll = body.dataset.view === `${state.gameIdx}:${state.feedTab}` && state.feedTab !== "all" ? body.scrollTop : 0;
  body.dataset.view = `${state.gameIdx}:${state.feedTab}`;
  body.innerHTML = state.feedTab === "all" ? renderTurnFeed(g, step) : state.feedTab === "notes" ? renderNotesFeed(g) : renderLedgerFeed(g);
  body.scrollTop = keepScroll;
  // Keep the current event in view inside the panel, without ever scrolling the page.
  const cur = body.querySelector(".current-step");
  if (cur) body.scrollTop = Math.max(0, cur.offsetTop - body.offsetTop - 60);
}

// =========================================================================
// Boot
// =========================================================================
async function loadJson(path) {
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
  return r.json();
}

/** Load one tab's data; a failure is reported in that tab and leaves the others working. */
async function bootTab(id, path, start) {
  const section = $(`tab-${id}`);
  try {
    start(await loadJson(path));
    section.removeAttribute("aria-busy");
  } catch (err) {
    console.error(err);
    section.removeAttribute("aria-busy");
    section.innerHTML = `<div class="card"><h2>This view could not load</h2><p class="card-sub">${esc(err.message)}. Serve the <code>docs/</code> folder over HTTP and reload.</p></div>`;
  }
}

async function boot() {
  // Deep links: ?tab=leaderboard|positions|arena&pos=<id or index>&game=0&step=25
  const params = new URLSearchParams(window.location.search);
  const intParam = (name) => {
    const n = Number.parseInt(params.get(name) ?? "", 10);
    return Number.isNaN(n) ? null : n;
  };
  const wanted = navTabs.find((t) => t.dataset.tab === params.get("tab"));
  if (wanted) wanted.click();

  await Promise.all([
    bootTab("leaderboard", "data/leaderboard.json", (lb) => {
      state.lbData = lb;
      renderLeaderboardView();
    }),
    bootTab("positions", "data/positions.json", (pos) => {
      state.positions = pos.positions;
      initPositionControls();
      const byId = state.positions.findIndex((p) => p.id === params.get("pos"));
      const n = byId >= 0 ? byId : intParam("pos");
      showPosition(n !== null && n >= 0 && n < state.positions.length ? n : 0);
    }),
    bootTab("arena", "data/arena_games.json", (arena) => {
      state.games = arena.games.map(hydrateGame);
      initArenaControls();
      const gi = intParam("game");
      selectGame(gi !== null && gi >= 0 && gi < state.games.length ? gi : 0);
      goToStep(intParam("step") ?? intParam("frame") ?? 0, 1);
    }),
  ]);
  urlReady = true;
}

boot();
