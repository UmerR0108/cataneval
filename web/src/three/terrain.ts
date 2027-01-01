import * as THREE from "three";
import { mergeVertices } from "three/examples/jsm/utils/BufferGeometryUtils.js";

export type Terrain = "WOOD" | "BRICK" | "SHEEP" | "WHEAT" | "ORE" | "DESERT";

/** World units per hex radius, and the scale from the exported board coordinates. */
export const R = 10;
export const S = R / 52;
/** Tiles are slightly smaller than their cell, leaving sandy paths for roads. */
export const TILE_R = R * 0.93;
export const TOKEN_Z = 5.3;
const APOTHEM = Math.sqrt(3) / 2;

export function rng(seed: number) {
  let a = (seed * 2654435761) >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const hash = (x: number, y: number) => {
  let h = Math.imul(x, 374761393) ^ Math.imul(y, 668265263);
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
};
export function noise(x: number, y: number) {
  const ix = Math.floor(x), iy = Math.floor(y);
  const fx = x - ix, fy = y - iy;
  const u = fx * fx * (3 - 2 * fx), v = fy * fy * (3 - 2 * fy);
  const a = hash(ix, iy), b = hash(ix + 1, iy), c = hash(ix, iy + 1), d = hash(ix + 1, iy + 1);
  return a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v;
}
export function fbm(x: number, y: number, oct = 4) {
  let s = 0, a = 0.5, n = 0;
  for (let i = 0; i < oct; i++) {
    s += a * noise(x, y);
    n += a;
    x = x * 2.03 + 17.1;
    y = y * 2.03 + 9.7;
    a *= 0.5;
  }
  return s / n;
}
export const clamp = (v: number, a = 0, b = 1) => Math.min(b, Math.max(a, v));
export const smooth = (a: number, b: number, v: number) => {
  const t = clamp((v - a) / (b - a));
  return t * t * (3 - 2 * t);
};
const mix = (a: number, b: number, t: number) => a + (b - a) * t;

/** Distance inside a pointy-top hex (negative outside). */
export const hexInside = (x: number, z: number, r: number) =>
  r * APOTHEM - Math.max(Math.abs(x), Math.abs(x * 0.5 + z * APOTHEM), Math.abs(x * 0.5 - z * APOTHEM));

/** Story tiles keep a flat clearing for the exhibit that explains a part of the benchmark. */
const clearing = (x: number, z: number) => smooth(8.1, 7, Math.abs(x)) * smooth(-6.6, -5.4, z) * smooth(3.4, 2.4, z);

export function heightAt(res: Terrain, variant: number, story: boolean, x: number, z: number): number {
  const ox = variant * 31.7 + 5, oz = variant * 17.3 + 11;
  const edge = smooth(0, 2.4, hexInside(x, z, TILE_R));
  const token = smooth(1.9, 3.6, Math.hypot(x, z - TOKEN_Z));
  const n = fbm((x + ox) * 0.2, (z + oz) * 0.2);
  let h = 0;
  if (res === "WOOD") h = n * 1.3;
  else if (res === "SHEEP") h = Math.pow(n, 1.4) * 2.9;
  else if (res === "WHEAT") h = n * 0.5;
  else if (res === "BRICK") {
    const v = n * 5.2 * mix(0.45, 1, smooth(4, -4, z));
    const step = Math.floor(v);
    h = (step + smooth(0.55, 0.95, v - step)) * 0.72;
  } else if (res === "ORE") {
    // Warp the lookup so ridges branch and wander.
    const wx = x + (fbm((x + oz) * 0.22, (z + ox) * 0.22, 3) - 0.5) * 3.4, wz = z + (fbm((x + ox) * 0.22 + 50, (z + oz) * 0.22, 3) - 0.5) * 3.4;
    const ridge = 1 - Math.abs(2 * fbm((wx + ox) * 0.17, (wz + oz) * 0.17, 5) - 1);
    const fine = 1 - Math.abs(2 * fbm((wx + ox) * 0.62, (wz + oz) * 0.62, 4) - 1);
    const peak = Math.pow(ridge, 2.7) * 7.9;
    h = (peak + fine * fine * (0.35 + peak * 0.2)) * mix(0.28, 1, smooth(4.5, -2.5, z));
  } else {
    const w = x * 0.62 + z * 0.35 + n * 3.4 + ox;
    const saw = w / 2.6 - Math.floor(w / 2.6);
    h = 0.18 + 0.85 * (saw < 0.72 ? smooth(0, 0.72, saw) : 1 - smooth(0.72, 1, saw)) * (0.35 + n);
  }
  if (story) h = mix(h, Math.min(h, 0.12), clearing(x, z));
  return h * edge * token;
}

/** Texture layers, in the order tools/assets.py packs them. */
export const TEX = { grass: 0, forest: 1, farm: 2, clay: 3, rock: 4, sand: 5, dirt: 6, wood: 7, bark: 8, roof: 9, brick: 10, none: -1 } as const;
const GROUND: Record<Terrain, number> = { WOOD: TEX.forest, SHEEP: TEX.grass, WHEAT: TEX.farm, BRICK: TEX.clay, ORE: TEX.grass, DESERT: TEX.sand };

const PAL: Record<Terrain, [string, string, string]> = {
  // low, high, accent
  WOOD: ["#4c5a3a", "#64704a", "#6e5b41"],
  SHEEP: ["#6f8548", "#93a262", "#b0ad74"],
  WHEAT: ["#a07b42", "#b8924f", "#8a6a3a"],
  BRICK: ["#a5664a", "#c08863", "#875340"],
  ORE: ["#7b7f81", "#a0a3a3", "#f3f5f6"],
  DESERT: ["#d8bd88", "#ead4a5", "#c4a269"],
};
const c = new THREE.Color(), c2 = new THREE.Color();

/** Tint for one ground vertex, plus how much rock, bare dirt and snow shows through there. */
function ground(res: Terrain, variant: number, story: boolean, x: number, z: number, h: number, slope: number, out: THREE.Color): [number, number, number] {
  const [lo, hi, acc] = PAL[res];
  const n = fbm(x * 0.55 + variant * 9, z * 0.55, 3), clear = story ? clearing(x, z) : 0;
  let rock = smooth(0.85, 1.5, slope), dirt = 0, snow = 0;
  out.set(lo).lerp(c2.set(hi), clamp(n * 1.3 - 0.15));
  if (res === "WOOD") dirt = smooth(0.6, 0.85, fbm(x * 0.7 + 40, z * 0.7, 3)) * 0.8;
  if (res === "SHEEP") out.lerp(c2.set(acc), smooth(1, 2, h) * 0.6), dirt = smooth(0.66, 0.9, fbm(x * 0.5 + 12, z * 0.5, 3)) * 0.7;
  if (res === "BRICK") {
    rock = smooth(0.3, 0.8, slope);
    out.lerp(c2.set(acc), rock * 0.7);
    // Bands of older and younger clay in the cut faces.
    out.multiplyScalar(1 + rock * 0.16 * Math.sin(h * 11 + n * 3));
  }
  if (res === "ORE") {
    rock = Math.max(smooth(0.35, 0.8, slope), smooth(0.7, 1.5, h));
    out.lerp(c2.set("#75845a"), 1 - rock);
    out.lerp(c2.set("#6c6a66"), rock * smooth(0.5, 0.75, fbm(x * 0.35 + 9, z * 0.35, 3)) * 0.6);
    snow = smooth(3.9, 5.4, h + n * 1.3) * smooth(2.6, 1.2, slope);
  }
  if (story && res !== "DESERT") {
    out.lerp(c2.set(res === "WOOD" ? "#7a6a4b" : res === "SHEEP" ? "#8b9a5c" : res === "ORE" ? "#8b8a84" : res === "BRICK" ? "#b9825c" : "#9a7a47"), clear * 0.6);
    dirt = Math.max(dirt, clear * (res === "SHEEP" ? 0.3 : 0.62));
  }
  // Worn earth round the number, and where the tile meets the sandy path.
  const d = Math.hypot(x, z - TOKEN_Z) + (fbm(x * 1.5 + 3, z * 1.5 + variant, 3) - 0.5) * 1.5;
  const rim = hexInside(x, z, TILE_R) + (fbm(x * 1.1 + 20, z * 1.1 + variant * 4, 3) - 0.5) * 1.3;
  if (res !== "DESERT" && res !== "ORE") out.lerp(c2.set("#8a7452"), smooth(0.55, 0.1, rim) * 0.8);
  if (res !== "DESERT") dirt = Math.max(dirt, smooth(3.1, 1.9, d) * 0.95, smooth(0.75, 0.05, rim));
  // Cut faces stay rock, even at the edge of a clearing.
  return [Math.max(rock * (1 - clear), smooth(0.7, 1.2, slope)), dirt, snow];
}

type V3 = [number, number, number];
/** Collects many small parts into one vertex-coloured mesh, so a whole tile is a few draw calls. */
export class Bag {
  pos: number[] = []; nor: number[] = []; col: number[] = []; sway: number[] = []; tex: number[] = [];
  private m = new THREE.Matrix4(); private nm = new THREE.Matrix3(); private v = new THREE.Vector3();

  add(
    geo: THREE.BufferGeometry, place: { p?: V3; r?: V3; s?: number | V3 },
    color: string | ((x: number, y: number, z: number, o: THREE.Color) => void),
    opt: { sway?: number; shade?: number; tex?: number } = {},
  ) {
    const { p = [0, 0, 0], r = [0, 0, 0], s = 1 } = place;
    const sc = typeof s === "number" ? [s, s, s] : s;
    this.m.compose(new THREE.Vector3(...p), new THREE.Quaternion().setFromEuler(new THREE.Euler(...r)), new THREE.Vector3(sc[0], sc[1], sc[2]));
    this.nm.getNormalMatrix(this.m);
    const g = geo.index ? geo.toNonIndexed() : geo;
    const P = g.attributes.position, N = g.attributes.normal, T = g.attributes.tex;
    if (typeof color === "string") c.set(color);
    const k = 1 + (opt.shade ?? 0);
    for (let i = 0; i < P.count; i++) {
      this.v.fromBufferAttribute(P, i);
      if (typeof color !== "string") color(this.v.x, this.v.y, this.v.z, c);
      this.v.applyMatrix4(this.m);
      this.pos.push(this.v.x, this.v.y, this.v.z);
      this.sway.push(opt.sway ? Math.max(0, this.v.y - p[1]) * opt.sway : 0);
      this.v.fromBufferAttribute(N, i).applyMatrix3(this.nm).normalize();
      this.nor.push(this.v.x, this.v.y, this.v.z);
      this.col.push(c.r * k, c.g * k, c.b * k);
      this.tex.push(opt.tex ?? (T ? T.getX(i) : TEX.none));
    }
    return this;
  }
  build() {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(this.pos, 3));
    g.setAttribute("normal", new THREE.Float32BufferAttribute(this.nor, 3));
    g.setAttribute("color", new THREE.Float32BufferAttribute(this.col, 3));
    g.setAttribute("sway", new THREE.Float32BufferAttribute(this.sway, 1));
    g.setAttribute("tex", new THREE.Float32BufferAttribute(this.tex, 1));
    return g;
  }
}

