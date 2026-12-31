/** The exhibits: each terrain explains one part of the benchmark with things that belong there. */
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { PHASES, RES, RES_HEX, agent, pct, type Data } from "@/lib/data";
import { HOLD, live, useStore } from "@/lib/store";
import { decoMat, pieceMat, time } from "./materials";
import { SEAT_HEX, robberGeo } from "./pieces";
import { Pin } from "./pins";
import { Bag, clamp, logGeo, nugget, rng, sheepGeo, smooth, stalkGeo } from "./terrain";

/** Progress through stop `i`: starts just before the camera settles, finishes before it leaves. */
const progress = (i: number) => clamp((live.u - (i + 2) + 0.16) / (HOLD * 0.8 + 0.16));
const Y = 0.12;

interface Item { p: [number, number, number]; r?: [number, number, number]; s: [number, number, number]; c: string }
/** Instances that arrive one after another as the visitor scrolls. */
function Build({ items, geo, stop, drop = 2.5, overlap = 0.12, mode = "drop", mat = pieceMat }: { items: Item[]; geo: THREE.BufferGeometry; stop: number; drop?: number; overlap?: number; mode?: "drop" | "grow"; mat?: THREE.Material }) {
  const ref = useRef<THREE.InstancedMesh>(null!), last = useRef(-1);
  const o = useMemo(() => new THREE.Object3D(), []);
  useFrame(() => {
    const still = useStore.getState().still, g = still ? 1 : progress(stop);
    if (g === last.current) return;
    const first = last.current < 0, n = items.length;
    last.current = g;
    items.forEach((it, i) => {
      const t = smooth(0, 1, clamp((g * (1 + overlap) - i / n) / overlap));
      o.position.set(...it.p);
      if (mode === "drop") o.position.y += (1 - t) * drop;
      o.rotation.set(...(it.r ?? [0, 0, 0]));
      const k = mode === "drop" ? Math.min(1, t * 3) : 1;
      o.scale.set(it.s[0] * k, it.s[1] * (mode === "grow" ? Math.max(0.001, t) : k), it.s[2] * k);
      o.updateMatrix();
      ref.current.setMatrixAt(i, o.matrix);
      if (first) ref.current.setColorAt(i, col.set(it.c));
    });
    ref.current.instanceMatrix.needsUpdate = true;
    if (first) ref.current.instanceColor!.needsUpdate = true;
  });
  return <instancedMesh ref={ref} args={[geo, mat, items.length]} castShadow receiveShadow frustumCulled={false} />;
}
const col = new THREE.Color();
const whiteBox = new Bag().add(new THREE.BoxGeometry(1, 1, 1), {}, "#ffffff").build();
const whiteRock = new Bag().add(nugget, {}, "#ffffff").build();
const logs = logGeo(), stalks = stalkGeo();

function Label({ at, stop, from = 0, children, className = "" }: { at: [number, number, number]; stop: number; from?: number; children: React.ReactNode; className?: string }) {
  const active = useStore((s) => s.section === stop + 2);
  const ref = useRef<HTMLDivElement>(null);
  useFrame(() => {
    if (!ref.current) return;
    const g = useStore.getState().still ? 1 : progress(stop), out = 1 - smooth(HOLD + 0.02, HOLD + 0.14, live.u - stop - 2);
    ref.current.style.opacity = String(smooth(from, from + 0.08, g) * out);
  });
  if (!active) return null;
  return <Pin at={at} className=""><div ref={ref} className={`tag ${className}`} style={{ opacity: 0 }}>{children}</div></Pin>;
}

