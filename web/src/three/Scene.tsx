import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { Data, Geometry } from "@/lib/data";
import { EXPLORE, TERRAINS, goTo, live, touch, useStore } from "@/lib/store";
import { buildTiles, loadClouds, loadSurfaces, nextFrame } from "./assets";
import { BoardView, MoveSpots, TableTalk, variantOf, xz } from "./Board";
import { Demo } from "./demos";
import { cloudMaterial, cloudUniforms, groundMat, time, waterMaterial } from "./materials";
import { Pipeline, beat, look, median, quality } from "./post";
import { Rig } from "./Rig";
import { TEX, clamp, coast, fbm, rng, smooth, type Terrain } from "./terrain";

const SKY = "#a3c9e2";
const small = () => innerWidth < 900;

/** One tile per terrain for the tour, spread out and never tucked behind a mountain. */
function tourTiles(g: Geometry) {
  const picked: number[] = [];
  for (const res of TERRAINS) {
    let best = -1, score = -1e9;
    for (const t of g.tiles.filter((x) => x.resource === res)) {
      const front = g.tiles.filter((o) => o.cy > t.cy && Math.hypot(o.cx - t.cx, o.cy - t.cy) < 95);
      const near = Math.min(...picked.map((id) => Math.hypot(g.tiles[id].cx - t.cx, g.tiles[id].cy - t.cy)), 260);
      const s = near - front.filter((f) => f.resource === "ORE").length * 160;
      if (s > score) (score = s), (best = t.id);
    }
    picked.push(best);
  }
  return picked;
}
/** Recorded boards differ, so tour the one whose stops have the clearest views. */
function tourBoard(d: Data) {
  const blocked = (g: Geometry) => tourTiles(g).reduce((n, id) => {
    const t = g.tiles[id];
    return n + g.tiles.filter((o) => o.resource === "ORE" && o.cy > t.cy && Math.hypot(o.cx - t.cx, o.cy - t.cy) < 95).length * 100 + (t.cy > 100 ? 0 : 1);
  }, 0);
  return [...d.games, ...d.positions].map((x) => x.geometry).reduce((a, b) => (blocked(b) < blocked(a) ? b : a));
}

const EXTENT = 176, SEA = -1.25;
/** The sandy island, its sea floor, and a map of how deep the water is everywhere. */
function useIsland(g: Geometry) {
  return useMemo(() => {
    const centers = g.tiles.map((t) => xz([t.cx, t.cy]));
    const bed = (x: number, z: number) => {
      const c = coast(centers, x, z), d = c + (fbm(x * 0.16 + 40, z * 0.16 + 40) - 0.5) * 4.6 * smooth(-1, 2, c);
      return (d < 0.8 ? -0.26 : -0.26 - Math.pow(d - 0.8, 1.25) * 0.21) + (fbm(x * 0.9, z * 0.9, 3) - 0.5) * 0.16 * smooth(0, 1.5, c);
    };
    const n = 180, geo = new THREE.PlaneGeometry(126, 126, n, n).rotateX(-Math.PI / 2);
    const P = geo.attributes.position, col = new Float32Array(P.count * 3), lay = new Float32Array(P.count * 4), c = new THREE.Color(), w = new THREE.Color();
    for (let i = 0; i < P.count; i++) {
      const x = P.getX(i), z = P.getZ(i), y = bed(x, z);
      P.setY(i, y);
      c.set("#d9c497").lerp(w.set("#ecdcb6"), fbm(x * 0.5, z * 0.5));
      // Sand darkens where waves reach it.
      c.lerp(w.set("#a88c5f"), smooth(-0.72, -1.15, y) * 0.9);
      c.toArray(col, i * 3);
      lay[i * 4] = TEX.sand;
      lay[i * 4 + 2] = 0.24 * smooth(0.6, 0.8, fbm(x * 0.35 + 5, z * 0.35, 3)) * smooth(1, -1, coast(centers, x, z));
    }
    geo.computeVertexNormals();
    geo.setAttribute("color", new THREE.BufferAttribute(col, 3));
    geo.setAttribute("lay", new THREE.BufferAttribute(lay, 4));
    const m = 256, px = new Uint16Array(m * m);
    for (let j = 0; j < m; j++) for (let i = 0; i < m; i++) px[j * m + i] = THREE.DataUtils.toHalfFloat(SEA - bed(((i + 0.5) / m - 0.5) * EXTENT, ((j + 0.5) / m - 0.5) * EXTENT));
    const tex = new THREE.DataTexture(px, m, m, THREE.RedFormat, THREE.HalfFloatType);
    tex.magFilter = tex.minFilter = THREE.LinearFilter;
    tex.needsUpdate = true;
    return { geo, water: waterMaterial(tex, EXTENT) };
  }, [g]);
}