/** Cut-out cards for needles, leaves, grass and wheat. Cells of foliage.webp: */
export const LEAF = { spruce: 0, leaf: 1, grass: 2, wheat: 3 } as const;
export class Leaves {
  pos: number[] = []; nor: number[] = []; col: number[] = []; uv: number[] = []; sway: number[] = []; idx: number[] = [];
  /** A strip from `base` along `along`, `side` wide, whose far half drops by `droop`. */
  card(cell: number, base: THREE.Vector3, along: THREE.Vector3, side: THREE.Vector3, nor: THREE.Vector3, lo: THREE.Color, hi: THREE.Color, sway: number, droop = 0) {
    const at = this.pos.length / 3, u0 = (cell % 2) * 0.5 + 0.004, v0 = (cell >> 1) * 0.5 + 0.004, n = droop ? 2 : 1;
    for (let i = 0; i <= n; i++) {
      const t = i / n, y = -droop * t * t;
      for (const s of [-0.5, 0.5]) {
        this.pos.push(base.x + along.x * t + side.x * s, base.y + along.y * t + side.y * s + y, base.z + along.z * t + side.z * s);
        this.nor.push(nor.x, nor.y, nor.z);
        this.col.push(mix(lo.r, hi.r, t), mix(lo.g, hi.g, t), mix(lo.b, hi.b, t));
        this.uv.push(u0 + (s + 0.5) * 0.492, v0 + (1 - t) * 0.492);
        this.sway.push(sway * (0.15 + t));
      }
    }
    for (let i = 0; i < n; i++) { const a = at + i * 2; this.idx.push(a, a + 1, a + 2, a + 1, a + 3, a + 2); }
  }
  build() {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(this.pos, 3));
    g.setAttribute("normal", new THREE.Float32BufferAttribute(this.nor, 3));
    g.setAttribute("color", new THREE.Float32BufferAttribute(this.col, 3));
    g.setAttribute("uv", new THREE.Float32BufferAttribute(this.uv, 2));
    g.setAttribute("sway", new THREE.Float32BufferAttribute(this.sway, 1));
    g.setIndex(this.idx);
    return g;
  }
}

