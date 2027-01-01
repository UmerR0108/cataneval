import { Billboard } from "@react-three/drei";
import { useFrame, type ThreeEvent } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { BoardState, Coord, Geometry, Move, Tile } from "@/lib/data";
import { cap } from "@/lib/data";
import { EXPLORE, STOP_NAMES, TERRAINS, goTo, touch, useStore } from "@/lib/store";
import { sheep, type Herd } from "./sheep";
import { decoMat, ghostMat, groundMat, leafMat, pieceMat, time } from "./materials";
import { Pin } from "./pins";
import { boatGeo, cityGeo, roadGeo, robberGeo, settlementGeo, type Seat } from "./pieces";
import { Bag, S, TEX, TOKEN_Z, box, heightAt, rng, smooth, tileGeometry, type Terrain } from "./terrain";

const variantOf = (t: Tile) => (t.id * 7 + (t.number ?? 0)) % 3;
export const xz = (p: [number, number]): [number, number] => [p[0] * S, p[1] * S];
/** A turned wooden disc with a softened edge; the number is printed on a separate cap. */
const TOKEN = new THREE.LatheGeometry([[1.8, 0], [1.84, 0.06], [1.84, 0.24], [1.79, 0.31], [1.7, 0.34], [1.66, 0.34]].map(([x, y]) => new THREE.Vector2(x, y)), 48);
const CAP = new THREE.CircleGeometry(1.67, 48).rotateX(-Math.PI / 2).translate(0, 0.34, 0);

const tokenTex = new Map<number, THREE.Texture>();
function numberTexture(n: number) {
  let t = tokenTex.get(n);
  if (t) return t;
  const cv = document.createElement("canvas");
  cv.width = cv.height = 256;
  const x = cv.getContext("2d")!;
  x.fillStyle = "#f0e2c0"; x.fillRect(0, 0, 256, 256);
  const r = rng(n);
  for (let i = 0; i < 260; i++) { x.fillStyle = `rgba(150,110,50,${r() * 0.07})`; x.fillRect(r() * 256, r() * 256, 40 + r() * 70, 1.5); }
  x.strokeStyle = "#a98d5c"; x.lineWidth = 5; x.beginPath(); x.arc(128, 128, 114, 0, 7); x.stroke();
  const hot = n === 6 || n === 8;
  x.fillStyle = hot ? "#a8281f" : "#2b2722";
  x.textAlign = "center"; x.textBaseline = "middle";
  x.font = `700 ${hot ? 132 : 118}px "Besley Variable", Georgia, serif`;
  x.fillText(String(n), 128, 112);
  const pips = 6 - Math.abs(7 - n);
  for (let i = 0; i < pips; i++) { x.beginPath(); x.arc(128 + (i - (pips - 1) / 2) * 21, 197, 7.5, 0, 7); x.fill(); }
  t = new THREE.CanvasTexture(cv);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  tokenTex.set(n, t);
  return t;
}
const tokenSide = new THREE.MeshStandardMaterial({ color: "#c9ae7a", roughness: 0.7 });
const capMats = new Map<number, THREE.Material>();
export function capMat(n: number) {
  let m = capMats.get(n);
  if (!m) capMats.set(n, (m = new THREE.MeshStandardMaterial({ map: numberTexture(n), roughness: 0.68 })));
  return m;
}

function Token({ tile, lit }: { tile: Tile; lit: boolean }) {
  const ref = useRef<THREE.Group>(null!);
  useFrame(({ camera }, dt) => {
    const m = ref.current, y = lit ? 1.5 + Math.sin(time.value * 3) * 0.12 : 0.01;
    m.position.y += (y - m.position.y) * Math.min(1, dt * 8);
    m.getWorldPosition(v0);
    // Numbers turn to stay readable as the board spins.
    const dx = camera.position.x - v0.x, dz = camera.position.z - v0.z;
    m.rotation.y = Math.hypot(dx, dz) < 4 ? 0 : Math.atan2(dx, dz);
  });
  return (
    <group ref={ref} position={[0, 0.01, TOKEN_Z]}>
      <mesh geometry={TOKEN} material={tokenSide} castShadow receiveShadow />
      <mesh geometry={CAP} material={capMat(tile.number!)} receiveShadow />
    </group>
  );
}
const v0 = new THREE.Vector3();