function Clouds() {
  const mat = useMemo(cloudMaterial, []);
  const geo = useMemo(() => {
    const r = rng(11), list: { p: number[]; w: number; cell: number; order: number; shade: number }[] = [];
    const put = (x: number, y: number, z: number, w: number, shade = 1) => list.push({ p: [x, y, z], w, cell: list.length % 5, order: clamp(Math.hypot(x, z - 40) / 220), shade });
    // A floor of cloud hides the sea; taller banks at the sides frame the headline.
    for (let i = 0; i < 46; i++) { const row = i / 46; put((r() - 0.5) * (200 + row * 300), 119 + r() * 10, 130 - row * 370 + r() * 20, 84 + r() * 50, 0.93 + r() * 0.08); }
    for (const [x, y, z, w] of [[-118, 146, -30, 92], [-84, 134, 30, 70], [124, 148, -60, 104], [92, 135, 24, 74], [-170, 152, -130, 130], [180, 156, -150, 130], [20, 134, -190, 150], [-46, 128, 88, 46], [56, 127, 96, 50]]) put(x, y, z, w);
    list.sort((a, b) => a.p[2] - b.p[2]);
    const g = new THREE.InstancedBufferGeometry(), q = new THREE.PlaneGeometry(1, 1);
    g.index = q.index; g.attributes = { ...q.attributes }; g.instanceCount = list.length;
    g.setAttribute("aPuff", new THREE.InstancedBufferAttribute(new Float32Array(list.flatMap((p) => [...p.p, p.w])), 4));
    g.setAttribute("aMeta", new THREE.InstancedBufferAttribute(new Float32Array(list.flatMap((p) => [p.cell, r(), p.order, p.shade])), 4));
    return g;
  }, []);
  const ref = useRef<THREE.Mesh>(null!);
  useFrame((_, dt) => {
    const show = cloudUniforms.uShow;
    if (cloudUniforms.uMap.value) show.value = Math.min(1, show.value + Math.min(dt, 0.05) * 1.4);
    ref.current.visible = cloudUniforms.uPart.value < 1 && show.value > 0;
  });
  return <mesh ref={ref} geometry={geo} material={mat} frustumCulled={false} renderOrder={10} />;
}

function Sun() {
  const size = small() ? 2048 : 4096;
  return (
    <directionalLight position={[-62, 80, 46]} intensity={3.15} color="#fff0da" castShadow shadow-mapSize={[size, size]} shadow-bias={-0.0005} shadow-normalBias={0.05} shadow-radius={1.6}>
      <orthographicCamera attach="shadow-camera" args={[-58, 58, 58, -58, 10, 200]} />
    </directionalLight>
  );
}

