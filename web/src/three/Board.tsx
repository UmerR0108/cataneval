import { Billboard } from "@react-three/drei";
import { useFrame, type ThreeEvent } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { BoardState, Coord, Geometry, Move, Tile } from "@/lib/data";
import { cap } from "@/lib/data";
import { STOP_NAMES, STOPS, goToSection, live, touch, useStore } from "@/lib/store";
import { clay, decoMat, ghostMat, pieceMat, terrainMat, time } from "./materials";
import { Pin } from "./pins";
import { boatGeo, cityGeo, roadGeo, robberGeo, settlementGeo, type Seat } from "./pieces";
import { R, S, TOKEN_Z, heightAt, rng, sheepGeo, slab, smooth, tileGeometry, type Terrain } from "./terrain";

const slabMat = clay({ vertexColors: false, color: "#a98a5d" }, 0.4);
const variantOf = (t: Tile) => (t.id * 7 + (t.number ?? 0)) % 3;
export const xz = (p: [number, number]): [number, number] => [p[0] * S, p[1] * S];
const TOKEN = new THREE.CylinderGeometry(1.72, 1.82, 0.26, 40);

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
const tokenSide = new THREE.MeshStandardMaterial({ color: "#d3bd8d", roughness: 0.8 });

function Token({ tile, lit }: { tile: Tile; lit: boolean }) {
  const ref = useRef<THREE.Mesh>(null!);
  const mats = useMemo(() => [tokenSide, new THREE.MeshStandardMaterial({ map: numberTexture(tile.number!), roughness: 0.75 }), tokenSide], [tile.number]);
  useFrame(({ camera }, dt) => {
    const m = ref.current, y = lit ? 1.5 + Math.sin(time.value * 3) * 0.12 : 0.16;
    m.position.y += (y - m.position.y) * Math.min(1, dt * 8);
    m.getWorldPosition(v0);
    // Numbers turn to stay readable as the board spins.
    // The extra quarter turn lines up the cylinder cap's texture.
    const dx = camera.position.x - v0.x, dz = camera.position.z - v0.z;
    m.rotation.y = Math.PI / 2 + (Math.hypot(dx, dz) < 4 ? 0 : Math.atan2(dx, dz));
  });
  return <mesh ref={ref} geometry={TOKEN} material={mats} position={[0, 0.16, TOKEN_Z]} castShadow receiveShadow />;
}
const v0 = new THREE.Vector3();

const flockGeo = sheepGeo();
function Flock({ res, variant, story }: { res: Terrain; variant: number; story: boolean }) {
  const ref = useRef<THREE.InstancedMesh>(null!);
  const still = useStore((s) => s.still);
  const herd = useMemo(() => {
    const r = rng(variant + 77), homes = story ? [[-5.4, 5], [5.6, 4.6], [-3.4, -6.8], [4, -7.2], [0.4, -7.4]] : [[-3.8, 0.4], [0.6, -2], [4.2, 1.2], [-1.2, -5], [4.4, -4.4], [-5, -3.6]];
    return homes.map(([x, z]) => ({ x, z, r: story ? 0.6 : 1.1 + r() * 0.5, w: (0.1 + r() * 0.1) * (r() > 0.5 ? 1 : -1), a: r() * 6.28, s: 0.72 + r() * 0.2 }));
  }, [variant, story]);
  const o = useMemo(() => new THREE.Object3D(), []);
  useFrame(() => {
    const t = still ? 0 : time.value;
    herd.forEach((h, i) => {
      // Walk, then stop to graze: the phase eases to a halt twice per loop.
      const ph = h.a + h.w * t * 2, a = ph + 0.5 * Math.sin(ph * 2), moving = 1 + Math.cos(ph * 2);
      const x = h.x + Math.cos(a) * h.r, z = h.z + Math.sin(a) * h.r * 0.8;
      o.position.set(x, heightAt(res, variant, story, x, z) + Math.abs(Math.sin(t * 5 + i)) * 0.05 * moving, z);
      o.rotation.set(moving < 0.35 ? 0.16 : 0, Math.atan2(-Math.sin(a) * h.w, Math.cos(a) * 0.8 * h.w), Math.sin(t * 5 + i) * 0.03 * moving);
      o.scale.setScalar(h.s);
      o.updateMatrix();
      ref.current.setMatrixAt(i, o.matrix);
    });
    ref.current.instanceMatrix.needsUpdate = true;
  });
  return <instancedMesh ref={ref} args={[flockGeo, decoMat, herd.length]} castShadow receiveShadow frustumCulled={false} />;
}