function Flock({ res, variant, story }: { res: Terrain; variant: number; story: boolean }) {
  const still = useStore((s) => s.still);
  const herd = useMemo(() => {
    const r = rng(variant + 77), homes = story ? [[-5.4, 5], [5.6, 4.6], [-3.4, -6.8], [4, -7.2], [0.4, -7.4]] : [[-3.8, 0.4], [0.6, -2], [4.2, 1.2], [-1.2, -5], [4.4, -4.4], [-5, -3.6]];
    return homes.map(([x, z]) => ({ x, z, r: story ? 0.6 : 1.1 + r() * 0.5, w: (0.1 + r() * 0.1) * (r() > 0.5 ? 1 : -1), a: r() * 6.28, s: 0.72 + r() * 0.2 }));
  }, [variant, story]);
  const flock: Herd = useMemo(() => sheep(herd.length), [herd]);
  const o = useMemo(() => new THREE.Object3D(), []);
  useFrame(() => {
    const t = still ? 0 : time.value;
    herd.forEach((h, i) => {
      // Walk, then stop to graze: the phase eases to a halt twice per loop.
      const ph = h.a + h.w * t * 2, a = ph + 0.5 * Math.sin(ph * 2), moving = 1 + Math.cos(ph * 2);
      const x = h.x + Math.cos(a) * h.r, z = h.z + Math.sin(a) * h.r * 0.8;
      const step = (t + i * 1.7) * 5.2, go = Math.min(1, moving);
      o.position.set(x, heightAt(res, variant, story, x, z) + Math.abs(Math.sin(step)) * 0.018 * go, z);
      o.rotation.set(0, Math.atan2(-Math.sin(a) * h.w, Math.cos(a) * 0.8 * h.w), Math.sin(step) * 0.018 * go);
      o.scale.setScalar(h.s);
      o.updateMatrix();
      flock.mesh.setMatrixAt(i, o.matrix);
      // Head down to graze whenever it stands still, with small bites.
      const graze = 1 - smooth(0.25, 0.8, moving);
      flock.pose(i, step, 0.42 * go, graze * (1.02 + Math.sin(t * 6 + i) * 0.05) + Math.sin(t * 0.8 + i * 2) * 0.06);
    });
    flock.update();
  });
  return <primitive object={flock.mesh} />;
}

const millGeo = (() => {
  const b = new Bag();
  b.add(new THREE.CylinderGeometry(0.62, 1.05, 3.2, 12), { p: [0, 1.6, 0] }, "#f0e8d6", { tex: TEX.wood });
  b.add(new THREE.ConeGeometry(0.8, 0.95, 12), { p: [0, 3.6, 0] }, "#9a6450", { tex: TEX.roof });
  b.add(box, { p: [0, 0.5, 0.95], s: [0.5, 1, 0.2] }, "#6d5440", { tex: TEX.wood });
  return b.build();
})();
const sailGeo = (() => {
  const b = new Bag();
  for (let i = 0; i < 4; i++) {
    const a = (i * Math.PI) / 2, at = (x: number, y: number): [number, number, number] => [x * Math.cos(a) - y * Math.sin(a), x * Math.sin(a) + y * Math.cos(a), 0];
    b.add(box, { p: at(0, 1.1), r: [0, 0, a], s: [0.08, 2.2, 0.06] }, "#8a6a48", { tex: TEX.wood });
    for (let k = 0; k < 5; k++) b.add(box, { p: at(0.22, 0.6 + k * 0.35), r: [0, 0, a], s: [0.44, 0.04, 0.05] }, "#8a6a48");
    b.add(box, { p: at(0.22, 1.3), r: [0, 0, a], s: [0.4, 1.55, 0.02] }, "#efe6d2");
  }
  return b.build();
})();
function Windmill({ variant }: { variant: number }) {
  const ref = useRef<THREE.Mesh>(null!);
  const [x, z] = variant === 1 ? [-4.6, -3.6] : [4.6, -2.6];
  const y = heightAt("WHEAT", variant, false, x, z);
  useFrame(() => { ref.current.rotation.z = time.value * 0.55; });
  return (
    <group position={[x, y, z]} rotation-y={variant * 0.5 - 0.3}>
      <mesh geometry={millGeo} material={decoMat} castShadow receiveShadow />
      <mesh ref={ref} geometry={sailGeo} material={decoMat} position={[0, 3.05, 0.95]} castShadow />
    </group>
  );
}

