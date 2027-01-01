/** Sheep, sculpted from soft-blended shapes, wrapped in a fleece surface, and posed on the graphics card. */
import * as THREE from "three";
import { mergeVertices } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { sheepDepth, sheepMat } from "./materials";
import { Bag, TEX, clamp, fbm, noise, rng, smooth } from "./terrain";

type V3 = [number, number, number];
type Field = (x: number, y: number, z: number) => number;
const ball = (c: V3, r: V3): Field => (x, y, z) => {
  const a = (x - c[0]) / r[0], b = (y - c[1]) / r[1], d = (z - c[2]) / r[2], k = Math.hypot(a, b, d);
  return (k - 1) * Math.min(...r);
};
/** Blend shapes into one skin. */
const blend = (k: number, ...f: Field[]): Field => (x, y, z) => {
  let d = f[0](x, y, z);
  for (let i = 1; i < f.length; i++) { const e = f[i](x, y, z), h = clamp(0.5 + (0.5 * (e - d)) / k); d = e + (d - e) * h - k * h * (1 - h); }
  return d;
};
/** Shrink-wrap a sphere onto a field, seen from `c`. */
function skin(field: Field, c: V3, detail: number, reach: number, bump?: (x: number, y: number, z: number) => number) {
  const g = mergeVertices(new THREE.IcosahedronGeometry(1, detail).deleteAttribute("normal").deleteAttribute("uv")), P = g.attributes.position;
  for (let i = 0; i < P.count; i++) {
    const dx = P.getX(i), dy = P.getY(i), dz = P.getZ(i), l = Math.hypot(dx, dy, dz);
    let a = 0, b = reach;
    for (let n = 0; n < 16; n++) { const t = (a + b) / 2; if (field(c[0] + (dx / l) * t, c[1] + (dy / l) * t, c[2] + (dz / l) * t) < 0) a = t; else b = t; }
    let t = a;
    if (bump) t += bump(c[0] + (dx / l) * t, c[1] + (dy / l) * t, c[2] + (dz / l) * t);
    P.setXYZ(i, c[0] + (dx / l) * t, c[1] + (dy / l) * t, c[2] + (dz / l) * t);
  }
  g.computeVertexNormals();
  return g;
}

/** Lumps of fleece, closer together along the back. */
const fluff = (x: number, y: number, z: number) => (noise(x * 9 + y * 6 + 40, z * 9 - y * 5 + 40) - 0.45) * 0.055 + (noise(x * 21 + y * 12 + 80, z * 21 - y * 14 + 80) - 0.5) * 0.026;

