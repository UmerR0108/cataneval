import type { Seat } from "@/three/pieces";
import type { Terrain } from "@/three/terrain";

export type Res = "WOOD" | "BRICK" | "SHEEP" | "WHEAT" | "ORE";
export type ResMap = Partial<Record<Res, number>>;
export type Coord = [number, number, number];
export interface Tile { id: number; coord: Coord; cx: number; cy: number; resource: Terrain; number: number | null; pips: number; nodes: number[] }
export interface Port { resource: string; ratio: string; x: number; y: number; nodes: [number, number] }
export interface Geometry { tiles: Tile[]; nodes: Record<string, [number, number]>; ports: Port[] }
export interface Building { node: number; color: Seat; kind: "SETTLEMENT" | "CITY" }
export interface Road { edge: [number, number]; color: Seat }
export interface Player { color: Seat; vp: number; actual_vp?: number; hand_total: number; hand?: number[]; knights: number; dev_cards: number; longest_road: boolean; largest_army: boolean }
export interface BoardState { robber: Coord; buildings: Building[]; roads: Road[]; players: Player[] }
export type Target = { kind: "node"; node: number } | { kind: "edge"; edge: [number, number] } | { kind: "hex"; coord: Coord } | { kind: "other" };
export interface Move { move_number: number; label: string; action_type: string; target: Target; win_prob: number; se: number; crossfit_loss: number; rank: number; tied_best: boolean; is_best: boolean }
export interface ModelPick { key: string; label: string; chosen_move: number | null; chosen_label: string; win_prob: number; crossfit_loss: number; rank: number; tied_best: boolean; blunder: boolean; valid: boolean; parse_status: string; reasoning: string }
export interface Position { id: string; phase: string; turn: number; active_color: Seat; best_move_number: number; best_win_prob: number; mean_win_prob: number; spread: number; geometry: Geometry; state: BoardState; moves: Move[]; models: ModelPick[] }

export interface Talk { speaker: Seat; event: string; msg: string }
export interface GameEvent {
  type: string; color: Seat; label: string; node?: number; edge?: [number, number]; dice?: [number, number, number]; gains?: Partial<Record<Seat, ResMap>>;
  trade?: number; partner?: Seat; give?: ResMap; ask?: ResMap; cards?: ResMap; card?: string; stolen?: string; victim?: Seat; awards?: { award: string; color?: Seat; from?: Seat }[];
}
export interface Step { idx: number; turn: number; setup: boolean; active_color: Seat; dice_roll: [number, number, number] | null; event: GameEvent; state: BoardState; talk?: Talk[]; notes?: Partial<Record<Seat, string>>; roll: { number: number } | null; deals: Record<Seat, number> }
export interface TradeResponse { responder: Seat; decision: "accept" | "reject" | "counter"; auto_rejected: boolean; message: string; counter_give?: ResMap; counter_ask?: ResMap }
export interface Trade { id: number; turn: number; offerer: Seat; give: ResMap; ask: ResMap; message: string; responses: TradeResponse[]; partner: Seat | null; resolution: string; step: number; end_step: number; deal_step?: number; executed_give?: ResMap; executed_ask?: ResMap }
export interface Game {
  game_id: string; suite: string; version: string; features: { counter_offers: boolean; chat: boolean; notes: boolean }; run_games_completed: number; run_games_planned: number; board_seed: number; turns: number;
  winner_color: Seat; winner_agent: string; total_trades_offered: number; total_trades_completed: number; total_counters_made: number; total_counters_completed: number; total_cost_usd: number; total_list_equiv_cost_usd: number;
  seats: { color: Seat; agent: string; final_vp: number; won: boolean }[]; geometry: Geometry; trades: Trade[]; steps: Step[];
}
export interface PhaseStat { count: number; mean_gain_over_random: number; se_gain_over_random: number }
export interface LbRow { agent: string; mean_gain_over_random: number; ci95_gain_over_random: [number, number]; mean_crossfit_loss: number; statistically_tied_best_rate: number; blunder_10pct_rate: number; invalid_rate: number; total_estimated_cost_usd: number; total_list_equiv_cost_usd: number; by_phase: Record<string, PhaseStat> }
export interface Comparison { a: string; b: string; mean_diff: number; ci95: [number, number]; p_value: number; significant: boolean }
export interface Leaderboard {
  exam_metadata: { num_positions: number; phase_counts: Record<string, number>; mean_moves_per_position: number; mean_final_crossfit_random_loss: number; final_playouts_per_move: number; candidates_scanned: number };
  leaderboard: LbRow[]; comparisons: Comparison[];
  v2_validation: { games_per_arm: number; williams_blocks: number; trading_on: { wins: number; losses: number; pp_per_seat: number; p_value: number }; trading_off: { wins: number; losses: number; pp_per_seat: number; p_value: number }; did: { pp_per_seat: number; p_value: number } };
}
export interface Data { lb: Leaderboard; positions: Position[]; games: Game[] }