/** 300 logs, one per exam position, stacked by the kind of decision. */
function Logs({ data }: { data: Data }) {
  const { items, stacks } = useMemo(() => {
    const items: Item[] = [], r = rng(5), rad = 0.118, cols = 8, gap = 2.4;
    const phases = Object.entries(data.lb.exam_metadata.phase_counts).sort((a, b) => b[1] - a[1]);
    const stacks = phases.map(([phase, n], k) => {
      const cx = (k - (phases.length - 1) / 2) * gap;
      for (let i = 0; i < n; i++) {
        const row = Math.floor(i / cols), odd = row % 2;
        const rowLen = Math.min(cols, n - row * cols);
        const off = rowLen < cols ? (cols - rowLen) / 2 : 0;
        items.push({ p: [cx + ((i % cols) + off - (cols - 1) / 2 + (odd ? 0.12 : -0.12)) * rad * 2.02, Y + rad + row * rad * 1.86, -2.6 + r() * 0.14], s: [rad, rad, 2.3 + r() * 0.12], c: r() > 0.5 ? "#ffffff" : "#e9dccb" });
      }
      return { phase, n, x: cx, top: Y + Math.ceil(n / cols) * rad * 1.86 };
    });
    return { items, stacks };
  }, [data]);
  return (
    <group>
      <Build items={items} geo={logs} stop={0} overlap={0.08} drop={3} />
      {stacks.map((s, i) => <Label key={s.phase} stop={0} from={0.3 + i * 0.12} at={[s.x, s.top + 0.75, -2.6]} className="tag-stack"><b>{s.n}</b>{PHASES[s.phase]}</Label>)}
    </group>
  );
}

/** One real position with three legal roads: a wall of 128 bricks per move, red for each playout won. */
function Walls({ data }: { data: Data }) {
  const { items, walls, pos } = useMemo(() => {
    const pos = data.positions.find((p) => p.moves.length === 3 && p.phase === "initial_road")!;
    const N = data.lb.exam_metadata.final_playouts_per_move, cols = 8, bw = 0.5, bh = 0.205;
    const items: (Item & { k: number })[] = [], r = rng(8);
    const walls = [...pos.moves].sort((a, b) => a.rank - b.rank).map((m, w) => {
      const cx = (w - 1) * 4.95, wins = Math.round(m.win_prob * N);
      for (let i = 0; i < N; i++) {
        const row = Math.floor(i / cols), won = i < wins;
        items.push({ k: i * 3 + w, p: [cx + ((i % cols) - (cols - 1) / 2 + (row % 2 ? 0.22 : -0.22)) * bw, Y + bh / 2 + row * bh, -2.2 + (r() - 0.5) * 0.05], s: [bw * 0.94, bh * 0.9, 0.72], c: won ? ["#a8452c", "#b34e33", "#9c3f29"][Math.floor(r() * 3)] : ["#ddd0ba", "#e5dac7", "#d5c6ad"][Math.floor(r() * 3)] });
      }
      return { x: cx, wins, m };
    });
    return { items: items.sort((a, b) => a.k - b.k), walls, pos };
  }, [data]);
  return (
    <group userData={{ id: pos.id }}>
      <Build items={items} geo={whiteBox} stop={1} overlap={0.05} />
      {walls.map((w, i) => <Label key={i} stop={1} from={0.86} at={[w.x, 4.35, -2.2]} className="tag-stack"><b>{pct(w.m.win_prob, false, 0)}</b>{w.wins} of 128 won</Label>)}
    </group>
  );
}

const WHEAT = ["gemini:gemini-3.8-flash", "claude-code:claude-opus-5", "value_fn(base)", "ollama:gemma4:12b (effort=none)", "ollama:qwen3:8b (effort=none)", "random(seed=0)"];
/** Wheat plots whose height is each player's gain over random. */
function Plots({ data }: { data: Data }) {
  const { items, plots } = useMemo(() => {
    const items: Item[] = [], r = rng(12);
    const plots = WHEAT.map((id, k) => {
      const gain = data.lb.leaderboard.find((x) => x.agent === id)!.mean_gain_over_random * 100, h = Math.max(0.06, gain * 0.46), x = (k - 2.5) * 2.4;
      for (let i = 0; i < 150; i++) items.push({ p: [x + ((i % 15) / 14 - 0.5) * 1.65 + r() * 0.08, Y, -2.2 + (Math.floor(i / 15) / 9 - 0.5) * 1.7 + r() * 0.08], r: [(r() - 0.5) * 0.1, r() * 3, (r() - 0.5) * 0.1], s: [1.7, h * (0.95 + r() * 0.07), 1.7], c: "#ffffff" });
      return { x, h, gain, id };
    });
    return { items, plots };
  }, [data]);
  return (
    <group>
      {plots.map((p) => <mesh key={p.id} geometry={whiteBox} material={soil} position={[p.x, Y, -2.2]} scale={[2, 0.2, 2.1]} receiveShadow castShadow />)}
      <Build items={items} geo={stalks} stop={2} mode="grow" overlap={0.5} mat={decoMat} />
      {plots.map((p, i) => <Label key={p.id} stop={2} from={0.2 + i * 0.11} at={[p.x, p.h + 1, -2.2]} className="tag-stack"><b>+{p.gain.toFixed(1)}</b>{agent(p.id).short}</Label>)}
    </group>
  );
}
const soil = new THREE.MeshStandardMaterial({ color: "#6f4f33", roughness: 1 });
const steel = new THREE.MeshStandardMaterial({ color: "#6e7174", roughness: 0.45, metalness: 0.5 });
const tie = new THREE.MeshStandardMaterial({ color: "#6b4c33", roughness: 0.95 });