/** Draws every frame while anything moves, and stops when the page has been left alone. */
function Pacer() {
  const { advance, gl } = useThree();
  useEffect(() => {
    gl.shadowMap.autoUpdate = false;
    let raf = 0, n = 0, alive = true, last = 0;
    const gaps: number[] = [];
    const loop = (t: number) => {
      if (!alive) return;
      // Learn the display's refresh rate while the opening sky is up; later, watch how moves are running.
      if (last && !useStore.getState().ready) { gaps.push(t - last); if (gaps.length > 120) gaps.shift(); if (gaps.length > 20) beat.refresh = Math.max(6.9, Math.min(17, median(gaps))); }
      else if (last && live.busy && beat.recent.length < 600) beat.recent.push(t - last);
      last = t;
      raf = requestAnimationFrame(loop);
      if (document.hidden) return;
      const idle = performance.now() - live.lastInput, s = useStore.getState();
      n++;
      if (idle < 20000 || !s.ready || s.playing || (!s.still && idle < 75000 && n % 2 === 0)) { gl.shadowMap.needsUpdate = s.ready; advance(t / 1000); }
    };
    touch();
    raf = requestAnimationFrame(loop);
    return () => { alive = false; cancelAnimationFrame(raf); };
  }, [advance, gl]);
  useFrame((_, dt) => { const s = useStore.getState(); if (!s.still || performance.now() - live.lastInput < 2500) time.value += Math.min(dt, 1 / 20); }, -3);
  return null;
}

const pipes = new WeakMap<THREE.WebGLRenderer, Pipeline>();
const pipe = (gl: THREE.WebGLRenderer) => { let p = pipes.get(gl); if (!p) pipes.set(gl, (p = new Pipeline(gl))); return p; };
function Render() {
  useFrame(({ gl, scene, camera }) => { if (!warming) pipe(gl).render(scene, camera as THREE.PerspectiveCamera); }, 1);
  return null;
}
let warming = false;

/** Everything slow happens here, behind the opening sky: textures, geometry, shaders, and a speed test that sets the quality. */
function useWarmup(home: Geometry, tour: Set<number>) {
  const { gl, scene, camera } = useThree();
  const [built, setBuilt] = useState(false);
  useEffect(() => {
    let alive = true;
    (async () => {
      const tiles = buildTiles(home.tiles.map((t) => [t.resource, variantOf(t), tour.has(t.id)]));
      await loadClouds(gl);
      await Promise.all([loadSurfaces(gl, scene, small() ? 512 : 1024), tiles]);
      if (!alive) return;
      // Exhibits are hidden until visited, so show them all while warming up.
      live.shown.fill(1);
      setBuilt(true);
      for (let i = 0; i < 4; i++) await nextFrame();
      if (!alive) return;
      const cam = camera.clone() as THREE.PerspectiveCamera;
      cam.clearViewOffset();
      await gl.compileAsync(scene, cam);
      const p = pipe(gl), shot = (to: [number, number, number], at: [number, number, number]) => {
        cam.position.set(...to); cam.lookAt(...at); cam.updateMatrixWorld();
        warming = true; gl.shadowMap.needsUpdate = true; cloudUniforms.uPart.value = 1;
        Object.assign(look, { focus: 22, ao: 1, blur: 1 });
        p.render(scene, cam, false); p.finish();
        cloudUniforms.uPart.value = 0; look.ao = look.blur = 0; warming = false;
      };
      const stop = home.tiles.find((t) => tour.has(t.id) && t.resource === "WOOD")!, [x, z] = xz([stop.cx, stop.cy]);
      const views: [[number, number, number], [number, number, number]][] = [[[0, 105, 90], [0, 0, 0]], [[x - 3, 11, z + 16], [x, 1, z]]];
      for (const t of home.tiles) if (tour.has(t.id)) { const [a, b] = xz([t.cx, t.cy]); shot([a - 3, 11, b + 16], [a, 1, b]); await nextFrame(); }
      live.shown.fill(0);
      const test = async () => { let worst = 0; for (const s of views) { let best = 1e9; shot(...s); for (let i = 0; i < 4; i++) { const t = performance.now(); shot(...s); best = Math.min(best, performance.now() - t); } worst = Math.max(worst, best); await nextFrame(); } return worst; };
      // Aim to finish inside one refresh of this display with room to spare, trading resolution before effects.
      const BUDGET = beat.refresh * 0.66;
      let ms = await test();
      if (ms > BUDGET * 1.5) { quality.samples = 2; ms = await test(); }
      for (let i = 0; i < 3 && ms > BUDGET && quality.scale > 0.6; i++) { quality.scale = Math.max(0.6, quality.scale * clamp(Math.sqrt(BUDGET / ms) * 1.02, 0.6, 0.95)); ms = await test(); }
      if (ms > 20) quality.ao = quality.blur = false;
      (window as unknown as { __live: unknown }).__live = live;
      (window as unknown as { __quality: unknown }).__quality = Object.assign(quality, { ms, refresh: beat.refresh });
      if (!alive) return;
      const { queued, cut } = useStore.getState();
      useStore.setState({ ready: true, queued: null });
      if (queued !== null) goTo(queued, cut);
      // The other boards' tiles too, so switching views doesn't stall either.
      buildTiles(TERRAINS.flatMap((res) => [0, 1, 2].map((k): [Terrain, number, boolean] => [res, k, false])));
    })().catch((e) => { console.error(e); if (alive) setBuilt(() => { throw e; }); });
    return () => { alive = false; };
  }, [gl]);
  return built;
}