function TileView({ tile, story, lit, order, rise }: { tile: Tile; story: boolean; lit: boolean; order: number; rise: boolean }) {
  const ref = useRef<THREE.Group>(null!);
  const variant = variantOf(tile), res = tile.resource;
  const geo = tileGeometry(res, variant, story);
  const [x, z] = xz([tile.cx, tile.cy]);
  const still = useStore((s) => s.still);
  const born = useRef(-1);
  const [hover, setHover] = useState(false);
  const tour = useStore((s) => s.mode === "leaderboard" && s.landed === EXPLORE);
  useFrame(() => {
    if (born.current < 0) born.current = time.value;
    const t = still || !rise ? 1 : smooth(0, 0.7, time.value - born.current - order * 0.035);
    ref.current.position.y = (1 - t) * -7 + (hover && tour ? 0.35 : 0);
  });
  const stop = TERRAINS.indexOf(res as (typeof TERRAINS)[number]);
  const on = tour ? {
    onPointerOver: (e: ThreeEvent<PointerEvent>) => { e.stopPropagation(); setHover(true); touch(); },
    onPointerOut: () => { setHover(false); touch(); },
    onClick: (e: ThreeEvent<MouseEvent>) => { e.stopPropagation(); if (e.delta < 5) goTo(stop + 1); },
  } : {};
  return (
    <group ref={ref} position={[x, -7, z]}>
      <mesh geometry={geo.ground} material={groundMat} castShadow receiveShadow {...on} />
      <mesh geometry={geo.solid} material={decoMat} castShadow receiveShadow />
      <mesh geometry={geo.leaves} material={leafMat} castShadow receiveShadow />
      {tile.number != null && <Token tile={tile} lit={lit} />}
      {res === "SHEEP" && <Flock res={res} variant={variant} story={story} />}
      {res === "WHEAT" && !story && <Windmill variant={variant} />}
      {hover && tour && <Pin at={[0, 5, 0]}>{STOP_NAMES[stop]}: see what it explains</Pin>}
    </group>
  );
}

const pierCache = new WeakMap<Geometry, THREE.BufferGeometry>();
function piers(g: Geometry) {
  let geo = pierCache.get(g);
  if (geo) return geo;
  const b = new Bag(), r = rng(6);
  for (const port of g.ports) for (const n of port.nodes) {
    const [px, pz] = xz([port.x, port.y]), [nx, nz] = xz(g.nodes[n]);
    const dx = px - nx, dz = pz - nz, len = Math.hypot(dx, dz), l = Math.max(3, len - 1), a = Math.atan2(dx, dz), ux = dx / len, uz = dz / len;
    const at = (side: number, y: number, along: number): [number, number, number] => [nx + ux * (l / 2 + 0.6 + along) + uz * side, -0.42 + y, nz + uz * (l / 2 + 0.6 + along) - ux * side];
    const planks = Math.round(l / 0.3);
    for (let j = 0; j < planks; j++) b.add(box, { p: at((r() - 0.5) * 0.07, 0, (j / (planks - 1) - 0.5) * l), r: [0, a + (r() - 0.5) * 0.07, 0], s: [0.95 + r() * 0.12, 0.1, 0.26] }, "#a8865f", { shade: r() * 0.34 - 0.2, tex: TEX.wood });
    for (const side of [-0.42, 0.42]) for (const k of [-0.45, 0, 0.45]) b.add(box, { p: at(side, -0.4 + r() * 0.1, k * l), r: [0, a, 0], s: [0.16, 1.9, 0.16] }, "#80644a", { tex: TEX.wood });
  }
  pierCache.set(g, (geo = b.build()));
  return geo;
}
function PortView({ port, i }: { port: Geometry["ports"][number]; i: number }) {
  const [px, pz] = xz([port.x, port.y]), k = 1.13;
  const boat = useRef<THREE.Group>(null!);
  useFrame(() => {
    boat.current.position.y = -1.5 + Math.sin(time.value * 0.9 + i) * 0.1;
    boat.current.rotation.z = Math.sin(time.value * 0.7 + i * 2) * 0.05;
    boat.current.rotation.x = Math.sin(time.value * 0.55 + i) * 0.03;
  });
  return (
    <group>
      <group ref={boat} position={[px * k, -1.5, pz * k]} rotation-y={i * 1.1 + 0.4}><mesh geometry={boatGeo} material={decoMat} castShadow /></group>
      <Billboard position={[px, 2.5, pz]}><mesh material={portMaterial(port.ratio, port.resource)}><planeGeometry args={[3.5, 1.75]} /></mesh></Billboard>
    </group>
  );
}
const portMats = new Map<string, THREE.Material>();
function portMaterial(ratio: string, res: string) {
  const key = ratio + res;
  let m = portMats.get(key);
  if (!m) {
    const cv = document.createElement("canvas"); cv.width = 256; cv.height = 128;
    const x = cv.getContext("2d")!;
    x.fillStyle = "#7c5c3d"; x.beginPath(); x.roundRect(2, 2, 252, 124, 16); x.fill();
    x.fillStyle = "#f3ead5"; x.beginPath(); x.roundRect(9, 9, 238, 110, 11); x.fill();
    x.fillStyle = "#2b2722"; x.textAlign = "center"; x.textBaseline = "middle";
    x.font = `700 54px "Besley Variable", Georgia, serif`; x.fillText(ratio, 128, 45);
    x.font = `600 32px "Schibsted Grotesk Variable", sans-serif`; x.fillText(res === "ANY" ? "any" : res.toLowerCase(), 128, 93);
    const t = new THREE.CanvasTexture(cv); t.colorSpace = THREE.SRGBColorSpace;
    m = new THREE.MeshBasicMaterial({ map: t, transparent: true, toneMapped: false });
    portMats.set(key, m);
  }
  return m;
}

