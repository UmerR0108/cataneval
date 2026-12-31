import { create } from "zustand";
import type { Data } from "./data";

export type Mode = "leaderboard" | "positions" | "replays";
export const STOPS = ["WOOD", "BRICK", "WHEAT", "ORE", "SHEEP", "DESERT"] as const;
export const STOP_NAMES = ["Forest", "Brick hills", "Wheat fields", "Mountains", "Pasture", "Desert"];
/** Each story section is this many viewport heights: pinned for (H - 1), then one height of travel. */
export const SECTION_VH = 2.5;
export const HOLD = (SECTION_VH - 1) / SECTION_VH;
/** Sections: 0 sky, 1 the whole island, 2-7 terrain stops, 8 the explorer. */
export const EXPLORE = 8;

/** Read every frame by the 3D scene, so it lives outside React. */
export const live = { u: 0, lastInput: 0, controls: null as null | { zoom: (k: number) => void; reset: () => void } };
export const touch = () => { live.lastInput = performance.now(); };

interface State {
  data: Data | null;
  section: number;
  mode: Mode;
  posIdx: number; hoverMove: number | null; guess: Record<string, number>; shown: Record<string, boolean>; focusMove: number | null;
  gameIdx: number; stepIdx: number; dir: number; playing: boolean; speed: number;
  still: boolean;
  set: (p: Partial<State>) => void;
  go: (step: number, dir?: number) => void;
}
const params = new URLSearchParams(location.hash.slice(1));
export const startHash = params;
export const useStore = create<State>((set, get) => ({
  data: null,
  section: 0,
  mode: (["leaderboard", "positions", "replays"].includes(params.get("view") ?? "") ? params.get("view") : "leaderboard") as Mode,
  posIdx: 0, hoverMove: null, guess: {}, shown: {}, focusMove: null,
  gameIdx: 0, stepIdx: 0, dir: 0, playing: false, speed: 1150,
  still: matchMedia("(prefers-reduced-motion: reduce)").matches,
  set: (p) => { touch(); set(p); },
  go: (step, dir = 0) => {
    const { data, gameIdx } = get();
    const max = data!.games[gameIdx].steps.length - 1;
    touch();
    set({ stepIdx: Math.max(0, Math.min(max, step)), dir, playing: step >= max ? false : get().playing });
  },
}));
export function goToSection(i: number, instant = true) {
  const el = document.getElementById(`section-${i}`);
  el?.scrollIntoView({ behavior: instant ? "instant" : "smooth", block: "start" });
}
export function openMode(mode: Mode) {
  useStore.getState().set({ mode, playing: false });
  goToSection(EXPLORE);
}