function Island({ home, tour, stops, data }: { home: Geometry; tour: number[]; stops: [number, number][]; data: Data }) {
  const { geo, water } = useIsland(home);
  const mode = useStore((s) => s.mode), story = useStore((s) => s.stop < EXPLORE || s.mode === "leaderboard");
  const posIdx = useStore((s) => s.posIdx), gameIdx = useStore((s) => s.gameIdx), stepIdx = useStore((s) => s.stepIdx);
  const tourSet = useMemo(() => new Set(tour), [tour]);
  const pos = data.positions[posIdx], game = data.games[gameIdx], step = game.steps[stepIdx];
  return (
    <>
      <mesh geometry={geo} material={groundMat} receiveShadow />
      <mesh material={water} rotation-x={-Math.PI / 2} position-y={SEA} receiveShadow><circleGeometry args={[900, 64]} /></mesh>
      <group visible={story}>
        <BoardView id="tour" geometry={home} state={null} story={tourSet} />
        {tour.map((_, i) => <group key={i} position={[stops[i][0], 0, stops[i][1]]}><Demo stop={i} data={data} /></group>)}
      </group>
      {story ? null : mode === "positions" ? (
        <><BoardView key={pos.id} id={pos.id} geometry={pos.geometry} state={pos.state} /><MoveSpots key={`m${pos.id}`} /></>
      ) : (
        <><BoardView key={game.game_id} id={game.game_id} geometry={game.geometry} state={step.state} roll={step.event.type === "ROLL" ? step.roll?.number : null} /><TableTalk /></>
      )}
    </>
  );
}

function World({ data }: { data: Data }) {
  const home = useMemo(() => tourBoard(data), [data]);
  const tour = useMemo(() => tourTiles(home), [home]);
  const stops = useMemo(() => tour.map((id) => xz([home.tiles[id].cx, home.tiles[id].cy])), [tour, home]);
  const built = useWarmup(home, useMemo(() => new Set(tour), [tour]));
  return (
    <>
      <Rig stops={stops} />
      {built && <Island home={home} tour={tour} stops={stops} data={data} />}
      <Clouds />
      <Render />
    </>
  );
}

export default function Scene({ data }: { data: Data }) {
  return (
    <Canvas
      frameloop="never" flat shadows={{ type: THREE.PCFShadowMap }} dpr={[1, small() ? 1.5 : 2]}
      camera={{ fov: 35, near: 2, far: 900, position: [0, 172, 205] }}
      gl={{ antialias: false, powerPreference: "high-performance", depth: false, stencil: false }}
      onPointerMove={touch} onPointerDown={touch}
    >
      <color attach="background" args={[SKY]} />
      <fog attach="fog" args={[SKY, 260, 820]} />
      <Sun />
      <Pacer />
      <World data={data} />
    </Canvas>
  );
}