/** Mine tracks as number lines. Ore covers the 95% interval; if it reaches the gate at zero, the gap isn't proven. */
function Tracks({ data }: { data: Data }) {
  const X = (d: number) => -4.1 + d * 100 * 1.65;
  const { rows, items } = useMemo(() => {
    const r = rng(21), items: Item[] = [];
    const rows = data.lb.comparisons.slice(0, 5).filter((c) => c.b !== "random(seed=0)" && !(c.a.startsWith("claude") && c.b.startsWith("value"))).map((c, k) => {
      const z = -4.5 + k * 1.75, [lo, hi] = c.ci95;
      for (let i = 0; i < 90; i++) {
        const t = i / 89, bell = Math.exp(-((t - 0.5) ** 2) * 9), layer = r() * bell;
        const s = 0.13 + r() * 0.1;
        items.push({ p: [X(lo + (hi - lo) * t), Y + 0.3 + layer * 0.62, z + (r() - 0.5) * 0.75 * (1 - layer * 0.6)], r: [r() * 6, r() * 6, 0], s: [s, s, s], c: c.significant ? ["#54809c", "#638fa9", "#466f8a"][i % 3] : ["#8d8f8d", "#a2a39f", "#7b7e7e"][i % 3] });
      }
      return { ...c, z };
    });
    return { rows, items };
  }, [data]);
  return (
    <group>
      {rows.map((c) => (
        <group key={c.a + c.b} position={[0, Y, c.z]}>
          {[-0.36, 0.36].map((z) => <mesh key={z} geometry={whiteBox} material={steel} position={[0.3, 0.2, z]} scale={[12.6, 0.09, 0.08]} castShadow />)}
          {Array.from({ length: 21 }, (_, i) => <mesh key={i} geometry={whiteBox} material={tie} position={[-5.8 + i * 0.61, 0.08, 0]} scale={[0.2, 0.12, 1.2]} castShadow receiveShadow />)}
        </group>
      ))}
      {/* The gate at zero. */}
      {rows.map((c) => <mesh key={c.z} geometry={whiteBox} material={gate} position={[X(0), 0.95, c.z - 0.86]} scale={[0.16, 1.75, 0.16]} castShadow />)}
      <mesh geometry={whiteBox} material={gate} position={[X(0), 0.95, 1.6]} scale={[0.16, 1.75, 0.16]} castShadow />
      <mesh geometry={whiteBox} material={gate} position={[X(0), 1.72, -1.9]} scale={[0.12, 0.16, 7.1]} castShadow />
      <Build items={items} geo={whiteRock} stop={3} overlap={0.1} />
      <Label stop={3} from={0} at={[X(0), 2.4, -5.2]}>No difference</Label>
      {rows.map((c, i) => <Label key={c.z} stop={3} from={0.2 + i * 0.22} at={[4.7, 1.2, c.z]} className={c.significant ? "tag-yes" : ""}>{agent(c.a).short} vs {agent(c.b).short}: <b>{c.significant ? "real gap" : "too close to call"}</b></Label>)}
    </group>
  );
}
const gate = new THREE.MeshStandardMaterial({ color: "#a23a2d", roughness: 0.6 });

