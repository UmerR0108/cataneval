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
    const ridge = 1 - Math.abs(2 * fbm((x + ox) * 0.17, (z + oz) * 0.17, 5) - 1);
    const peak = Math.pow(ridge, 2.6) * 7.6 + fbm((x + ox) * 0.9, (z + oz) * 0.9, 3) * 0.9;
    h = peak * mix(0.28, 1, smooth(4.5, -2.5, z));
  } else {
    const w = x * 0.62 + z * 0.35 + n * 3.4 + ox;
    const saw = w / 2.6 - Math.floor(w / 2.6);
    h = 0.18 + 0.85 * (saw < 0.72 ? smooth(0, 0.72, saw) : 1 - smooth(0.72, 1, saw)) * (0.35 + n);
  }
  if (story) h = mix(h, Math.min(h, 0.12), clearing(x, z));
  return h * edge * token;
}

const PAL: Record<Terrain, [string, string, string]> = {
  // low, high, accent
  WOOD: ["#45563a", "#5c6b46", "#6b5a40"],
  SHEEP: ["#76894f", "#929f68", "#aaa977"],
  WHEAT: ["#b98f3e", "#cfa850", "#8f7038"],
  BRICK: ["#a2573a", "#bd7350", "#874630"],
  ORE: ["#6f7477", "#8d9294", "#f3f5f6"],
  DESERT: ["#d6b982", "#e6cf9f", "#c4a269"],
};
const c = new THREE.Color(), c2 = new THREE.Color();

function terrainColor(res: Terrain, variant: number, story: boolean, x: number, z: number, h: number, slope: number, out: THREE.Color) {
  const [lo, hi, acc] = PAL[res];
  const n = fbm(x * 0.55 + variant * 9, z * 0.55, 3);
  out.set(lo).lerp(c2.set(hi), clamp(n * 1.3 - 0.15));
  if (res === "WOOD") out.lerp(c2.set(acc), smooth(0.62, 0.8, fbm(x * 0.9 + 40, z * 0.9, 3)) * 0.55);
  if (res === "SHEEP") out.lerp(c2.set(acc), smooth(1, 2, h) * 0.6);
  if (res === "BRICK") {
    out.lerp(c2.set(acc), smooth(0.35, 0.9, slope) * 0.85);
    out.lerp(c2.set("#7c8a4b"), smooth(0.6, 0.72, fbm(x * 0.4 + 70, z * 0.4, 3)) * smooth(0.5, 0.1, slope) * 0.8);
  }
  if (res === "ORE") {
    out.lerp(c2.set("#55595c"), smooth(0.6, 1.5, slope) * 0.6);
    out.lerp(c2.set("#768259"), smooth(1.1, 0.3, h) * 0.75);
    out.lerp(c2.set(acc), smooth(3.1, 4, h + n * 0.9) * smooth(2.4, 1.1, slope));
  }
  if (res === "WHEAT" && !story) out.multiplyScalar(0.92 + 0.08 * Math.sin(x * 5));
  if (story && res !== "DESERT") out.lerp(c2.set(res === "WOOD" ? "#7a6443" : res === "SHEEP" ? "#87985c" : res === "ORE" ? "#8b8a84" : res === "BRICK" ? "#b9825c" : "#9a7a47"), clearing(x, z) * 0.75);
  const d = Math.hypot(x, z - TOKEN_Z);
  if (d < 3) out.lerp(c2.set("#c9b184"), smooth(2.9, 2.1, d) * 0.55);
}

/** Collects many small parts into one vertex-coloured mesh, so a whole tile is two draw calls. */
export class Bag {
  pos: number[] = [];
  nor: number[] = [];
  col: number[] = [];
  sway: number[] = [];
  private m = new THREE.Matrix4();
  private nm = new THREE.Matrix3();
  private v = new THREE.Vector3();