/** A piece that drops into place when it first appears. */
function Drop({ children, ...p }: { children: React.ReactNode; position: [number, number, number]; rotation?: [number, number, number] }) {
  const ref = useRef<THREE.Group>(null!), t0 = useRef(-1), still = useStore((s) => s.still);
  useFrame(() => {
    if (t0.current < 0) t0.current = time.value;
    const t = still ? 1 : Math.min(1, (time.value - t0.current) / 0.55);
    const fall = 1 - t * t, squash = t < 1 ? 1 : 1 + 0.12 * Math.exp(-(time.value - t0.current - 0.55) * 9) * Math.sin((time.value - t0.current - 0.55) * 26);
    ref.current.position.y = fall * 6;
    ref.current.scale.y = still ? 1 : squash;
  });
  return <group {...p}><group ref={ref}>{children}</group></group>;
}
const nodeSpin = (n: number) => ((n * 37) % 8) * 0.12 - 0.45;
const PATH_Y = -0.24;

export function Pieces({ geometry, state }: { geometry: Geometry; state: BoardState }) {
  return (
    <>
      {state.buildings.map((b) => {
        const [x, z] = xz(geometry.nodes[b.node]);
        const g = b.kind === "CITY" ? cityGeo(b.color) : settlementGeo(b.color);
        return <Drop key={`${b.node}${b.kind}${b.color}`} position={[x, PATH_Y, z]} rotation={[0, nodeSpin(b.node), 0]}><mesh geometry={g} material={pieceMat} castShadow receiveShadow scale={1.14} /></Drop>;
      })}
      {state.roads.map((r) => {
        const e = edgePose(geometry, r.edge);
        return <Drop key={r.edge.join()} position={[e.x, PATH_Y, e.z]} rotation={[0, e.a, 0]}><mesh geometry={roadGeo(r.color)} material={pieceMat} castShadow receiveShadow /></Drop>;
      })}
    </>
  );
}
function edgePose(g: Geometry, [a, b]: [number, number]) {
  const [ax, az] = xz(g.nodes[a]), [bx, bz] = xz(g.nodes[b]);
  return { x: (ax + bx) / 2, z: (az + bz) / 2, a: Math.atan2(bx - ax, bz - az) };
}
const tileAt = (g: Geometry, c: Coord) => g.tiles.find((t) => t.coord.join() === c.join())!;
function robberSpot(g: Geometry, coord: Coord, story: boolean): [number, number, number] {
  const t = tileAt(g, coord), [x, z] = xz([t.cx, t.cy]);
  const lx = 2.9, lz = TOKEN_Z - 0.6;
  return [x + lx, heightAt(t.resource, variantOf(t), story, lx, lz), z + lz];
}
function Robber({ geometry, coord, story }: { geometry: Geometry; coord: Coord; story: boolean }) {
  const ref = useRef<THREE.Mesh>(null!);
  const to = useMemo(() => new THREE.Vector3(...robberSpot(geometry, coord, story)), [geometry, coord, story]);
  const from = useRef(to.clone()), t = useRef(1);
  useEffect(() => { from.current.copy(ref.current.position); t.current = useStore.getState().still ? 1 : 0; }, [to]);
  useFrame((_, dt) => {
    t.current = Math.min(1, t.current + dt / 0.9);
    const k = smooth(0, 1, t.current);
    ref.current.position.lerpVectors(from.current, to, k);
    ref.current.position.y += Math.sin(k * Math.PI) * 7;
  });
  return <mesh ref={ref} position={to.toArray()} geometry={robberGeo} material={pieceMat} scale={1.05} castShadow receiveShadow />;
}