const flat = (g: THREE.BufferGeometry) => {
  const n = g.index ? g.toNonIndexed() : g;
  n.computeVertexNormals();
  return n;
};
export const box = new THREE.BoxGeometry(1, 1, 1);
const cyl = (a: number, b: number, h: number, n = 8) => new THREE.CylinderGeometry(a, b, h, n);
const cyl8 = cyl(1, 1, 1, 9);

function rockGeo(seed: number, detail = 1) {
  const g = mergeVertices(new THREE.IcosahedronGeometry(1, detail).deleteAttribute("normal").deleteAttribute("uv"));
  const r = rng(seed + 400), P = g.attributes.position;
  for (let i = 0; i < P.count; i++) {
    const k = 0.72 + r() * 0.5;
    P.setXYZ(i, P.getX(i) * k, P.getY(i) * k * 0.85, P.getZ(i) * k);
  }
  return flat(g);
}
const rocks = [0, 1, 2, 3].map((i) => rockGeo(i, i % 2 ? 1 : 2));
export const nugget = rockGeo(9, 0);

function leafBlob(seed: number, detail = 2) {
  const g = mergeVertices(new THREE.IcosahedronGeometry(1, detail).deleteAttribute("normal").deleteAttribute("uv"));
  const P = g.attributes.position;
  for (let i = 0; i < P.count; i++) {
    const x = P.getX(i), y = P.getY(i), z = P.getZ(i);
    const k = 0.78 + 0.46 * noise(x * 2.6 + seed * 7 + 20, z * 2.6 + y * 3.1 + 20);
    P.setXYZ(i, x * k, y * k, z * k);
  }
  g.computeVertexNormals();
  return g;
}
const blobs = [0, 1, 2].map((i) => leafBlob(i));
const core = leafBlob(4, 1), spike = new THREE.ConeGeometry(1, 1, 7, 1, true);

/** A scene under construction: solid parts, leaf cards, and where things touch the ground. */
interface Kit { b: Bag; l: Leaves; touch: [number, number, number, number][] }
const A = new THREE.Vector3(), B = new THREE.Vector3(), D = new THREE.Vector3(), N3 = new THREE.Vector3(), UPV = new THREE.Vector3(0, 1, 0);
const lo = new THREE.Color(), hi = new THREE.Color();
/** Every plant leans, scales and colours a little differently. */
const vary = (o: THREE.Color, hex: string, rand: () => number, hue = 0.035, light = 0.09) => o.set(hex).offsetHSL((rand() - 0.5) * hue * 2, (rand() - 0.5) * 0.16, (rand() - 0.5) * light);