function sheepGeo(fine: boolean, paint?: string) {
  const b = new Bag(), part: number[] = [], mark = (leg: number, head: number | ((y: number, z: number) => number)) => {
    for (let i = part.length / 2; i < b.pos.length / 3; i++) part.push(leg, typeof head === "number" ? head : head(b.pos[i * 3 + 1], b.pos[i * 3 + 2]));
  };
  const c = new THREE.Color(), dye = new THREE.Color(paint ?? "#ffffff");
  const fleece = (x: number, y: number, z: number, o: THREE.Color) => {
    o.set("#efe4cd");
    // Grubby underneath and yellower at the rump; lumps are darker where they meet.
    o.lerp(c.set("#b7a07c"), smooth(0.72, 0.42, y) * 0.75 + 0.18 * fbm(x * 3 + 9, z * 3 + y * 2 + 9, 3));
    o.multiplyScalar(0.8 + 0.42 * clamp((fluff(x, y, z) + 0.04) / 0.08));
    // A farmer's paint mark across the back, sprayed on so its edge is uneven.
    if (paint) o.lerp(dye, smooth(0.5, 0.75, smooth(0.78, 1.04, y) * smooth(0.5, 0.2, Math.abs(z + 0.08)) + (fbm(x * 8 + 30, z * 8 + 30, 3) - 0.5) * 0.45) * 0.88);
  };
  // Barrel, hips, shoulders, then a neck that rises to the head.
  const body = blend(0.12, ball([0, 0.78, -0.04], [0.33, 0.315, 0.5]), ball([0, 0.8, -0.36], [0.29, 0.285, 0.26]), ball([0, 0.79, 0.28], [0.285, 0.3, 0.25]), ball([0, 0.97, 0.47], [0.165, 0.2, 0.19]));
  b.add(skin(body, [0, 0.82, 0.04], fine ? 30 : 13, 1.3, fluff), {}, fleece, { tex: TEX.wool });
  mark(0, (y, z) => smooth(0.34, 0.6, z) * smooth(0.72, 0.92, y));
  // Tail.
  b.add(skin(ball([0, 0, 0], [0.065, 0.17, 0.06]), [0, 0, 0], fine ? 8 : 4, 0.4, (x, y, z) => fluff(x * 2, y * 2, z * 2) * 0.6), { p: [0, 0.74, -0.63], r: [0.22, 0, 0] }, "#ddd0b6", { tex: TEX.wool });
  mark(0, 0);

  // Head: skull into a long tapering muzzle, in short dark hair.
  const hair = (_: number, y: number, z: number, o: THREE.Color) => o.set("#37302b").lerp(c.set("#5b4c42"), smooth(0.1, 0.3, z) * 0.55 + clamp(y * 1.4) * 0.3);
  const H: V3 = [0, 1.1, 0.66], tilt = 0.5, n = fine ? 16 : 7;
  const put = (l: V3): V3 => [H[0] + l[0], H[1] + l[1] * Math.cos(tilt) - l[2] * Math.sin(tilt), H[2] + l[1] * Math.sin(tilt) + l[2] * Math.cos(tilt)];
  const head = blend(0.07, ball([0, 0.01, 0], [0.108, 0.118, 0.13]), ball([0, -0.015, 0.15], [0.077, 0.082, 0.13]), ball([0, -0.022, 0.265], [0.063, 0.06, 0.062]), ball([0, 0.055, 0.1], [0.04, 0.045, 0.14]));
  b.add(skin(head, [0, 0, 0.09], n, 0.6), { p: H, r: [tilt, 0, 0] }, hair);
  const sph = new THREE.SphereGeometry(1, fine ? 16 : 8, fine ? 12 : 6);
  // Woolly forehead.
  b.add(skin(ball([0, 0, 0], [0.105, 0.075, 0.1]), [0, 0, 0], fine ? 10 : 5, 0.3, (x, y, z) => fluff(x * 2 + 1, y * 2, z * 2) * 0.7), { p: put([0, 0.105, -0.035]), r: [tilt, 0, 0] }, "#e9dec7", { tex: TEX.wool });
  for (const s of [-1, 1]) {
    // Ears: a cupped leaf, held out and slightly down.
    const ear = new THREE.SphereGeometry(1, fine ? 14 : 8, fine ? 10 : 6), E = ear.attributes.position;
    for (let i = 0; i < E.count; i++) { const x = E.getX(i), t = (x + 1) / 2, w = Math.sin(Math.PI * Math.pow(t, 0.75)) * 0.9 + 0.1; E.setXYZ(i, x, E.getY(i) * w * 0.35 + (E.getZ(i) * w) ** 2 * 0.5 - t * t * 0.35, E.getZ(i) * w); }
    ear.computeVertexNormals();
    b.add(ear, { p: put([s * 0.175, 0.045, -0.035]), r: [0.35, s > 0 ? 0.25 : Math.PI - 0.25, 0], s: [0.095, 0.045, 0.045] }, (_, y, z, o) => o.set("#3b332d").lerp(c.set("#8d6a5c"), smooth(0.05, -0.1, y) * smooth(0.6, 0.1, Math.abs(z))));
    // Eyes: amber with a level, dark pupil, under a lid.
    b.add(sph, { p: put([s * 0.092, 0.035, 0.068]), r: [tilt, s * 0.25, 0], s: [0.02, 0.023, 0.027] }, "#b98a3e");
    b.add(sph, { p: put([s * 0.105, 0.035, 0.071]), r: [0, s * 0.25, 0], s: [0.011, 0.008, 0.018] }, "#0d0b0a");
    b.add(sph, { p: put([s * 0.091, 0.052, 0.066]), r: [tilt, s * 0.25, 0], s: [0.022, 0.014, 0.031] }, "#2a2420");
    b.add(sph, { p: put([s * 0.026, -0.006, 0.322]), r: [0.5, s * 0.6, 0], s: [0.008, 0.013, 0.007] }, "#120e0c");
  }
  b.add(sph, { p: put([0, -0.05, 0.305]), r: [tilt, 0, 0], s: [0.042, 0.005, 0.022] }, "#171210");
  mark(0, 1);

  // Legs: woolly thigh, knee or hock, slim shank, split hoof.
  const r = rng(5);
  [[-1, 1], [1, 1], [-1, -1], [1, -1]].forEach(([sx, sz], i) => {
    const x = sx * 0.15, z = sz > 0 ? 0.3 : -0.36, hock = sz > 0 ? 0.012 : -0.05, q = fine ? 12 : 7;
    const ring: [number, number, number][] = [[0.62, 0, 0.082], [0.46, sz > 0 ? 0 : 0.02, 0.062], [0.34, hock * 0.7, 0.043], [0.28, hock, 0.044], [0.22, hock * 0.8, 0.033], [0.1, 0, 0.03], [0.065, 0.004, 0.038], [0.045, 0.006, 0.036]];
    const pos: number[] = [], idx: number[] = [];
    ring.forEach(([y, dz, rad]) => { for (let k = 0; k < q; k++) { const a = (k / q) * Math.PI * 2; pos.push(x + Math.cos(a) * rad, y, z + dz + Math.sin(a) * rad * 1.15); } });
    for (let j = 0; j < ring.length - 1; j++) for (let k = 0; k < q; k++) { const a = j * q + k, d = j * q + ((k + 1) % q); idx.push(a, d, a + q, d, d + q, a + q); }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setIndex(idx); g.computeVertexNormals();
    b.add(g, {}, (_, y, __, o) => o.set("#3a322c").lerp(c.set("#54473d"), smooth(0.3, 0.1, y) * 0.6));
    b.add(skin(ball([0, 0, 0], [0.1, 0.17, sz > 0 ? 0.115 : 0.14]), [0, 0, 0], fine ? 9 : 4, 0.4, (a, y, d) => fluff(a * 2 + i, y * 2, d * 2) * 0.7), { p: [x * 1.02, 0.55, z + (sz > 0 ? 0 : 0.015)], r: [0, r() * 6, 0] }, "#d6c8ab", { tex: TEX.wool });
    for (const t of [-1, 1]) b.add(new THREE.CylinderGeometry(0.72, 1, 1, fine ? 10 : 6), { p: [x + t * 0.019, 0.025, z + 0.016], s: [0.021, 0.05, 0.044] }, "#1c1714");
    mark(i + 1, 0);
  });

  const g = b.build();
  g.setAttribute("part", new THREE.Float32BufferAttribute(part, 2));
  return g;
}