const sailMat = new THREE.MeshStandardMaterial({ color: "#efe6d2", roughness: 0.9, side: THREE.DoubleSide });
const timberMat = new THREE.MeshStandardMaterial({ color: "#7c5c3d", roughness: 0.9 });
const BOX = new THREE.BoxGeometry(1, 1, 1);
function Windmill({ variant }: { variant: number }) {
  const ref = useRef<THREE.Group>(null!);
  const [x, z] = variant === 1 ? [-4.6, -3.6] : [4.6, -2.6];
  const y = heightAt("WHEAT", variant, false, x, z);
  useFrame(() => { ref.current.rotation.z = time.value * 0.55; });
  return (
    <group position={[x, y, z]} rotation-y={variant * 0.5 - 0.3}>
      <mesh position-y={1.6} castShadow receiveShadow><cylinderGeometry args={[0.62, 1.05, 3.2, 10]} /><meshStandardMaterial color="#ebe3d1" roughness={0.9} /></mesh>
      <mesh position-y={3.6} castShadow><coneGeometry args={[0.8, 0.95, 10]} /><meshStandardMaterial color="#7a4a38" roughness={0.8} /></mesh>
      <mesh position={[0, 0.5, 0.95]}><boxGeometry args={[0.5, 1, 0.2]} /><meshStandardMaterial color="#54402f" /></mesh>
      <group ref={ref} position={[0, 3.05, 0.95]}>
        {[0, 1, 2, 3].map((i) => (
          <group key={i} rotation-z={(i * Math.PI) / 2}>
            <mesh geometry={BOX} material={timberMat} position={[0, 1.1, 0]} scale={[0.08, 2.2, 0.06]} castShadow />
            <mesh geometry={BOX} material={sailMat} position={[0.22, 1.3, 0]} scale={[0.42, 1.6, 0.03]} castShadow />
          </group>
        ))}
      </group>
    </group>
  );
}

function TileView({ tile, story, lit, order }: { tile: Tile; story: boolean; lit: boolean; order: number }) {
  const ref = useRef<THREE.Group>(null!);
  const variant = variantOf(tile), res = tile.resource;
  const geo = tileGeometry(res, variant, story);
  const [x, z] = xz([tile.cx, tile.cy]);
  const still = useStore((s) => s.still);
  const born = useRef(-1);
  const [hover, setHover] = useState(false);
  const tour = useStore((s) => s.mode === "leaderboard" && s.section >= 8);
  useFrame(() => {
    if (born.current < 0) born.current = time.value;
    const t = still ? 1 : smooth(0, 0.7, time.value - born.current - order * 0.035);
    ref.current.position.y = (1 - t) * -7 + (hover && tour ? 0.35 : 0);
  });
  const stop = STOPS.indexOf(res as (typeof STOPS)[number]);
  const on = tour ? {
    onPointerOver: (e: ThreeEvent<PointerEvent>) => { e.stopPropagation(); setHover(true); touch(); },
    onPointerOut: () => { setHover(false); touch(); },
    onClick: (e: ThreeEvent<MouseEvent>) => { e.stopPropagation(); if (e.delta < 5) goToSection(stop + 2); },
  } : {};
  return (
    <group ref={ref} position={[x, -7, z]}>
      <mesh geometry={slab} material={slabMat} receiveShadow />
      <mesh geometry={geo.ground} material={terrainMat} castShadow receiveShadow {...on} />
      <mesh geometry={geo.deco} material={decoMat} castShadow receiveShadow />
      {tile.number != null && <Token tile={tile} lit={lit} />}
      {res === "SHEEP" && <Flock res={res} variant={variant} story={story} />}
      {res === "WHEAT" && !story && <Windmill variant={variant} />}
      {hover && tour && <Pin at={[0, 5, 0]}>{STOP_NAMES[stop]}: see what it explains</Pin>}
    </group>
  );
}

function PortView({ port, geometry, i }: { port: Geometry["ports"][number]; geometry: Geometry; i: number }) {
  const [px, pz] = xz([port.x, port.y]);
  const k = 1.13, bx = px * k, bz = pz * k;
  const boat = useRef<THREE.Group>(null!);
  useFrame(() => {
    boat.current.position.y = -1.55 + Math.sin(time.value * 0.9 + i) * 0.1;
    boat.current.rotation.z = Math.sin(time.value * 0.7 + i * 2) * 0.04;
  });
  return (
    <group>
      {port.nodes.map((n) => {
        const [nx, nz] = xz(geometry.nodes[n]);
        const dx = px - nx, dz = pz - nz, len = Math.hypot(dx, dz), l = Math.max(3, len - 1);
        return (
          <group key={n} position={[nx + (dx / len) * (l / 2 + 0.6), -0.42, nz + (dz / len) * (l / 2 + 0.6)]} rotation-y={Math.atan2(dx, dz)}>
            {Array.from({ length: Math.round(l / 0.42) }, (_, j, c = Math.round(l / 0.42)) => (
              <mesh key={j} geometry={BOX} material={timberMat} position={[0, 0, (j / (c - 1) - 0.5) * l]} scale={[0.95, 0.12, 0.33]} castShadow receiveShadow />
            ))}
            {[-0.4, 0.4].flatMap((sx) => [-0.45, 0, 0.45].map((sz) => <mesh key={`${sx}${sz}`} geometry={BOX} material={timberMat} position={[sx, -0.55, sz * l]} scale={[0.16, 1.7, 0.16]} castShadow />))}
          </group>
        );
      })}
      <group ref={boat} position={[bx, -1.5, bz]} rotation-y={i * 1.1 + 0.4}>
        <mesh geometry={boatGeo} material={decoMat} castShadow />
      </group>
      <Billboard position={[px, 2.5, pz]}>
        <mesh material={portMaterial(port.ratio, port.resource)}><planeGeometry args={[3.5, 1.75]} /></mesh>
      </Billboard>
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
        <TileView key={t.id} tile={t} order={i} story={story?.has(t.id) ?? false} lit={roll === t.number && roll != null && state?.robber.join() !== t.coord.join()} />
      ))}
      {geometry.ports.map((p, i) => <PortView key={i} i={i} port={p} geometry={geometry} />)}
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
export { variantOf, tileAt, live, R };