function conifer({ b, l, touch }: Kit, x: number, y: number, z: number, h: number, rand: () => number) {
  const tx = (rand() - 0.5) * 0.13, tz = (rand() - 0.5) * 0.13, slim = 0.82 + rand() * 0.42, bare = 0.1 + rand() * 0.1;
  const at = (k: number) => A.set(x + tx * h * k, y + h * k, z + tz * h * k);
  b.add(cyl(0.3, 1, 1, 6), { p: at(0.4).toArray() as V3, r: [tz, 0, -tx], s: [h * 0.032, h * 0.84, h * 0.032] }, "#6a503a", { tex: TEX.bark });
  const tone = rand() < 0.16 ? "#7d8a4c" : rand() < 0.3 ? "#4f7258" : "#587049";
  vary(hi, tone, rand); lo.copy(hi).multiplyScalar(0.5); hi.multiplyScalar(1.12);
  b.add(spike, { p: at(0.52).toArray() as V3, r: [tz, rand() * 6, -tx], s: [h * 0.075 * slim, h * 0.78, h * 0.075 * slim] }, "#26311f", { tex: TEX.forest });
  const levels = h > 1.7 ? 12 : 8;
  for (let i = 0; i < levels; i++) {
    const t = i / (levels - 1), n = t > 0.8 ? 3 : t > 0.45 ? 5 : 6, yaw = rand() * 6.28;
    for (let k = 0; k < n; k++) {
      const a = yaw + ((k + rand() * 0.5) / n) * 6.28, len = h * (0.31 * Math.pow(1 - t, 0.85) + 0.055) * slim * (0.78 + rand() * 0.4), rise = mix(-0.16, 0.75, t) + (rand() - 0.5) * 0.22;
      const cx = Math.cos(a), cz = Math.sin(a);
      B.set(cx * len, rise * len, cz * len); D.set(-cz, (rand() - 0.5) * 0.5, cx).multiplyScalar(len * 1.02);
      N3.set(cx * 0.55, 1, cz * 0.55).normalize();
      l.card(LEAF.spruce, at(mix(bare, 0.93, t)), B, D, N3, lo, hi, 0.012 + 0.02 * t, len * 0.3 * (1 - t));
    }
  }
  for (let k = 0; k < 2; k++) {
    const a = rand() * 3; at(0.84); B.set(tx * h * 0.17, h * 0.19, tz * h * 0.17); D.set(Math.cos(a), 0, Math.sin(a)).multiplyScalar(h * 0.1);
    l.card(LEAF.spruce, A, B, D, UPV, lo, hi, 0.035);
  }
  touch.push([x, z, h * 0.27 * slim, 0.55]);
}
function broadleaf({ b, l, touch }: Kit, x: number, y: number, z: number, h: number, rand: () => number) {
  const tx = (rand() - 0.5) * 0.2, tz = (rand() - 0.5) * 0.2;
  b.add(cyl(0.55, 1, 1, 7), { p: [x + tx * h * 0.25, y + h * 0.25, z + tz * h * 0.25], r: [tz, 0, -tx], s: [h * 0.045, h * 0.55, h * 0.045] }, "#7a614a", { tex: TEX.bark });
  const base = vary(new THREE.Color(), rand() < 0.2 ? "#98904c" : "#7f9150", rand, 0.03, 0.1);
  for (let i = 0; i < 4; i++) {
    const a = rand() * 6.28, rr = i ? h * 0.19 : 0, s = h * (i ? 0.17 + rand() * 0.07 : 0.25);
    const px = x + tx * h * 0.6 + Math.cos(a) * rr, py = y + h * (0.62 + (i ? rand() * 0.18 - 0.05 : 0.1)), pz = z + tz * h * 0.6 + Math.sin(a) * rr;
    b.add(core, { p: [px, py, pz], s: s * 0.6 }, "#4a5a30");
    for (let k = 0; k < (i ? 15 : 22); k++) {
      const u = rand() * 1.7 - 0.7, w = rand() * 6.28, q = Math.sqrt(Math.max(0, 1 - u * u));
      N3.set(Math.cos(w) * q, u, Math.sin(w) * q);
      const size = s * (1.05 + rand() * 0.5);
      B.set(rand() - 0.5, rand() + 0.2, rand() - 0.5).addScaledVector(N3, -0.2).normalize(); D.crossVectors(B, N3).normalize(); B.crossVectors(N3, D).normalize();
      A.set(px, py, pz).addScaledVector(N3, s * 0.72).addScaledVector(B, -size / 2);
      const k2 = 0.62 + 0.42 * (u * 0.5 + 0.5) + rand() * 0.12;
      lo.copy(base).multiplyScalar(k2 * 0.95); hi.copy(base).multiplyScalar(k2 * 1.15);
      N3.y += 0.55; N3.normalize();
      l.card(LEAF.leaf, A, B.multiplyScalar(size), D.multiplyScalar(size), N3, lo, hi, 0.02);
    }
  }
  touch.push([x, z, h * 0.34, 0.5]);
}
/** Two crossed cards standing on the ground. */
function tuft(l: Leaves, cell: number, x: number, y: number, z: number, w: number, h: number, a: THREE.Color, b: THREE.Color, rand: () => number, sway: number) {
  const yaw = rand() * 3.14, lx = (rand() - 0.5) * 0.3 * h, lz = (rand() - 0.5) * 0.3 * h;
  for (const k of [0, 1.57]) {
    const q = yaw + k + (rand() - 0.5) * 0.4;
    N3.set(-Math.sin(q) * 0.3, 1, Math.cos(q) * 0.3).normalize();
    l.card(cell, A.set(x, y - 0.03, z), B.set(lx, h, lz), D.set(Math.cos(q) * w, 0, Math.sin(q) * w), N3, a, b, sway);
  }
}

/** A gabled building; used for barns, settlements and cities. */
const gable = (() => {
  const s = new THREE.Shape();
  s.moveTo(-0.5, 0); s.lineTo(0.5, 0); s.lineTo(0, 1); s.closePath();
  const g = new THREE.ExtrudeGeometry(s, { depth: 1, bevelEnabled: false });
  g.translate(0, 0, -0.5);
  return flat(g);
})();
export function house(
  b: Bag, x: number, y: number, z: number, w: number, h: number, d: number,
  o: { wall: string; roof: string; rot?: number; roofH?: number; chimney?: boolean; windows?: number; door?: boolean },
) {
  const rot = o.rot ?? 0, cos = Math.cos(rot), sin = Math.sin(rot);
  const at = (lx: number, ly: number, lz: number): V3 => [x + lx * cos + lz * sin, y + ly, z - lx * sin + lz * cos];
  const rh = o.roofH ?? w * 0.55;
  const part = (l: V3, s: V3, col: string, tex: number = TEX.none) => b.add(box, { p: at(...l), r: [0, rot, 0], s }, col, { tex });
  part([0, h * 0.06, 0], [w * 1.07, h * 0.12, d * 1.05], "#9a958a", TEX.rock);
  part([0, h / 2, 0], [w, h, d], o.wall, TEX.wood);
  b.add(gable, { p: at(0, h, 0), r: [0, rot, 0], s: [w, rh, d] }, o.wall, { shade: -0.05, tex: TEX.wood });
  // Two roof slabs with an overhang, so the eaves cast a shadow line.
  const len = Math.hypot(w / 2, rh) * 1.2, ang = Math.atan2(rh, w / 2);
  for (const side of [-1, 1]) {
    const e = new THREE.Euler(0, rot, -side * ang, "YXZ");
    const q = new THREE.Euler().setFromQuaternion(new THREE.Quaternion().setFromEuler(e));
    b.add(box, { p: at(side * w * 0.27, h + rh * 0.47, 0), r: [q.x, q.y, q.z], s: [len, w * 0.09, d * 1.16] }, o.roof, { shade: side > 0 ? 0.03 : -0.03, tex: TEX.roof });
  }
  part([0, h + rh * 1.01, 0], [w * 0.1, w * 0.07, d * 1.17], o.roof, TEX.wood);
  if (o.door !== false) part([0, h * 0.3, d / 2], [w * 0.22, h * 0.58, 0.06], "#5b4331", TEX.wood);
  const n = o.windows ?? 2;
  for (let i = 0; i < n; i++) {
    const lz = (i / Math.max(1, n - 1) - 0.5) * d * 0.55;
    for (const side of [-1, 1]) {
      part([(side * w) / 2, h * 0.58, lz], [0.08, h * 0.32, d * 0.15], "#f4ead2");
      part([side * (w / 2 + 0.015), h * 0.58, lz], [0.08, h * 0.24, d * 0.1], "#2b3942");
    }
  }
  part([0, h * 1.12, d / 2], [w * 0.16, h * 0.24, 0.06], "#2b3942");
  if (o.chimney) part([w * 0.24, h + rh * 0.86, -d * 0.24], [w * 0.15, rh * 0.95, w * 0.15], "#b0745a", TEX.brick);
}