export function BoardView({ geometry, state, id, story, roll }: { geometry: Geometry; state: BoardState | null; id: string; story?: Set<number>; roll?: number | null }) {
  const isStory = !!story;
  return (
    <group key={id}>
      {geometry.tiles.map((t, i) => (
        <TileView key={t.id} tile={t} order={i} rise={!isStory} story={story?.has(t.id) ?? false} lit={roll === t.number && roll != null && state?.robber.join() !== t.coord.join()} />
      ))}
      <mesh geometry={piers(geometry)} material={decoMat} castShadow receiveShadow />
      {geometry.ports.map((p, i) => <PortView key={i} i={i} port={p} />)}
      {state && <Pieces geometry={geometry} state={state} />}
      {state && !isStory && <Robber geometry={geometry} coord={state.robber} story={false} />}
    </group>
  );
}

const barMat = { tied: new THREE.MeshStandardMaterial({ color: "#3f7d56", roughness: 0.6 }), rest: new THREE.MeshStandardMaterial({ color: "#f4efe3", roughness: 0.7 }), spot: new THREE.MeshStandardMaterial({ color: "#fdfaf2", roughness: 0.5 }), hot: new THREE.MeshStandardMaterial({ color: "#1d5470", roughness: 0.5 }) };
const DISC = new THREE.CylinderGeometry(0.85, 0.95, 0.3, 26), BAR = new THREE.CylinderGeometry(0.42, 0.42, 1, 18).translate(0, 0.5, 0);

function targetPos(g: Geometry, m: Move): [number, number, number] | null {
  const t = m.target;
  if (t.kind === "node") { const [x, z] = xz(g.nodes[t.node]); return [x, 0.05, z]; }
  if (t.kind === "edge") { const e = edgePose(g, t.edge); return [e.x, 0.05, e.z]; }
  if (t.kind === "hex") { const h = tileAt(g, t.coord), [x, z] = xz([h.cx, h.cy]); return [x, 0.6, z + TOKEN_Z]; }
  return null;
}
const targetKey = (m: Move) => JSON.stringify(m.target);