/** Undo the exporter's delta encoding and keep the running tallies the replay shows. */
function hydrate(g: Game): Game {
  let full = {} as BoardState, roll: { turn: number; number: number } | null = null;
  const deals = Object.fromEntries(g.seats.map((s) => [s.color, 0])) as Record<Seat, number>;
  for (const step of g.steps) {
    step.state = full = { ...full, ...step.state };
    const ev = step.event;
    if (ev.type === "ROLL") roll = { turn: step.turn, number: ev.dice![2] };
    step.roll = roll && roll.turn === step.turn ? roll : null;
    if (ev.type === "CONFIRM_TRADE") { deals[ev.color]++; deals[ev.partner!]++; }
    step.deals = { ...deals };
    if (ev.trade !== undefined) g.trades[ev.trade].end_step = step.idx;
  }
  return g;
}
const get = async (f: string) => {
  const r = await fetch(`data/${f}.json`);
  if (!r.ok) throw new Error(`${f}.json returned ${r.status}`);
  return r.json();
};
export async function loadData(): Promise<Data> {
  const [lb, p, g] = await Promise.all([get("leaderboard"), get("positions"), get("arena_games")]);
  return { lb, positions: p.positions, games: g.games.map(hydrate) };
}

const NAMES: Record<string, [string, string, "frontier" | "local" | "bot"]> = {
  "gemini:gemini-3.8-flash": ["Gemini 3.8 Flash", "Gemini", "frontier"],
  "claude-code:claude-opus-5": ["Claude Opus 5", "Opus 5", "frontier"],
  "value_fn(base)": ["Value bot (base)", "Value bot", "bot"],
  "value_fn(contender)": ["Value bot (contender)", "Contender", "bot"],
  trade_value_fn: ["Trading bot", "Trading bot", "bot"],
  "ollama:gemma4:12b (effort=none)": ["Gemma 4 12B", "Gemma 4", "local"],
  "ollama:gemma4:12b": ["Gemma 4 12B", "Gemma 4", "local"],
  "ollama:qwen3:8b (effort=none)": ["Qwen3 8B", "Qwen3", "local"],
  "random(seed=0)": ["Random moves", "Random", "bot"],
  first_legal: ["First legal move", "First legal", "bot"],
};
export function agent(id: string) {
  const bot = /^trade_value_fn#(\d+)$/.exec(id);
  const [name, short, tier] = NAMES[id] ?? (bot ? [`Trading bot ${bot[1]}`, `Bot ${bot[1]}`, "bot" as const] : [id, id, "bot" as const]);
  return { name, short, tier };
}
export const PHASES: Record<string, string> = { initial_settlement: "First settlements", initial_road: "First roads", mid_game: "Mid game", late_game: "Late game", robber: "Robber", discard: "Discard" };
export const RES: Res[] = ["WOOD", "BRICK", "SHEEP", "WHEAT", "ORE"];
export const RES_HEX: Record<string, string> = { WOOD: "#41663f", BRICK: "#a9563b", SHEEP: "#84a653", WHEAT: "#c99a3a", ORE: "#6b7680", DESERT: "#cdb07a", ANY: "#5d6b75" };
export const pct = (v: number | null | undefined, signed = false, d = 1) => (v == null ? "n/a" : `${signed && v > 0 ? "+" : ""}${(v * 100).toFixed(d)}%`);
export const resText = (m?: ResMap) => Object.entries(m ?? {}).filter(([, v]) => v).map(([k, v]) => `${v} ${k.toLowerCase()}`).join(" + ") || "nothing";
/** Exam labels name tiles and corners by id. Say what is there instead. */
export function plainMove(text: string): { head: string; note: string } {
  const [, h, n = ""] = /^(.*?)(?:\s*\[(.*)\])?(?:;\s*steal.*)?$/s.exec(text)!;
  const steal = /steal 1 card from (\w+)/.exec(text), low = (s: string) => s.replace(/\b(WOOD|BRICK|SHEEP|WHEAT|ORE|DESERT|ANY)\b/g, (m) => m.toLowerCase()).replace(/\b(RED|BLUE|ORANGE|WHITE)\b/g, (m) => cap(m));
  const tiles = (s: string) => low(s.replace(/T\d+\((\w+)(?: (\d+))?(?:, \d+p)?\)(\[ROBBER\])?/g, (_, r, k, rob) => r + (k ? " " + k : "") + (rob ? " (robber)" : "")));
  const head = tiles(h).replace(/^Build (settlement|city) at node \d+/, "Build a $1").replace(/^Build road on edge \(.*?\)/, "Build a road").replace(/^Upgrade settlement at node \d+ to (a )?city/i, "Upgrade a settlement to a city") + (steal ? " and steal from " + cap(steal[1]) : "");
  const note = tiles(n).replace(/n\d+\((\d+)p(?: ([^,)]+))?(?:, \+(\d) roads?)?\)/g, (_, p, port) => p + "-pip corner" + (port ? " (" + port + " port)" : "")).replace(/total (\d+)p/, "$1 pips").replace(/\((\d)x\)/g, (_, k) => (k === "1" ? "" : " twice")).replace(/;/g, ",").replace("blocks: ", "blocks ");
  return { head, note };
}
export const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1).toLowerCase();