  add(
    geo: THREE.BufferGeometry,
    place: { p?: [number, number, number]; r?: [number, number, number]; s?: number | [number, number, number] },
    color: string | ((x: number, y: number, z: number, o: THREE.Color) => void),
    opt: { sway?: number; shade?: number } = {},
  ) {
    const { p = [0, 0, 0], r = [0, 0, 0], s = 1 } = place;
    const sc = typeof s === "number" ? [s, s, s] : s;
    this.m.compose(new THREE.Vector3(...p), new THREE.Quaternion().setFromEuler(new THREE.Euler(...r)), new THREE.Vector3(sc[0], sc[1], sc[2]));
    this.nm.getNormalMatrix(this.m);
    const g = geo.index ? geo.toNonIndexed() : geo;
    const P = g.attributes.position, N = g.attributes.normal;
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
    }
    return this;
  }
  build() {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(this.pos, 3));
    g.setAttribute("normal", new THREE.Float32BufferAttribute(this.nor, 3));
    g.setAttribute("color", new THREE.Float32BufferAttribute(this.col, 3));
    g.setAttribute("sway", new THREE.Float32BufferAttribute(this.sway, 1));
    return g;
  }
}

const flat = (g: THREE.BufferGeometry) => {
  const n = g.index ? g.toNonIndexed() : g;
  n.computeVertexNormals();
  return n;
};
const box = new THREE.BoxGeometry(1, 1, 1);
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
const rocks = [0, 1, 2, 3].map((i) => rockGeo(i));
export const nugget = rockGeo(9, 0);

function leafBlob(seed: number) {
  const g = mergeVertices(new THREE.IcosahedronGeometry(1, 2).deleteAttribute("normal").deleteAttribute("uv"));
  const P = g.attributes.position;
  for (let i = 0; i < P.count; i++) {
    const x = P.getX(i), y = P.getY(i), z = P.getZ(i);
    const k = 0.78 + 0.46 * noise(x * 2.6 + seed * 7 + 20, z * 2.6 + y * 3.1 + 20);
    P.setXYZ(i, x * k, y * k, z * k);
  }
  g.computeVertexNormals();
  return g;
}
const blobs = [0, 1, 2].map(leafBlob);

/** One skirt of a conifer: a cone whose rim is ragged and droops between branches. */
function skirt(seed: number) {
  const g = new THREE.ConeGeometry(1, 1, 14, 1, true), P = g.attributes.position, r = rng(seed + 50);
  for (let i = 0; i < P.count; i++) {
    if (P.getY(i) > 0) continue;
    const tip = i % 2 === 0;
    const k = (tip ? 1.06 : 0.76) + r() * 0.12;
    P.setXYZ(i, P.getX(i) * k, P.getY(i) - (tip ? 0.12 : -0.05), P.getZ(i) * k);
  }
  const n = g.toNonIndexed();
  n.computeVertexNormals();
  return n;
}
const skirts = [0, 1, 2].map(skirt);

