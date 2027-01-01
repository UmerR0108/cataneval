/** Builds tile geometry off the main thread, so the page never stalls on it. */
import type { BufferAttribute, BufferGeometry } from "three";
import { tileGeometry, type Terrain } from "./terrain";

onmessage = (e: MessageEvent<{ id: number; res: Terrain; variant: number; story: boolean }>) => {
  const { id, res, variant, story } = e.data, t = tileGeometry(res, variant, story), move: Transferable[] = [];
  const parts = Object.fromEntries((Object.entries(t) as [string, BufferGeometry][]).map(([k, g]) => {
    const attrs = (Object.entries(g.attributes) as [string, BufferAttribute][]).map(([name, a]) => { const array = a.array as Float32Array<ArrayBuffer>; move.push(array.buffer); return [name, array, a.itemSize] as const; });
    const n = g.attributes.position.count, index = g.index ? (n > 65535 ? new Uint32Array(g.index.array) : new Uint16Array(g.index.array)) : null;
    if (index) move.push(index.buffer);
    return [k, { attrs, index }];
  }));
  (postMessage as (m: unknown, t: Transferable[]) => void)({ id, parts }, move);
};