export const logGeo = (() => {
  const g = new THREE.CylinderGeometry(1, 1, 1, 12).toNonIndexed(), b = new Bag();
  b.add(g, {}, "#ffffff");
  // Pale sawn ends, bark round the side.
  for (let i = 0; i < b.tex.length; i++) {
    const end = Math.abs(b.nor[i * 3 + 1]) > 0.9, rim = Math.hypot(b.pos[i * 3], b.pos[i * 3 + 2]) > 0.5;
    c.set(end ? (rim ? "#cfa873" : "#dcb987") : "#8d6a4d").toArray(b.col, i * 3);
    b.tex[i] = end ? TEX.none : TEX.bark;
  }
  return b.build().rotateX(Math.PI / 2);
})();

export function sheepGeo(scarf?: string) {
  const b = new Bag(), r = rng(3);
  const wool = (_: number, y: number, __: number, o: THREE.Color) => o.set("#efe9da").multiplyScalar(0.72 + 0.26 * clamp(y + 0.6));
  // The flock in the story wear their seat colour dyed across the back.
  const dyed = (_: number, y: number, __: number, o: THREE.Color) => o.set(scarf!).multiplyScalar(0.72 + 0.3 * clamp(y + 0.6));
  b.add(core, { p: [0, 0.78, 0], s: [0.42, 0.4, 0.6] }, wool);
  for (let i = 0; i < 34; i++) {
    const a = r() * 6.28, t = r() * 2 - 1, k = Math.sqrt(1 - t * t);
    b.add(i % 3 ? core : blobs[i % 3], { p: [Math.cos(a) * k * 0.37, 0.8 + Math.sin(a) * k * 0.33, t * 0.54], r: [r() * 6, r() * 6, 0], s: 0.13 + r() * 0.07 }, scarf && Math.sin(a) > 0.15 && Math.abs(t) < 0.62 ? dyed : wool);
  }
  const face = "#3d3733", sph = new THREE.SphereGeometry(1, 12, 9);
  b.add(sph, { p: [0, 1.05, 0.74], r: [0.45, 0, 0], s: [0.155, 0.17, 0.25] }, face);
  b.add(blobs[1], { p: [0, 1.22, 0.62], s: [0.19, 0.13, 0.17] }, wool);
  for (const s of [-1, 1]) {
    b.add(sph, { p: [s * 0.22, 1.09, 0.64], r: [0, 0, s * -0.5], s: [0.13, 0.045, 0.07] }, face);
    b.add(sph, { p: [s * 0.105, 1.11, 0.88], s: 0.028 }, "#f7f4ec");
    for (const f of [-1, 1]) b.add(cyl(0.055, 0.045, 0.5, 7), { p: [s * 0.2, 0.25, f * 0.32] }, face);
  }
  if (scarf) {
    b.add(new THREE.TorusGeometry(0.27, 0.075, 8, 18), { p: [0, 0.95, 0.5], r: [0.5, 0, 0] }, scarf);
  }
  return b.build();
}

/** One wheat stalk, a unit tall, with a plaited ear. */
export const stalkGeo = (() => {
  const b = new Bag(), grain = new THREE.OctahedronGeometry(1);
  b.add(cyl(0.011, 0.016, 1, 3), { p: [0, 0.5, 0] }, (_, y, __, o) => o.set("#b89546").multiplyScalar(0.55 + 0.5 * (y + 0.5)), { sway: 0.07 });
  for (let i = 0; i < 9; i++) b.add(grain, { p: [i % 2 ? 0.022 : -0.022, 0.84 + i * 0.022, i % 3 ? 0.012 : -0.016], r: [0, i, i % 2 ? -0.35 : 0.35], s: [0.026, 0.03, 0.026] }, "#dfb559", { sway: 0.07, shade: (i % 3) * 0.1 - 0.1 });
  return b.build();
})();

function fence(b: Bag, pts: [number, number][], h: (x: number, z: number) => number, rand: () => number) {
  for (let i = 0; i < pts.length; i++) {
    const [x, z] = pts[i], y = h(x, z);
    b.add(box, { p: [x, y + 0.36, z], r: [(rand() - 0.5) * 0.14, rand(), (rand() - 0.5) * 0.14], s: [0.1, 0.8 + rand() * 0.12, 0.1] }, "#a98a66", { tex: TEX.wood, shade: rand() * 0.3 - 0.2 });
    const nx = pts[i + 1];
    if (!nx) continue;
    const y2 = h(nx[0], nx[1]), len = Math.hypot(nx[0] - x, nx[1] - z), a = Math.atan2(nx[0] - x, nx[1] - z);
    for (const k of [0.28, 0.56]) b.add(box, { p: [(x + nx[0]) / 2, (y + y2) / 2 + k, (z + nx[1]) / 2], r: [-Math.atan2(y2 - y, len) + (rand() - 0.5) * 0.05, a, 0], s: [0.05, 0.09, len * 1.04] }, "#b9976d", { tex: TEX.wood, shade: rand() * 0.24 - 0.16 });
  }
}