/** Four sheep around a stump, speaking lines from the first recorded game. */
const FLOCK = [["BLUE", -2.7, -1.6], ["WHITE", 2.7, -1.7], ["RED", -1.7, -4.5], ["ORANGE", 1.9, -4.4]] as const;
const bigSheep = Object.fromEntries(FLOCK.map(([c]) => [c, sheepGeo(SEAT_HEX[c])]));
function Market({ data }: { data: Data }) {
  const g = data.games[0], tr = g.trades[0];
  const lines = [
    { who: "BLUE", msg: tr.message },
    { who: tr.responses.find((r) => r.message)!.responder, msg: tr.responses.find((r) => r.message)!.message },
    { who: "BLUE", msg: g.steps[tr.end_step].talk?.[0]?.msg ?? "" },
  ].filter((l) => l.msg);
  const refs = useRef<Record<string, THREE.Group | null>>({});
  useFrame(() => {
    const t = progress(4), k = Math.min(lines.length - 1, Math.floor(t * lines.length)), still = useStore.getState().still;
    for (const [c, x, z] of FLOCK) {
      const o = refs.current[c];
      if (!o) continue;
      const talking = t > 0.04 && lines[k].who === c, w = still ? 0 : time.value, arrive = still ? 1 : smooth(0, 0.16, t);
      o.position.set(x * (1 + (1 - arrive) * 0.9), Y + (still ? 0 : Math.abs(Math.sin(w * (arrive < 1 ? 9 : 5))) * (arrive < 1 ? 0.12 : talking ? 0.14 : 0)), -3 + (z + 3) * (1 + (1 - arrive) * 0.9));
      o.rotation.set(0, Math.atan2(-x, -3 - z) + Math.sin(w * 0.7 + x) * 0.12, 0);
    }
  });
  return (
    <group>
      <mesh position={[0, Y + 0.3, -3]} castShadow receiveShadow><cylinderGeometry args={[1, 1.15, 0.7, 18]} /><meshStandardMaterial color="#9a7550" roughness={0.9} /></mesh>
      <mesh position={[0, Y + 0.66, -3]} receiveShadow><cylinderGeometry args={[0.95, 0.95, 0.04, 24]} /><meshStandardMaterial color="#dab984" roughness={0.9} /></mesh>
      {[0, 1, 2, 3, 4].map((i) => <mesh key={i} geometry={whiteBox} position={[-0.35 + (i % 3) * 0.32, Y + 0.76 + Math.floor(i / 3) * 0.17, -2.9]} scale={[0.29, 0.16, 0.5]} castShadow><meshStandardMaterial color="#a8452c" /></mesh>)}
      {FLOCK.map(([c]) => <group key={c} ref={(o) => { refs.current[c] = o; }} scale={1.55}><mesh geometry={bigSheep[c]} material={decoMat} castShadow receiveShadow /></group>)}
      {FLOCK.map(([c, x, z]) => <Label key={c} stop={4} from={0.1} at={[x, 0.1, z + 1.15]} className="tag-seat"><i style={{ background: SEAT_HEX[c] }} />{agent(g.seats.find((s) => s.color === c)!.agent).short}</Label>)}
      <Speech lines={lines} />
    </group>
  );
}
function Speech({ lines }: { lines: { who: string; msg: string }[] }) {
  const refs = useRef<(HTMLDivElement | null)[]>([]);
  const active = useStore((s) => s.section === 6);
  useFrame(() => {
    const t = useStore.getState().still ? 1 : progress(4), k = Math.min(lines.length - 1, Math.floor(t * lines.length));
    const out = 1 - smooth(HOLD + 0.02, HOLD + 0.14, live.u - 6);
    refs.current.forEach((el, i) => { if (el) el.style.opacity = String(t > 0.08 && i === k ? out : 0); });
  });
  if (!active) return null;
  return lines.map((l, i) => {
    const [, x, z] = FLOCK.find(([c]) => c === l.who)!;
    return <Pin key={i} at={[x * 0.75, 4.4, z]} className=""><div ref={(e) => { refs.current[i] = e; }} className="bubble bubble-lg" style={{ opacity: 0, borderColor: SEAT_HEX[l.who as keyof typeof SEAT_HEX] }}>{l.msg}</div></Pin>;
  });
}