const made = new Map<string, THREE.BufferGeometry>();
export interface Herd { mesh: THREE.InstancedMesh; pose: (i: number, step: number, stride: number, head: number) => void; update: () => void }
/** `n` sheep drawn together. With a paint colour they are the detailed ones from the trading exhibit. */
export function sheep(n: number, paint?: string): Herd {
  const key = paint ?? "";
  if (!made.has(key)) made.set(key, sheepGeo(!!paint, paint));
  const g = new THREE.BufferGeometry().copy(made.get(key)!), gait = new THREE.InstancedBufferAttribute(new Float32Array(n * 3), 3);
  g.setAttribute("aGait", gait);
  const mesh = new THREE.InstancedMesh(g, sheepMat, n), m = new THREE.Matrix4(), tint = new THREE.Color(), r = rng(n + key.length * 3);
  for (let i = 0; i < n; i++) { mesh.setMatrixAt(i, m); mesh.setColorAt(i, paint ? tint.set("#ffffff") : tint.setHSL(0.1, 0.12 + r() * 0.12, 0.84 + r() * 0.12)); }
  mesh.customDepthMaterial = sheepDepth;
  mesh.castShadow = mesh.receiveShadow = true; mesh.frustumCulled = false;
  return { mesh, pose: (i, step, stride, head) => gait.setXYZ(i, step, stride, head), update: () => { gait.needsUpdate = true; mesh.instanceMatrix.needsUpdate = true; } };
}