function decorate(res: Terrain, variant: number, story: boolean): Kit {
  const kit: Kit = { b: new Bag(), l: new Leaves(), touch: [] }, { b, l, touch } = kit;
  const rand = rng(variant * 13 + res.length * 7 + (story ? 101 : 0) + res.charCodeAt(0));
  const H = (x: number, z: number) => heightAt(res, variant, story, x, z);
  const free = (x: number, z: number, m = 0.7, tok = 2.7) =>
    hexInside(x, z, TILE_R) > m && Math.hypot(x, z - TOKEN_Z) > tok && !(story && Math.abs(x) < 7.7 && z > -5.6 && z < 2.9);
  const taken: V3[] = [];
  const spot = (gap: number, m = 0.7, tries = 60, tok = 2.7): [number, number] | null => {
    for (let i = 0; i < tries; i++) {
      const x = (rand() * 2 - 1) * 8.6, z = (rand() * 2 - 1) * 9.4;
      if (!free(x, z, m, tok) || taken.some(([a, d, g]) => Math.hypot(a - x, d - z) < (g + gap) / 2)) continue;
      taken.push([x, z, gap]);
      return [x, z];
    }
    return null;
  };
  const rock = (x: number, z: number, s: number, col: string) => {
    b.add(rocks[Math.floor(rand() * 4)], { p: [x, H(x, z) + s * 0.2, z], r: [rand(), rand() * 6, rand()], s: [s * (0.8 + rand() * 0.5), s * (0.7 + rand() * 0.4), s] }, col, { shade: rand() * 0.3 - 0.15, tex: TEX.rock });
    touch.push([x, z, s * 1.5, 0.6]);
  };
  const grass = (n: number, a: string, tip: string, size = 0.5, m = 0.3) => {
    for (let i = 0; i < n; i++) {
      const x = (rand() * 2 - 1) * 8.6, z = (rand() * 2 - 1) * 9.4;
      if (!free(x, z, m, 2.1)) continue;
      const k = size * (0.6 + rand() * 0.8);
      vary(lo, a, rand, 0.02, 0.05).multiplyScalar(0.95); vary(hi, tip, rand, 0.03, 0.1);
      tuft(l, LEAF.grass, x, H(x, z), z, k * 1.25, k, lo, hi, rand, 0.06);
    }
  };

  if (res === "WOOD") {
    if (!story) {
      // A small log pile and stumps, so every forest looks worked.
      const lx = variant === 1 ? -4.4 : 4.3, lz = 3.6;
      taken.push([lx, lz, 3.4]); touch.push([lx, lz, 1.7, 0.6]);
      for (let r = 0; r < 3; r++) for (let i = 0; i < 4 - r; i++) { const k = rand() * 0.24 - 0.12; b.add(logGeo, { p: [lx + (i - (3 - r) / 2) * 0.46, H(lx, lz) + 0.23 + r * 0.4, lz + k], s: [0.23, 0.23, 2], r: [0, k * 0.2, 0] }, (x, y, z, o) => o.set(Math.abs(z) > 0.49 ? (Math.hypot(x, y) > 0.5 ? "#cfa873" : "#dcb987") : "#8d6a4d")); }
    }
    const n = story ? 84 : 70;
    for (let i = 0; i < n; i++) {
      const p = spot(0.95 + rand() * 0.35, 0.7);
      if (!p) continue;
      const y = H(...p) - 0.05;
      // Keep the view of the log piles open.
      const low = story && p[1] > 0;
      if (low) conifer(kit, p[0], y, p[1], 0.9 + rand() * 0.7, rand);
      else if (rand() < 0.15) broadleaf(kit, p[0], y, p[1], 2 + rand() * 1.1, rand);
      else conifer(kit, p[0], y, p[1], 1.7 + Math.pow(rand(), 0.8) * 2.7, rand);
    }
    for (let i = 0; i < 7; i++) {
      const p = spot(0.6);
      if (p) { const s = 0.15 + rand() * 0.1; b.add(cyl8, { p: [p[0], H(...p) + 0.12, p[1]], r: [rand() * 0.1, rand(), 0], s: [s, 0.34, s] }, (_, y, __, o) => o.set(y > 0.49 ? "#dcb983" : "#8d6a4d"), { tex: TEX.bark }); touch.push([p[0], p[1], 0.5, 0.5]); }
    }
    for (let i = 0; i < 5; i++) { const p = spot(0.7); if (p) rock(p[0], p[1], 0.14 + rand() * 0.24, "#85897f"); }
    grass(170, "#4c5d33", "#7d8f52", 0.42);
  }

  if (res === "SHEEP") {
    const pts: [number, number][] = [];
    for (let i = 0; i <= 13; i++) {
      const a = Math.PI * (0.98 + i * 0.081) + variant * 0.2;
      pts.push([Math.cos(a) * 6.9, Math.sin(a) * 6.9]);
    }
    fence(b, pts.filter(([x, z]) => hexInside(x, z, TILE_R) > 0.5), H, rand);
    for (let i = 0; i < 5; i++) {
      const p = spot(2.2, 1);
      if (p) broadleaf(kit, p[0], H(...p) - 0.05, p[1], 1.8 + rand() * 1.2, rand);
    }
    for (let i = 0; i < 8; i++) { const p = spot(0.8); if (p) rock(p[0], p[1], 0.14 + rand() * 0.3, "#a7a79c"); }
    const petal = new THREE.OctahedronGeometry(1);
    for (let i = 0; i < 80; i++) {
      const p = spot(0.1, 0.5, 8);
      if (p) b.add(petal, { p: [p[0], H(...p) + 0.14 + rand() * 0.1, p[1]], r: [rand(), rand(), 0], s: 0.035 + rand() * 0.03 }, ["#f6f1de", "#e8cf73", "#d9b9c4"][Math.floor(rand() * 2.4)]);
    }
    grass(520, "#62773d", "#9fb065", 0.42, 0.2);
  }

  if (res === "WHEAT") {
    const bx = variant === 1 ? 4.6 : -4.5, bz = -3.4;
    if (!story) {
      taken.push([bx, bz, 5.2]); touch.push([bx, bz, 2.1, 0.55], [bx + 2, bz - 0.7, 1, 0.55]);
      house(b, bx, H(bx, bz), bz, 1.9, 1.5, 2.7, { wall: "#b5503f", roof: "#77736c", rot: 0.5 + variant, windows: 2 });
      b.add(cyl(0.55, 0.55, 2.6, 16), { p: [bx + 2, 1.3, bz - 0.7] }, "#d9d3c4", { tex: TEX.wood });
      b.add(new THREE.SphereGeometry(0.57, 16, 8, 0, 6.3, 0, 1.57), { p: [bx + 2, 2.6, bz - 0.7] }, "#8d9295");
      const mx = variant === 1 ? -4.6 : 4.6, mz = variant === 1 ? -3.6 : -2.6;
      taken.push([mx, mz, 3]); touch.push([mx, mz, 1.5, 0.55]);
    }
    for (let i = 0; i < 6; i++) {
      const p = spot(1.6, 1);
      if (!p) continue;
      const k = 0.85 + rand() * 0.3;
      b.add(cyl(0.48, 0.48, 0.75, 18), { p: [p[0], H(...p) + 0.45 * k, p[1]], r: [Math.PI / 2, 0, rand() * 3], s: k }, (x, _, z, o) => o.set("#dcc080").multiplyScalar(0.84 + 0.16 * Math.sin(Math.hypot(x, z) * 40)), { shade: rand() * 0.2 - 0.1 });
      touch.push([p[0], p[1], 0.85, 0.6]);
    }
    const dir = variant * 1.05 + 0.3, dc = Math.cos(dir), ds = Math.sin(dir);
    for (let i = -24; i <= 24; i++) for (let j = -24; j <= 24; j++) {
      if (i % 9 === 0) continue;
      const u = i * 0.43 + (rand() - 0.5) * 0.12, v = (j + rand() * 0.7) * 0.43;
      const x = u * dc - v * ds, z = u * ds + v * dc;
      if (!free(x, z, 0.3, 2.3) || taken.some(([a, d, g]) => Math.hypot(a - x, d - z) < g / 2)) continue;
      // Patches ripen at different speeds, and each clump differs from its neighbour.
      const ripe = fbm(x * 0.33 + variant * 8, z * 0.33 + 60, 3), h = (0.82 + 0.5 * ripe) * (0.82 + rand() * 0.36);
      hi.set("#c7b083").lerp(c2.set("#e6d9b6"), ripe).offsetHSL((rand() - 0.5) * 0.02, 0, (rand() - 0.5) * 0.11); lo.copy(hi).multiplyScalar(0.6);
      tuft(l, LEAF.wheat, x, H(x, z), z, 0.8 + rand() * 0.25, h, lo, hi, rand, 0.085);
    }
    grass(70, "#8a7a3e", "#b7a25a", 0.34, 0.15);
  }

  if (res === "BRICK") {
    const kx = variant === 1 ? -4.2 : 4.4, kz = 1.4;
    if (!story) {
      taken.push([kx, kz, 4]); touch.push([kx, kz, 1.8, 0.6]);
      const y = H(kx, kz);
      b.add(cyl(0.85, 1.15, 1.5, 20), { p: [kx, y + 0.7, kz] }, "#b0664b", { tex: TEX.brick });
      b.add(new THREE.SphereGeometry(0.86, 20, 9, 0, 6.3, 0, 1.57), { p: [kx, y + 1.42, kz] }, "#b8694c", { tex: TEX.brick });
      b.add(cyl(0.2, 0.28, 1.4, 12), { p: [kx, y + 2.6, kz] }, "#96523a", { tex: TEX.brick });
      b.add(box, { p: [kx, y + 0.42, kz + 1.02], s: [0.62, 0.8, 0.35] }, "#1d1613");
      for (let s = 0; s < 3; s++) {
        const sx = kx + (kx > 0 ? -1 : 1) * (1.9 + s * 0.95), sz = kz + 1.1 - s * 0.35, sy = H(sx, sz);
        touch.push([sx, sz, 0.8, 0.6]);
        for (let q = 0; q < 4 - (s % 2); q++) for (let i = 0; i < 6; i++) b.add(box, { p: [sx + ((i % 3) - 1) * 0.24, sy + 0.09 + q * 0.15, sz + (i > 2 ? 0.24 : -0.24)], r: [0, (rand() - 0.5) * 0.12, 0], s: [0.215, 0.13, 0.45] }, "#bb5e42", { shade: rand() * 0.34 - 0.17, tex: TEX.dirt });
      }
      taken.push([kx + (kx > 0 ? -2.8 : 2.8), kz + 0.7, 3]);
    }
    for (let i = 0; i < 24; i++) { const p = spot(0.8, 0.9); if (p) rock(p[0], p[1], 0.14 + Math.pow(rand(), 2) * 0.55, "#a8715a"); }
    for (let i = 0; i < 10; i++) { const p = spot(1.3, 0.9); if (p) (rand() > 0.4 ? conifer : broadleaf)(kit, p[0], H(...p) - 0.05, p[1], 1.2 + rand() * 1.1, rand); }
    grass(130, "#7b6f3c", "#a89a5a", 0.4);
  }

  if (res === "ORE") {
    for (let i = 0; i < 30; i++) { const p = spot(0.7, 0.8); if (p) rock(p[0], p[1], 0.15 + Math.pow(rand(), 2) * 0.6, "#8e9192"); }
    const crystal = flat(new THREE.OctahedronGeometry(1));
    for (let i = 0; i < 8; i++) {
      const p = spot(1.1, 1);
      if (!p) continue;
      for (let k = 0; k < 4; k++) b.add(crystal, { p: [p[0] + rand() * 0.5 - 0.25, H(...p) + 0.2, p[1] + rand() * 0.5 - 0.25], r: [rand() * 0.9 - 0.45, rand() * 3, rand() * 0.9 - 0.45], s: [0.13, 0.3 + rand() * 0.4, 0.13] }, "#5f7f97", { shade: rand() * 0.4 });
      touch.push([p[0], p[1], 0.7, 0.5]);
    }
    for (let i = 0; i < 22; i++) { const p = spot(0.9, 0.7); if (p && H(...p) < 1.7) conifer(kit, p[0], H(...p) - 0.05, p[1], 0.9 + rand() * 1.3, rand); }
    if (!story) {
      const mx = variant === 1 ? -3.9 : 3.9, mz = 3.1, y = H(mx, mz);
      b.add(box, { p: [mx, y + 0.55, mz - 0.2], s: [1.1, 1.1, 0.5] }, "#171514");
      for (const s of [-0.6, 0.6]) b.add(box, { p: [mx + s, y + 0.6, mz + 0.1], s: [0.17, 1.25, 0.2] }, "#a98158", { tex: TEX.wood });
      b.add(box, { p: [mx, y + 1.25, mz + 0.1], s: [1.6, 0.18, 0.24] }, "#b58c60", { tex: TEX.wood });
    }
    grass(150, "#68753f", "#93a065", 0.36);
  }

  if (res === "DESERT") {
    const cap = new THREE.CapsuleGeometry(1, 1, 5, 12);
    for (let i = 0; i < (story ? 7 : 9); i++) {
      const p = spot(1.8, 1);
      if (!p) continue;
      const y = H(...p), h = 0.6 + rand() * 0.9, turn = rand() * 3, green = vary(new THREE.Color(), "#64834f", rand, 0.03, 0.08);
      // Ribs run up the trunk.
      const ribs = (x: number, yy: number, z: number, o: THREE.Color) => o.copy(green).multiplyScalar((0.9 + 0.1 * yy) * (0.86 + 0.18 * Math.sin(Math.atan2(z, x) * 12)));
      b.add(cap, { p: [p[0], y + h * 0.75, p[1]], r: [(rand() - 0.5) * 0.12, turn, (rand() - 0.5) * 0.12], s: [0.17, h * 0.55, 0.17] }, ribs);
      for (const s of [-1, 1]) {
        if (rand() < 0.25) continue;
        const ay = y + h * (0.55 + rand() * 0.45), cx = Math.cos(turn) * s, cz = -Math.sin(turn) * s, up = 0.14 + rand() * 0.14;
        b.add(cap, { p: [p[0] + cx * 0.26, ay, p[1] + cz * 0.26], r: [0, turn, 1.57], s: [0.095, 0.13, 0.095] }, ribs);
        b.add(cap, { p: [p[0] + cx * 0.42, ay + up, p[1] + cz * 0.42], s: [0.095, up, 0.095] }, ribs);
      }
      touch.push([p[0], p[1], 0.5, 0.5]);
    }
    for (let i = 0; i < 22; i++) { const p = spot(0.7, 0.8); if (p) rock(p[0], p[1], 0.1 + Math.pow(rand(), 2) * 0.55, "#c9a377"); }
    grass(60, "#9a8a50", "#c7b679", 0.42);
  }
  return kit;
}