function cardTexture(res: string | null) {
  const cv = document.createElement("canvas"); cv.width = 160; cv.height = 224;
  const x = cv.getContext("2d")!;
  x.fillStyle = "#f6f0e2"; x.fillRect(0, 0, 160, 224);
  x.fillStyle = res ? RES_HEX[res] : "#35586b"; x.fillRect(12, 12, 136, 200);
  if (res) {
    x.fillStyle = "#fffdf6"; x.textAlign = "center"; x.textBaseline = "middle";
    x.font = `700 40px "Besley Variable", Georgia, serif`; x.fillText(res.toLowerCase(), 80, 112);
  } else {
    x.strokeStyle = "#8fb0bf"; x.lineWidth = 4;
    for (const r of [52, 32, 12]) { x.beginPath(); for (let i = 0; i < 7; i++) x.lineTo(80 + r * Math.sin((i * Math.PI) / 3), 112 - r * Math.cos((i * Math.PI) / 3)); x.stroke(); }
  }
  const t = new THREE.CanvasTexture(cv); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8;
  return t;
}
/** Hidden hands: each playout deals the unseen cards again. */
function Cards() {
  const mats = useMemo(() => {
    const mk = (r: string | null) => new THREE.MeshStandardMaterial({ map: cardTexture(r), roughness: 0.7 });
    return { fronts: RES.map(mk), back: mk(null), edge: new THREE.MeshStandardMaterial({ color: "#efe7d4" }) };
  }, []);
  const cards = useMemo(() => {
    const r = rng(33);
    return [0, 1, 2].flatMap((h) => [0, 1, 2, 3].map((k) => ({ x: (h - 1) * 4.7 + (k - 1.5) * 1.1, y: Y + 1.05 - Math.abs(k - 1.5) * 0.09, z: -2.4 - Math.abs(h - 1) * -0.5 + k * 0.05, tilt: (1.5 - k) * 0.07, deals: [0, 1, 2, 3].map(() => Math.floor(r() * 5)), d: h * 0.03 + k * 0.02 })));
  }, []);
  const refs = useRef<(THREE.Mesh | null)[]>([]);
  useFrame(() => {
    const g = useStore.getState().still ? 0.45 : progress(5);
    cards.forEach((c, i) => {
      const m = refs.current[i];
      if (!m) return;
      // Turn up, show a deal, turn away, come back with a different one.
      const t = clamp(g * 1.12 - c.d) * 3, k = Math.min(2, Math.floor(t)), f = t - k;
      const face = smooth(0.12, 0.36, f) * (k === 2 ? 1 : 1 - smooth(0.76, 0.98, f));
      m.rotation.set(-0.12, Math.PI * (1 - face), c.tilt * (face * 2 - 1));
      const front = mats.fronts[c.deals[k]];
      if ((m.material as THREE.Material[])[4] !== front) m.material = [mats.edge, mats.edge, mats.edge, mats.edge, front, mats.back];
    });
  });
  return (
    <group>
      {cards.map((c, i) => <mesh key={i} ref={(o) => { refs.current[i] = o; }} position={[c.x, c.y, c.z]} castShadow receiveShadow material={[mats.edge, mats.edge, mats.edge, mats.edge, mats.fronts[0], mats.back]}><boxGeometry args={[1.12, 1.57, 0.035]} /></mesh>)}
      <mesh geometry={robberGeo} material={pieceMat} position={[0, Y, 0.4]} scale={0.92} castShadow receiveShadow />
      {["Opponent 1", "Opponent 2", "Opponent 3"].map((n, i) => <Label key={n} stop={5} from={0.05} at={[(i - 1) * 4.7, 2.6, -2.4]}>{n}</Label>)}
    </group>
  );
}

export function Demo({ stop, data }: { stop: number; data: Data }) {
  return [<Logs data={data} />, <Walls data={data} />, <Plots data={data} />, <Tracks data={data} />, <Market data={data} />, <Cards />][stop];
}
