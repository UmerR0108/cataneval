/** Where the words sit, and the space they leave for the board. The camera frames every stop inside that space. */
import { EXPLORE } from "./store";

/** Same rule as the `side:` variant in index.css: panels go beside the board, or below it on tall, narrow screens. */
export const isSide = () => matchMedia("(min-width: 640px) and (min-aspect-ratio: 1/1)").matches;
export interface Room { l: number; t: number; r: number; b: number }
const HEADER = 62;

/** The part of the window that no card, menu or header covers at a stop, measured from the page itself. */
export function roomAt(stop: number, w: number, h: number): Room {
  if (stop === 0) return { l: 0, t: 0, r: w, b: h };
  const box = document.getElementById(stop === EXPLORE ? "explore-panel" : `card-${stop}`)?.getBoundingClientRect(), side = isSide();
  if (stop === EXPLORE) return side ? { l: 0, t: 0, r: box?.left ?? w * 0.6, b: h } : { l: 0, t: 0, r: w, b: box?.top ?? h / 2 };
  if (!side) return { l: 8, t: HEADER, r: w - 8, b: (box?.top ?? h * 0.55) - 12 };
  const menu = document.getElementById("stops")?.getBoundingClientRect();
  return { l: 14, t: HEADER, r: (box?.left ?? w * 0.65) - 16, b: menu?.height ? menu.top - 12 : h - 16 };
}
/** The room at the current stop; labels stay inside it. */
export const room: Room = { l: 0, t: 0, r: 1e5, b: 1e5 };