function tileMesh(res: Terrain, variant: number, story: boolean, touch: Kit["touch"]) {
  const N = res === "ORE" ? 62 : res === "BRICK" ? 48 : 36, step = TILE_R / N;
  const id = new Map<number, number>(), pos: number[] = [], idx: number[] = [];
  const key = (q: number, r: number) => (q + N) * 1000 + r + N;
  for (let q = -N; q <= N; q++) for (let r = -N; r <= N; r++) {
    if (Math.abs(q + r) > N) continue;
    const x = q * APOTHEM * step, z = (r + q * 0.5) * step;
    id.set(key(q, r), pos.length / 3);
    const rim = Math.abs(q + r) === N || Math.abs(q) === N || Math.abs(r) === N;
    pos.push(x, rim ? -0.28 : heightAt(res, variant, story, x, z) * smooth(0, 0.3, hexInside(x, z, TILE_R)), z);
  }
  for (let q = -N; q < N; q++) for (let r = -N; r <= N; r++) {
    const a = id.get(key(q, r)), b = id.get(key(q, r + 1)), d = id.get(key(q + 1, r)), e = id.get(key(q + 1, r - 1));
    if (a !== undefined && b !== undefined && d !== undefined) idx.push(a, b, d);
    if (a !== undefined && d !== undefined && e !== undefined) idx.push(a, d, e);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  g.setIndex(idx);
  g.computeVertexNormals();
  const n = pos.length / 3, col = new Float32Array(n * 3), lay = new Float32Array(n * 4), nor = g.attributes.normal, o = new THREE.Color();
  for (let i = 0; i < n; i++) {
    const x = pos[i * 3], h = pos[i * 3 + 1], z = pos[i * 3 + 2], ny = nor.getY(i), slope = Math.sqrt(Math.max(0, 1 - ny * ny)) / Math.max(0.05, ny);
    const [rock, dirt, snow] = ground(res, variant, story, x, z, h, slope, o);
    // Darken where trees, rocks and the number token meet the ground, so nothing floats.
    let ao = 1;
    for (const [tx, tz, r, k] of touch) { const d = (x - tx) ** 2 + (z - tz) ** 2; if (d < r * r * 2.6) ao *= 1 - k * smooth(1.6, 0.25, Math.sqrt(d) / r); }
    ao *= 1 - 0.5 * smooth(2.5, 1.8, Math.hypot(x, z - TOKEN_Z));
    o.multiplyScalar(Math.max(0.24, ao)).toArray(col, i * 3);
    lay[i * 4] = GROUND[res]; lay[i * 4 + 1] = rock; lay[i * 4 + 2] = dirt; lay[i * 4 + 3] = snow;
  }
  g.setAttribute("color", new THREE.BufferAttribute(col, 3));
  g.setAttribute("lay", new THREE.BufferAttribute(lay, 4));
  return g;
}

export interface TileGeo { ground: THREE.BufferGeometry; solid: THREE.BufferGeometry; leaves: THREE.BufferGeometry }
const cache = new Map<string, TileGeo>();
export function tileGeometry(res: Terrain, variant: number, story: boolean) {
  const k = `${res}${variant}${story}`;
  let t = cache.get(k);
  if (!t) { const kit = decorate(res, variant, story); cache.set(k, (t = { ground: tileMesh(res, variant, story, kit.touch), solid: kit.b.build(), leaves: kit.l.build() })); }
  return t;
}

export const hasTile = (res: Terrain, variant: number, story: boolean) => cache.has(`${res}${variant}${story}`);
export const putTile = (res: Terrain, variant: number, story: boolean, t: TileGeo) => { if (!hasTile(res, variant, story)) cache.set(`${res}${variant}${story}`, t); };

/** Signed distance (positive at sea) from the coast of a set of tile centres. */
export const coast = (centers: [number, number][], x: number, z: number) => {
  let d = -1e9;
  for (const [cx, cz] of centers) d = Math.max(d, hexInside(x - cx, z - cz, R));
  return -d;
};
