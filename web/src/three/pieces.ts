import * as THREE from "three";
import { Bag, TEX, house } from "./terrain";

export type Seat = "RED" | "BLUE" | "ORANGE" | "WHITE";
export const SEAT_HEX: Record<Seat, string> = { RED: "#b23a30", BLUE: "#2f659f", ORANGE: "#d07a24", WHITE: "#ece8dd" };
const DARK: Record<Seat, string> = { RED: "#7f261f", BLUE: "#1f4670", ORANGE: "#98540f", WHITE: "#b9b3a4" };

const box = new THREE.BoxGeometry(1, 1, 1);
const memo = <T,>(f: (s: Seat) => T) => {
  const m = new Map<Seat, T>();
  return (s: Seat) => m.get(s) ?? (m.set(s, f(s)), m.get(s)!);
};

export const settlementGeo = memo((s) => {
  const b = new Bag();
  b.add(new THREE.CylinderGeometry(1.25, 1.35, 0.25, 20), { p: [0, 0.05, 0] }, "#b9a47c", { tex: TEX.dirt });
  house(b, 0, 0.1, 0, 1.45, 1.15, 1.75, { wall: SEAT_HEX[s], roof: DARK[s], chimney: true });
  return b.build();
});

export const cityGeo = memo((s) => {
  const b = new Bag();
  b.add(new THREE.CylinderGeometry(1.75, 1.9, 0.3, 22), { p: [0, 0.05, 0] }, "#aaa08c", { tex: TEX.rock });
  house(b, 0.5, 0.15, 0.15, 1.6, 1.35, 2, { wall: SEAT_HEX[s], roof: DARK[s], chimney: true, windows: 3 });
  // Keep with battlements and a pennant.
  b.add(box, { p: [-0.72, 1.45, -0.1], s: [1.15, 2.7, 1.15] }, SEAT_HEX[s], { shade: 0.1, tex: TEX.brick });
  b.add(box, { p: [-0.72, 2.85, -0.1], s: [1.38, 0.24, 1.38] }, DARK[s]);
  for (const x of [-1, 0, 1]) for (const z of [-1, 0, 1]) if (x || z) b.add(box, { p: [-0.72 + x * 0.54, 3.1, -0.1 + z * 0.54], s: [0.28, 0.32, 0.28] }, SEAT_HEX[s]);
  for (const y of [1.1, 1.95]) b.add(box, { p: [-0.72, y, 0.48], s: [0.2, 0.44, 0.05] }, "#33424c");
  b.add(new THREE.CylinderGeometry(0.03, 0.03, 1.2, 6), { p: [-0.72, 3.6, -0.1] }, "#4b3626");
  b.add(box, { p: [-0.42, 4, -0.1], s: [0.58, 0.32, 0.03] }, DARK[s]);
  return b.build();
});

/** A timber causeway, along +z. */
export const roadGeo = memo((s) => {
  const b = new Bag();
  const L = 6.3;
  for (const x of [-0.36, 0.36]) b.add(box, { p: [x, 0.2, 0], s: [0.16, 0.36, L] }, DARK[s], { tex: TEX.wood });
  const n = 14;
  for (let i = 0; i < n; i++) b.add(box, { p: [0, 0.42, (i / (n - 1) - 0.5) * (L - 0.4)], r: [0, (i % 3) * 0.02 - 0.02, 0], s: [1.02, 0.13, L / n - 0.05] }, SEAT_HEX[s], { shade: (i % 3) * 0.06, tex: TEX.wood });
  return b.build();
});

export const robberGeo = (() => {
  const b = new Bag();
  const prof = [[0, 0], [0.95, 0], [1, 0.16], [0.82, 0.3], [0.62, 1.1], [0.42, 1.9], [0.36, 2.2], [0, 2.25]].map(([x, y]) => new THREE.Vector2(x, y));
  const cloak = new THREE.LatheGeometry(prof, 28);
  b.add(cloak, {}, (x, y, z, o) => o.set("#3a3b40").multiplyScalar(0.8 + 0.25 * Math.sin(Math.atan2(z, x) * 9) * Math.max(0, 1 - y / 2)));
  b.add(new THREE.SphereGeometry(0.52, 22, 16), { p: [0, 2.5, -0.04], s: [1, 1.12, 1.05] }, "#34353a");
  b.add(new THREE.ConeGeometry(0.4, 0.7, 18), { p: [0, 2.98, -0.2], r: [-0.45, 0, 0] }, "#34353a");
  b.add(new THREE.SphereGeometry(0.38, 18, 12), { p: [0, 2.46, 0.2] }, "#0f1012");
  for (const s of [-1, 1]) b.add(new THREE.SphereGeometry(0.05, 8, 6), { p: [s * 0.13, 2.52, 0.555] }, "#e8dfc8");
  b.add(new THREE.TorusGeometry(0.46, 0.09, 8, 24), { p: [0, 2.08, 0], r: [1.57, 0, 0] }, "#6b2e27");
  return b.build();
})();

export const boatGeo = (() => {
  const b = new Bag();
  const hull = new THREE.SphereGeometry(1, 20, 10, 0, Math.PI * 2, Math.PI / 2, Math.PI / 2);
  b.add(hull, { p: [0, 0.55, 0], s: [0.62, 0.75, 1.7] }, (_, y, __, o) => o.set(y > -0.3 ? "#a67750" : "#7d5638"), { tex: TEX.wood });
  b.add(new THREE.CylinderGeometry(1, 1, 0.08, 20), { p: [0, 0.55, 0], s: [0.6, 1, 1.66] }, "#c49b6c", { tex: TEX.wood });
  b.add(new THREE.CylinderGeometry(0.05, 0.07, 3.2, 8), { p: [0, 2, 0.1] }, "#6d472c");
  const sail = new THREE.PlaneGeometry(1.9, 1.9, 8, 8), P = sail.attributes.position;
  for (let i = 0; i < P.count; i++) P.setZ(i, 0.35 * (1 - (P.getX(i) / 0.95) ** 2) * (1 - (P.getY(i) / 1.3) ** 2));
  sail.computeVertexNormals();
  b.add(sail, { p: [0, 2.35, 0.15] }, "#f3ecdb");
  b.add(sail, { p: [0, 2.35, 0.13], r: [0, Math.PI, 0], s: [1, 1, -1] }, "#e6dcc5");
  return b.build();
})();