function conifer(b: Bag, x: number, y: number, z: number, h: number, rand: () => number) {
  b.add(cyl(0.05, 0.09, 1, 6), { p: [x, y + h * 0.12, z], s: [h * 0.5, h * 0.3, h * 0.5] }, "#5b4330");
  const tint = 0.82 + rand() * 0.34, warm = rand();
  const layers = 5;
  for (let i = 0; i < layers; i++) {
    const t = i / (layers - 1);
    const w = h * (0.27 - 0.19 * t);
    b.add(
      skirts[(i + Math.floor(rand() * 3)) % 3],
      { p: [x, y + h * (0.3 + 0.6 * t), z], r: [0, rand() * 6, 0], s: [w, h * 0.32, w] },
      (_, ly, __, o) => o.set(warm > 0.75 ? "#667a4d" : "#456350").multiplyScalar(tint * (0.72 + 0.42 * t) * (ly > 0 ? 0.74 : 1.12)),
      { sway: 0.012 },
    );
  }
}
function broadleaf(b: Bag, x: number, y: number, z: number, h: number, rand: () => number) {
  b.add(cyl(0.06, 0.1, 1, 6), { p: [x, y + h * 0.25, z], s: [h * 0.6, h * 0.55, h * 0.6] }, "#6a5038");
  const tint = 0.85 + rand() * 0.3;
  for (let i = 0; i < 4; i++) {
    const a = rand() * 6.28, rr = i ? h * 0.17 : 0, s = h * (i ? 0.2 + rand() * 0.06 : 0.29);
    b.add(
      blobs[i % 3],
      { p: [x + Math.cos(a) * rr, y + h * (0.6 + (i ? rand() * 0.16 - 0.04 : 0.1)), z + Math.sin(a) * rr], r: [0, rand() * 6, 0], s },
      (_, ly, __, o) => o.set("#768850").multiplyScalar(tint * (0.82 + 0.26 * ly)),
      { sway: 0.015 },
    );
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
  const at = (lx: number, ly: number, lz: number): [number, number, number] => [x + lx * cos + lz * sin, y + ly, z - lx * sin + lz * cos];
  const rh = o.roofH ?? w * 0.55;
  const part = (l: [number, number, number], s: [number, number, number], col: string, r: [number, number, number] = [0, rot, 0]) => b.add(box, { p: at(...l), r, s }, col);
  part([0, h * 0.06, 0], [w * 1.07, h * 0.12, d * 1.05], "#8e8a80");
  part([0, h / 2, 0], [w, h, d], o.wall);
  b.add(gable, { p: at(0, h, 0), r: [0, rot, 0], s: [w, rh, d] }, o.wall, { shade: -0.05 });
  // Two roof slabs with an overhang, so the eaves cast a shadow line.
  const len = Math.hypot(w / 2, rh) * 1.2, ang = Math.atan2(rh, w / 2);
  for (const side of [-1, 1]) {
    const e = new THREE.Euler(0, rot, -side * ang, "YXZ");
    const q = new THREE.Euler().setFromQuaternion(new THREE.Quaternion().setFromEuler(e));
    b.add(box, { p: at(side * w * 0.27, h + rh * 0.47, 0), r: [q.x, q.y, q.z], s: [len, w * 0.09, d * 1.16] }, o.roof, { shade: side > 0 ? 0.03 : -0.03 });
  }
  part([0, h + rh * 1.01, 0], [w * 0.1, w * 0.07, d * 1.17], o.roof);
  if (o.door !== false) part([0, h * 0.3, d / 2], [w * 0.22, h * 0.58, 0.06], "#4b3626");
  const n = o.windows ?? 2;
  for (let i = 0; i < n; i++) {
    const lz = (i / Math.max(1, n - 1) - 0.5) * d * 0.55;
    for (const side of [-1, 1]) {
      part([(side * w) / 2, h * 0.58, lz], [0.08, h * 0.32, d * 0.15], "#f4ead2");
      part([side * (w / 2 + 0.015), h * 0.58, lz], [0.08, h * 0.24, d * 0.1], "#33424c");
    }
  }
  part([0, h * 1.12, d / 2], [w * 0.16, h * 0.24, 0.06], "#33424c");
  if (o.chimney) part([w * 0.24, h + rh * 0.86, -d * 0.24], [w * 0.15, rh * 0.95, w * 0.15], "#9c6a52");
}

export function logGeo() {
  const b = new Bag();
  b.add(cyl(1, 1, 1, 12), {}, (x, y, z, o) => (Math.abs(y) > 0.49 && Math.hypot(x, z) < 0.99 ? o.set("#e0bd86") : o.set(Math.abs(y) > 0.499 ? "#b98d58" : "#7a5638")));
  const g = b.build();
  // Caps: pale wood, bark on the wall. CylinderGeometry shares rim positions, so colour by normal.
  const N = g.attributes.normal, C = g.attributes.color;
  for (let i = 0; i < N.count; i++) c.set(Math.abs(N.getY(i)) > 0.9 ? "#dcb67e" : "#76533a"), C.setXYZ(i, c.r, c.g, c.b);
  g.rotateX(Math.PI / 2);
  return g;
}

export function sheepGeo(scarf?: string) {
  const b = new Bag(), r = rng(3);
  const wool = (_: number, y: number, __: number, o: THREE.Color) => o.set("#f1ece0").multiplyScalar(0.86 + 0.14 * clamp(y + 0.6));
  b.add(blobs[0], { p: [0, 0.78, 0], s: [0.44, 0.42, 0.62] }, wool);
  for (let i = 0; i < 22; i++) {
    const a = r() * 6.28, t = r() * 2 - 1, k = Math.sqrt(1 - t * t);
    b.add(blobs[i % 3], { p: [Math.cos(a) * k * 0.36, 0.8 + Math.sin(a) * k * 0.32, t * 0.52], r: [r() * 6, r() * 6, 0], s: 0.19 + r() * 0.07 }, wool);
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
    b.add(new THREE.SphereGeometry(1, 24, 10, 0, Math.PI * 2, 0, 1.62), { p: [0, 0.8, -0.08], s: [0.66, 0.62, 0.42] }, scarf);
  }
  return b.build();
}

export function stalkGeo() {
  const b = new Bag();
  b.add(cyl(0.012, 0.016, 1, 3), { p: [0, 0.5, 0] }, (_, y, __, o) => o.set("#b89546").multiplyScalar(0.7 + 0.4 * (y + 0.5)), { sway: 0.1 });
  b.add(new THREE.SphereGeometry(1, 5, 4), { p: [0, 0.95, 0], s: [0.045, 0.13, 0.045] }, "#e3bd62", { sway: 0.1 });
  return b.build();
}

function fence(b: Bag, pts: [number, number][], h: (x: number, z: number) => number) {
  for (let i = 0; i < pts.length; i++) {
    const [x, z] = pts[i], y = h(x, z);
    b.add(box, { p: [x, y + 0.36, z], s: [0.1, 0.8, 0.1] }, "#8a6b48");
    const nx = pts[i + 1];
    if (!nx) continue;
    const y2 = h(nx[0], nx[1]), len = Math.hypot(nx[0] - x, nx[1] - z), a = Math.atan2(nx[0] - x, nx[1] - z);
    for (const k of [0.28, 0.56]) b.add(box, { p: [(x + nx[0]) / 2, (y + y2) / 2 + k, (z + nx[1]) / 2], r: [-Math.atan2(y2 - y, len), a, 0], s: [0.05, 0.09, len] }, "#a4835a");
  }
}

function decorate(res: Terrain, variant: number, story: boolean) {
  const b = new Bag(), rand = rng(variant * 13 + res.length * 7 + (story ? 101 : 0) + res.charCodeAt(0));
  const H = (x: number, z: number) => heightAt(res, variant, story, x, z);
  const free = (x: number, z: number, m = 0.7, tok = 2.7) =>
    hexInside(x, z, TILE_R) > m && Math.hypot(x, z - TOKEN_Z) > tok && !(story && Math.abs(x) < 7.7 && z > -5.6 && z < 2.9);
  const taken: [number, number, number][] = [];
  const spot = (gap: number, m = 0.7, tries = 60, tok = 2.7): [number, number] | null => {
    for (let i = 0; i < tries; i++) {
      const x = (rand() * 2 - 1) * 8.6, z = (rand() * 2 - 1) * 9.4;
      if (!free(x, z, m, tok) || taken.some(([a, d, g]) => Math.hypot(a - x, d - z) < (g + gap) / 2)) continue;
      taken.push([x, z, gap]);
      return [x, z];
    }
    return null;
  };
  const rock = (x: number, z: number, s: number, col: string) =>
    b.add(rocks[Math.floor(rand() * 4)], { p: [x, H(x, z) + s * 0.25, z], r: [rand(), rand() * 6, rand()], s }, col, { shade: rand() * 0.2 - 0.1 });
  const grass = (n: number, col: string) => {
    for (let i = 0; i < n; i++) {
      const x = (rand() * 2 - 1) * 8.6, z = (rand() * 2 - 1) * 9.4;
      if (!free(x, z, 0.35, 2.4)) continue;
      const y = H(x, z);
      for (let k = 0; k < 3; k++) b.add(cyl(0, 0.035, 1, 3), { p: [x + rand() * 0.16, y + 0.12, z + rand() * 0.16], r: [rand() * 0.6 - 0.3, 0, rand() * 0.6 - 0.3], s: [1, 0.3 + rand() * 0.2, 1] }, col, { sway: 0.05, shade: rand() * 0.3 - 0.15 });
    }
  };

  if (res === "WOOD") {
    if (!story) {
      // A small log pile and stumps, so every forest looks worked.
      const lx = variant === 1 ? -4.4 : 4.3, lz = 3.6;
      taken.push([lx, lz, 3.4]);
      const lg = logGeo();
      for (let r = 0; r < 3; r++) for (let i = 0; i < 4 - r; i++) b.add(lg, { p: [lx + (i - (3 - r) / 2) * 0.46, H(lx, lz) + 0.23 + r * 0.4, lz], s: [0.23, 0.23, 2], r: [0, 0.02 * (i - 1), 0] }, (x, y, z, o) => o.set(Math.abs(z) > 0.49 ? "#dcb67e" : "#76533a"));
    }
    const n = story ? 80 : 64;
    for (let i = 0; i < n; i++) {
      const p = spot(1.12, 0.75);
      if (!p) continue;
      const y = H(...p) - 0.05;
      // Keep the view of the log piles open.
      const low = story && p[1] > 0;
      if (low) conifer(b, p[0], y, p[1], 1 + rand() * 0.5, rand);
      else if (rand() < 0.17) broadleaf(b, p[0], y, p[1], 2 + rand() * 0.9, rand);
      else conifer(b, p[0], y, p[1], 2.3 + rand() * 1.9, rand);
    }
    for (let i = 0; i < 6; i++) {
      const p = spot(0.6);
      if (p) b.add(cyl8, { p: [p[0], H(...p) + 0.12, p[1]], s: [0.2, 0.32, 0.2] }, "#a47f55");
    }
    grass(60, "#6d8a48");
  }

  if (res === "SHEEP") {
    const pts: [number, number][] = [];
    for (let i = 0; i <= 13; i++) {
      const a = Math.PI * (0.98 + i * 0.081) + variant * 0.2;
      pts.push([Math.cos(a) * 6.9, Math.sin(a) * 6.9]);
    }
    fence(b, pts.filter(([x, z]) => hexInside(x, z, TILE_R) > 0.5), H);
    for (let i = 0; i < 4; i++) {
      const p = spot(2.4, 1);
      if (p) broadleaf(b, p[0], H(...p) - 0.05, p[1], 2.2 + rand() * 0.7, rand);
    }
    for (let i = 0; i < 6; i++) { const p = spot(0.8); if (p) rock(p[0], p[1], 0.18 + rand() * 0.22, "#a7a79c"); }
    for (let i = 0; i < 60; i++) {
      const p = spot(0.1, 0.5, 8);
      if (p) b.add(new THREE.SphereGeometry(1, 5, 4), { p: [p[0], H(...p) + 0.17, p[1]], s: 0.055 }, rand() > 0.5 ? "#f6f1de" : "#e8cf73");
    }
    grass(260, "#87985a");
  }

  if (res === "WHEAT") {
    const bx = variant === 1 ? 4.6 : -4.5, bz = story ? -7 : -3.4;
    if (!story) {
      taken.push([bx, bz, 5.2]);
      house(b, bx, H(bx, bz), bz, 1.9, 1.5, 2.7, { wall: "#a8493a", roof: "#5d5a55", rot: 0.5 + variant, windows: 2 });
      b.add(cyl(0.55, 0.55, 2.6, 14), { p: [bx + 2, 1.3, bz - 0.7] }, "#d9d3c4");
      b.add(new THREE.SphereGeometry(0.57, 14, 8, 0, 6.3, 0, 1.57), { p: [bx + 2, 2.6, bz - 0.7] }, "#8d9295");
    }
    for (let i = 0; i < (story ? 5 : 6); i++) {
      const p = spot(1.6, 1);
      if (!p) continue;
      const ry = rand() * 3;
      b.add(cyl(0.48, 0.48, 0.75, 16), { p: [p[0], H(...p) + 0.46, p[1]], r: [Math.PI / 2, 0, ry] }, (x, _, z, o) => o.set("#dcb65c").multiplyScalar(0.86 + 0.14 * Math.sin(Math.hypot(x, z) * 40)));
    }
    const dir = variant * 1.05 + 0.3, dc = Math.cos(dir), ds = Math.sin(dir);
    const ear = new THREE.SphereGeometry(1, 4, 3);
    for (let i = -24; i <= 24; i++) for (let j = -42; j <= 42; j++) {
      const u = i * 0.44, v = j * 0.24 + rand() * 0.14;
      if (i % 9 === 0) continue;
      const x = u * dc - v * ds + rand() * 0.08, z = u * ds + v * dc;
      if (!free(x, z, 0.35, 2.3) || taken.some(([a, d, g]) => Math.hypot(a - x, d - z) < g / 2)) continue;
      const y = H(x, z), h = 0.75 + rand() * 0.32, t = rand() * 0.26 - 0.13;
      b.add(cyl(0.02, 0.05, 1, 3), { p: [x, y + h / 2, z], r: [rand() * 0.24 - 0.12, rand() * 3, rand() * 0.24 - 0.12], s: [1, h, 1] }, "#b8923f", { sway: 0.09, shade: t });
      b.add(ear, { p: [x, y + h, z], s: [0.075, 0.2, 0.075] }, "#e2b957", { sway: 0.09, shade: t });
    }
  }

  if (res === "BRICK") {
    const kx = story ? 5 : variant === 1 ? -4.2 : 4.4, kz = story ? -6.6 : 1.4;
    if (!story) {
      taken.push([kx, kz, 4]);
      const y = H(kx, kz);
      b.add(cyl(0.85, 1.15, 1.5, 18), { p: [kx, y + 0.7, kz] }, "#9a4f38");
      b.add(new THREE.SphereGeometry(0.86, 18, 9, 0, 6.3, 0, 1.57), { p: [kx, y + 1.42, kz] }, "#a85a40");
      b.add(cyl(0.2, 0.28, 1.4, 10), { p: [kx, y + 2.6, kz] }, "#84432f");
      b.add(box, { p: [kx, y + 0.42, kz + 1.02], s: [0.62, 0.8, 0.35] }, "#2b211d");
      for (let s = 0; s < 3; s++) {
        const sx = kx + (kx > 0 ? -1 : 1) * (1.9 + s * 0.95), sz = kz + 1.1 - s * 0.35, sy = H(sx, sz);
        for (let l = 0; l < 4; l++) for (let i = 0; i < 6; i++) b.add(box, { p: [sx + ((i % 3) - 1) * 0.24, sy + 0.09 + l * 0.15, sz + (i > 2 ? 0.24 : -0.24)], s: [0.215, 0.13, 0.45] }, "#b8573c", { shade: rand() * 0.3 - 0.15 });
      }
      taken.push([kx + (kx > 0 ? -2.8 : 2.8), kz + 0.7, 3]);
    }
    for (let i = 0; i < 16; i++) { const p = spot(0.9, 0.9); if (p) rock(p[0], p[1], 0.2 + rand() * 0.42, "#a35d42"); }
    for (let i = 0; i < 9; i++) { const p = spot(1.4, 0.9); if (p) (rand() > 0.4 ? conifer : broadleaf)(b, p[0], H(...p) - 0.05, p[1], 1.4 + rand() * 0.8, rand); }
    grass(70, "#8c8a4c");
  }

  if (res === "ORE") {
    for (let i = 0; i < 22; i++) { const p = spot(0.8, 0.8); if (p) rock(p[0], p[1], 0.2 + rand() * 0.5, "#7d8285"); }
    const crystal = flat(new THREE.OctahedronGeometry(1));
    for (let i = 0; i < 9; i++) {
      const p = spot(1.1, 1);
      if (!p) continue;
      for (let k = 0; k < 4; k++) b.add(crystal, { p: [p[0] + rand() * 0.5 - 0.25, H(...p) + 0.2, p[1] + rand() * 0.5 - 0.25], r: [rand() * 0.9 - 0.45, rand() * 3, rand() * 0.9 - 0.45], s: [0.13, 0.35 + rand() * 0.35, 0.13] }, "#5f7f97", { shade: rand() * 0.4 });
    }
    for (let i = 0; i < 12; i++) { const p = spot(1.1, 0.7); if (p && H(...p) < 1.6) conifer(b, p[0], H(...p) - 0.05, p[1], 1.2 + rand() * 0.8, rand); }
    if (!story) {
      const mx = variant === 1 ? -3.9 : 3.9, mz = 3.1, y = H(mx, mz);
      b.add(box, { p: [mx, y + 0.55, mz - 0.2], s: [1.1, 1.1, 0.5] }, "#1f1d1c");
      for (const s of [-0.6, 0.6]) b.add(box, { p: [mx + s, y + 0.6, mz + 0.1], s: [0.17, 1.25, 0.2] }, "#8a6742");
      b.add(box, { p: [mx, y + 1.25, mz + 0.1], s: [1.6, 0.18, 0.24] }, "#9a744b");
    }
    grass(50, "#7f8a58");
  }

  if (res === "DESERT") {
    const cap = new THREE.CapsuleGeometry(1, 1, 5, 10);
    const cactusCol = (_: number, y: number, __: number, o: THREE.Color) => o.set("#5f7f4c").multiplyScalar(0.88 + 0.1 * y);
    for (let i = 0; i < (story ? 6 : 8); i++) {
      const p = spot(2, 1);
      if (!p) continue;
      const y = H(...p), h = 0.75 + rand() * 0.6;
      b.add(cap, { p: [p[0], y + h * 0.75, p[1]], s: [0.17, h * 0.55, 0.17] }, cactusCol);
      for (const s of [-1, 1]) {
        if (rand() < 0.25) continue;
        const ay = y + h * (0.65 + rand() * 0.3);
        b.add(cap, { p: [p[0] + s * 0.26, ay, p[1]], r: [0, 0, 1.57], s: [0.095, 0.13, 0.095] }, cactusCol);
        b.add(cap, { p: [p[0] + s * 0.42, ay + 0.22, p[1]], s: [0.095, 0.2, 0.095] }, cactusCol);
      }
    }
    for (let i = 0; i < 16; i++) { const p = spot(0.8, 0.8); if (p) rock(p[0], p[1], 0.14 + rand() * 0.4, "#c09a69"); }
    grass(40, "#b7a468");
  }
  return b.build();
}

function tileMesh(res: Terrain, variant: number, story: boolean) {
  const N = 34, step = TILE_R / N;
  const id = new Map<number, number>(), pos: number[] = [], idx: number[] = [];
  const key = (q: number, r: number) => (q + N) * 1000 + r + N;
  for (let q = -N; q <= N; q++) for (let r = -N; r <= N; r++) {
    if (Math.abs(q + r) > N) continue;
    const x = q * APOTHEM * step, z = (r + q * 0.5) * step;
    id.set(key(q, r), pos.length / 3);
    const rim = Math.abs(q + r) === N || Math.abs(q) === N || Math.abs(r) === N;
    pos.push(x, rim ? -0.12 : heightAt(res, variant, story, x, z), z);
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
  const col: number[] = [], nor = g.attributes.normal, o = new THREE.Color();
  for (let i = 0; i < pos.length / 3; i++) {
    const ny = nor.getY(i), slope = Math.sqrt(Math.max(0, 1 - ny * ny)) / Math.max(0.05, ny);
    terrainColor(res, variant, story, pos[i * 3], pos[i * 3 + 2], pos[i * 3 + 1], slope, o);
    col.push(o.r, o.g, o.b);
  }
  g.setAttribute("color", new THREE.Float32BufferAttribute(col, 3));
  g.setAttribute("sway", new THREE.Float32BufferAttribute(new Float32Array(pos.length / 3), 1));
  return g;
}

const cache = new Map<string, { ground: THREE.BufferGeometry; deco: THREE.BufferGeometry }>();
export function tileGeometry(res: Terrain, variant: number, story: boolean) {
  const k = `${res}${variant}${story}`;
  let t = cache.get(k);
  if (!t) cache.set(k, (t = { ground: tileMesh(res, variant, story), deco: decorate(res, variant, story) }));
  return t;
}

/** The slab of earth under each tile. */
export const slab = (() => {
  const g = new THREE.CylinderGeometry(TILE_R, TILE_R * 1.02, 0.7, 6, 1, true);
  g.translate(0, -0.45, 0);
  return flat(g);
})();

/** Signed distance (positive at sea) from the coast of a set of tile centres. */
export const coast = (centers: [number, number][], x: number, z: number) => {
  let d = -1e9;
  for (const [cx, cz] of centers) d = Math.max(d, hexInside(x - cx, z - cz, R));
  return -d;
};
