import { create } from "zustand";
import type { Data } from "./data";

export type Mode = "leaderboard" | "positions" | "replays";
export const TERRAINS = ["WOOD", "BRICK", "WHEAT", "ORE", "SHEEP", "DESERT"] as const;
export const STOP_NAMES = ["Forest", "Brick hills", "Wheat fields", "Mountains", "Pasture", "Desert"];
/** Stops: 0 sky, 1-6 terrains, 7 the board to explore. */
export const EXPLORE = 7;

/** Read every frame by the 3D scene, so it lives outside React. */
export const live = {
  lastInput: 0,
  /** True while a flight is playing; new scrolls wait for it. */
  busy: false,
  /** Scrolling waits until this moment, so a tile's text is never skipped by accident. */
  openAt: 0,
  /** How far each exhibit has played, 0 to 1, and how long it has been running. */
  shown: [0, 0, 0, 0, 0, 0], clock: [0, 0, 0, 0, 0, 0],
  has3D: true,
  controls: null as null | { zoom: (k: number) => void; reset: () => void },
};
export const touch = () => { live.lastInput = performance.now(); };

interface State {
  data: Data | null;
  /** Where we are heading, and where the camera has settled. */
  stop: number; landed: number; ready: boolean; queued: number | null; cut: boolean;
  mode: Mode;
  posIdx: number; hoverMove: number | null; guess: Record<string, number>; shown: Record<string, boolean>; focusMove: number | null;
  gameIdx: number; stepIdx: number; dir: number; playing: boolean; speed: number;
  still: boolean;
  set: (p: Partial<State>) => void;
  go: (step: number, dir?: number) => void;
}
/** Many people have system animations off for speed, so the flights still play for them, with a switch in plain view to stop them. */
export const asksForLess = matchMedia("(prefers-reduced-motion: reduce)").matches;
const saved = () => { try { return localStorage.getItem("motion"); } catch { return null; } };
const startStill = saved() === "off";
document.documentElement.classList.toggle("still", startStill);
export function setStill(still: boolean) {
  try { localStorage.setItem("motion", still ? "off" : "on"); } catch { /* not saved, still applies now */ }
  document.documentElement.classList.toggle("still", still);
  useStore.getState().set({ still });
}
const params = new URLSearchParams(location.hash.slice(1));
export const startHash = params;
export const useStore = create<State>((set, get) => ({
  data: null,
  stop: 0, landed: 0, ready: false, queued: null, cut: false,
  mode: (["leaderboard", "positions", "replays"].includes(params.get("view") ?? "") ? params.get("view") : "leaderboard") as Mode,
  posIdx: 0, hoverMove: null, guess: {}, shown: {}, focusMove: null,
  gameIdx: 0, stepIdx: 0, dir: 0, playing: false, speed: 1150,
  still: startStill,
  set: (p) => { touch(); set(p); },
  go: (step, dir = 0) => {
    const { data, gameIdx } = get();
    const max = data!.games[gameIdx].steps.length - 1;
    touch();
    set({ stepIdx: Math.max(0, Math.min(max, step)), dir, playing: step >= max ? false : get().playing });
  },
}));

/** Play the sequence to a stop. Anything asked for while the scene is still loading starts as soon as it is ready. */
export function goTo(stop: number, cut = false) {
  const s = useStore.getState();
  touch();
  if (!live.has3D) return useStore.setState({ stop, landed: stop, playing: false });
  if (!s.ready) return useStore.setState({ queued: stop, cut });
  if (stop === s.stop) return;
  useStore.setState({ stop, landed: -1, cut: cut || s.still, playing: false });
}
export function openMode(mode: Mode, cut = false) {
  useStore.getState().set({ mode, playing: false });
  goTo(EXPLORE, cut);
}
/** At a tile, until a moment has passed and its exhibit has finished arriving. Buttons still work. */
export function waiting() {
  const { stop, still } = useStore.getState();
  return stop >= 1 && stop < EXPLORE && !still && live.has3D && (performance.now() < live.openAt || live.shown[stop - 1] < 1);
}
/** One scroll, swipe or key press: one step of the tour. */
export function nudge(dir: 1 | -1) {
  const { stop, ready, queued } = useStore.getState();
  if (live.busy || waiting() || (!ready && queued !== null)) return;
  const to = stop + dir;
  if (to >= 0 && to <= EXPLORE) goTo(to);
}