/** Legal moves on the board: plain discs until answers are shown, then columns as tall as their win chance. */
export function MoveSpots() {
  const pos = useStore((s) => s.data!.positions[s.posIdx]);
  const { hoverMove, focusMove } = useStore();
  const guess = useStore((s) => s.guess[pos.id]);
  const shown = useStore((s) => !!s.shown[pos.id]);
  const set = useStore((s) => s.set);
  const spots = useMemo(() => {
    const seen = new Map<string, Move>();
    for (const m of [...pos.moves].sort((a, b) => a.rank - b.rank)) if (m.target.kind !== "other" && !seen.has(targetKey(m))) seen.set(targetKey(m), m);
    return [...seen.values()];
  }, [pos]);
  const active = pos.moves.find((m) => m.move_number === (hoverMove ?? focusMove ?? guess));
  const labels = useMemo(() => {
    if (!shown) return [];
    const by = new Map<string, { at: [number, number, number]; h: number; names: string[] }>();
    const add = (n: number | null | undefined, name: string) => {
      const m = pos.moves.find((x) => x.move_number === n), at = m && targetPos(pos.geometry, m);
      if (!m || !at) return;
      const k = targetKey(m), e = by.get(k) ?? { at, h: barH(m, pos.best_win_prob), names: [] };
      e.names.push(name); by.set(k, e);
    };
    add(pos.best_move_number, "Best");
    add(guess, "You");
    for (const m of pos.models) if (m.valid && (m.key === "gemini-3.8-flash" || m.key === "claude-opus-5")) add(m.chosen_move, m.key === "claude-opus-5" ? "Opus 5" : "Gemini");
    return [...by.values()];
  }, [pos, shown, guess]);
  return (
    <group>
      {spots.map((m) => {
        const at = targetPos(pos.geometry, m)!, on = active && targetKey(active) === targetKey(m);
        return (
          <group key={targetKey(m)} position={at}>
            <mesh
              geometry={DISC} material={on ? barMat.hot : shown && m.tied_best ? barMat.tied : barMat.spot} castShadow receiveShadow scale={on ? 1.2 : 1}
              onPointerOver={(e) => { e.stopPropagation(); set({ hoverMove: m.move_number }); document.body.style.cursor = "pointer"; }}
              onPointerOut={() => { set({ hoverMove: null }); document.body.style.cursor = ""; }}
              onClick={(e) => { e.stopPropagation(); if (e.delta < 5) set(shown ? { focusMove: m.move_number } : { guess: { ...useStore.getState().guess, [pos.id]: m.move_number } }); }}
            />
            {shown && <Grow h={barH(m, pos.best_win_prob)} mat={on ? barMat.hot : m.tied_best ? barMat.tied : barMat.rest} />}
          </group>
        );
      })}
      {active && <Ghost geometry={pos.geometry} move={active} seat={pos.active_color} />}
      {labels.map((l) => <Pin key={l.at.join()} at={[l.at[0], l.at[1] + l.h + 1.6, l.at[2]]}>{l.names.join(", ")}</Pin>)}
    </group>
  );
}
const barH = (m: Move, best: number) => 0.3 + (m.win_prob / Math.max(best, 0.01)) * 6;
function Grow({ h, mat }: { h: number; mat: THREE.Material }) {
  const ref = useRef<THREE.Mesh>(null!);
  useFrame((_, dt) => { const m = ref.current; m.scale.y += (h - m.scale.y) * Math.min(1, dt * 5); });
  return <mesh ref={ref} geometry={BAR} material={mat} scale-y={0.01} castShadow receiveShadow />;
}
function Ghost({ geometry, move, seat }: { geometry: Geometry; move: Move; seat: Seat }) {
  const at = targetPos(geometry, move);
  if (!at || move.target.kind === "other") return null;
  if (move.target.kind === "hex") return <mesh geometry={robberGeo} material={ghostMat} position={[at[0] + 2.9, 0.4, at[2] - 0.6]} />;
  if (move.target.kind === "edge") return <mesh geometry={roadGeo(seat)} material={ghostMat} position={[at[0], 0.1, at[2]]} rotation-y={edgePose(geometry, move.target.edge).a} />;
  return <mesh geometry={move.action_type === "BUILD_CITY" ? cityGeo(seat) : settlementGeo(seat)} material={ghostMat} position={[at[0], 0.25, at[2]]} rotation-y={nodeSpin(move.target.node)} scale={1.14} />;
}

/** Speech over a seat's newest building, so negotiations happen on the board. */
export function TableTalk() {
  const g = useStore((s) => s.data!.games[s.gameIdx]);
  const step = g.steps[useStore((s) => s.stepIdx)];
  if (!step.talk?.length) return null;
  return step.talk.slice(0, 3).map((t) => {
    const homes = step.state.buildings.filter((b) => b.color === t.speaker);
    if (!homes.length) return null;
    // Outermost home: keeps bubbles off the middle of the board.
    const far = homes.map((h) => xz(g.geometry.nodes[h.node])).sort((a, b) => Math.hypot(...b) - Math.hypot(...a))[0];
    return <Pin key={t.speaker} at={[far[0], 6, far[1]]} className="bubble" style={{ borderColor: `var(--seat-${t.speaker.toLowerCase()})` }}><b>{cap(t.speaker)}</b> {t.msg.length > 110 ? `${t.msg.slice(0, 106).trimEnd()}...` : t.msg}</Pin>;
  });
}
export { variantOf };
