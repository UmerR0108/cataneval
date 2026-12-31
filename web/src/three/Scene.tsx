import { OrbitControls } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import type { OrbitControls as OrbitImpl } from "three-stdlib";
import type { Data, Geometry } from "@/lib/data";
import { EXPLORE, HOLD, STOPS, live, touch, useStore } from "@/lib/store";
import { BoardView, MoveSpots, TableTalk, xz } from "./Board";
import { Demo } from "./demos";
import { clay, cloudMaterial, cloudUniforms, time, waterMaterial } from "./materials";
import { clamp, coast, fbm, rng, smooth } from "./terrain";

const SKY = "#a9cde4";
const small = () => innerWidth < 900;

/** One tile per terrain for the tour, spread out and never tucked behind a mountain. */
function tourTiles(g: Geometry) {
  const picked: number[] = [];
  for (const res of STOPS) {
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

const EXTENT = 170;
function useIsland(g: Geometry) {
  return useMemo(() => {
    const centers = g.tiles.map((t) => xz([t.cx, t.cy]));
    const n = 210, geo = new THREE.PlaneGeometry(126, 126, n, n).rotateX(-Math.PI / 2);
    const P = geo.attributes.position, col = new Float32Array(P.count * 3), c = new THREE.Color(), w = new THREE.Color();
    for (let i = 0; i < P.count; i++) {
      const x = P.getX(i), z = P.getZ(i), d = coast(centers, x, z) + (fbm(x * 0.16 + 40, z * 0.16 + 40) - 0.5) * 3.2 * smooth(-1, 2, coast(centers, x, z));
      P.setY(i, d < 0.8 ? -0.26 : -0.26 - Math.pow(d - 0.8, 1.25) * 0.24);
      c.set("#d9c497").lerp(w.set("#e6d6ae"), fbm(x * 0.5, z * 0.5));
      if (d > 2.6) c.lerp(w.set("#a88f64"), smooth(2.6, 4.2, d));
      c.toArray(col, i * 3);
    }
    geo.computeVertexNormals();
    geo.setAttribute("color", new THREE.BufferAttribute(col, 3));
    geo.setAttribute("sway", new THREE.BufferAttribute(new Float32Array(P.count), 1));
    const m = 200, px = new Uint8Array(m * m);
    for (let j = 0; j < m; j++) for (let i = 0; i < m; i++) px[j * m + i] = clamp(coast(centers, ((i + 0.5) / m - 0.5) * EXTENT, ((j + 0.5) / m - 0.5) * EXTENT) / 40) * 255;
    const tex = new THREE.DataTexture(px, m, m, THREE.RedFormat);
    tex.magFilter = tex.minFilter = THREE.LinearFilter;
    tex.unpackAlignment = 1;
    tex.needsUpdate = true;
    return { geo, water: waterMaterial(tex, EXTENT) };
  }, [g]);
}
const sandMat = clay({}, 0.3);

function Clouds() {
  const mat = useMemo(cloudMaterial, []);
  const geo = useMemo(() => {
    const r = rng(4), puffs: { p: number[]; s: number; home: number[]; shade: number; seed: number }[] = [];
    const bank = (x: number, y: number, z: number, w: number, h: number, n: number) => {
      for (let i = 0; i < n; i++) {
        const a = r() * 6.28, k = Math.sqrt(r()), up = r() * (1 - k * 0.7);
        puffs.push({ p: [x + Math.cos(a) * k * w, y + up * h, z + Math.sin(a) * k * w * 0.45], s: (0.3 + r() * 0.42) * w * (1.1 - up * 0.45), home: [x, z], shade: clamp(0.45 + up * 0.95 + r() * 0.12), seed: r() });
      }
    };
    // A floor of cloud hides the sea, with taller banks framing the headline.
    for (let i = 0; i < 26; i++) bank((r() - 0.5) * 420, 122 + r() * 9, -200 + r() * 330, 36 + r() * 18, 15, 22);
    bank(-128, 137, -60, 42, 34, 60); bank(126, 139, -90, 48, 38, 66); bank(10, 128, -170, 70, 20, 50); bank(74, 134, 60, 24, 15, 34); bank(-66, 133, 78, 22, 12, 30);
    puffs.sort((a, b) => a.p[2] - b.p[2]);
    const g = new THREE.InstancedBufferGeometry(), q = new THREE.PlaneGeometry(1, 1);
    g.index = q.index; g.attributes = { ...q.attributes }; g.instanceCount = puffs.length;
    g.setAttribute("aPuff", new THREE.InstancedBufferAttribute(new Float32Array(puffs.flatMap((p) => [...p.p, p.s])), 4));
    g.setAttribute("aMeta", new THREE.InstancedBufferAttribute(new Float32Array(puffs.flatMap((p) => [p.shade, p.seed])), 2));
    g.setAttribute("aHome", new THREE.InstancedBufferAttribute(new Float32Array(puffs.flatMap((p) => p.home)), 2));
    return g;
  }, []);
  const ref = useRef<THREE.Mesh>(null!);
  useFrame(() => {
    cloudUniforms.uPart.value = clamp((live.u - 0.3) / 0.72);
    ref.current.visible = cloudUniforms.uPart.value < 1;
  });
  return <mesh ref={ref} geometry={geo} material={mat} frustumCulled={false} renderOrder={10} />;
}

/** Soft daylight for reflections, built from flat panels instead of a downloaded HDR. */
function Daylight() {
  const { gl, scene } = useThree();
  const sun = useRef<THREE.DirectionalLight>(null!);
  useEffect(() => {
    const env = new THREE.Scene();
    const dome = new THREE.Mesh(new THREE.SphereGeometry(50, 32, 16), new THREE.ShaderMaterial({ side: THREE.BackSide, vertexShader: "varying vec3 p; void main(){p=normalize(position); gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}", fragmentShader: "varying vec3 p; void main(){ vec3 s=mix(vec3(.80,.88,.93),vec3(.30,.52,.74),smoothstep(0.,.8,p.y)); vec3 g=vec3(.34,.33,.27); vec3 c=mix(g,s,smoothstep(-.06,.06,p.y)); c+=vec3(1.,.9,.7)*6.*smoothstep(.985,1.,dot(p,normalize(vec3(-.55,.62,.4)))); gl_FragColor=vec4(c,1.); }" }));
    env.add(dome);
    const pm = new THREE.PMREMGenerator(gl), rt = pm.fromScene(env, 0.02);
    scene.environment = rt.texture;
    scene.environmentIntensity = 0.62;
    return () => { rt.dispose(); pm.dispose(); };
  }, [gl, scene]);
  const size = small() ? 2048 : 4096;
  return (
    <directionalLight ref={sun} position={[-62, 74, 46]} intensity={3.1} color="#fff0d6" castShadow shadow-mapSize={[size, size]} shadow-bias={-0.0004} shadow-normalBias={0.06}>
      <orthographicCamera attach="shadow-camera" args={[-58, 58, 58, -58, 10, 200]} />
    </directionalLight>
  );
}

type Pose = { p: THREE.Vector3; t: THREE.Vector3 };
const lerp3 = (a: THREE.Vector3, b: THREE.Vector3, k: number, o: THREE.Vector3) => o.lerpVectors(a, b, k);

function Rig({ stops }: { stops: [number, number][] }) {
  const { camera, size } = useThree();
  const ctl = useRef<OrbitImpl>(null!);
  const cur = useRef<Pose & { ox: number; oy: number; init: boolean }>({ p: new THREE.Vector3(0, 190, 200), t: new THREE.Vector3(0, 190, 60), ox: 0, oy: 0, init: false });
  const free = useStore((s) => s.section >= EXPLORE);
  const freeSince = useRef(0);
  const want = useRef<Pose>({ p: new THREE.Vector3(), t: new THREE.Vector3() });

  const poses = useMemo(() => {
    const mobile = size.width < 900, avail = (size.width - (mobile ? 0 : 450)) / size.height;
    const wide = clamp(166 / avail, 126, 330);
    const v = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z);
    const orbit = (tx: number, ty: number, tz: number, d: number, el: number, az: number): Pose => ({ t: v(tx, ty, tz), p: v(tx + Math.sin(az) * Math.cos(el) * d, ty + Math.sin(el) * d, tz + Math.cos(az) * Math.cos(el) * d) });
    const list: Pose[] = [{ p: v(0, 172, 205), t: v(0, 168, 60) }, orbit(0, 0, 2, wide, 0.86, 0.12)];
    const D = [22, 22, 22.5, 22, 20, 21], EL = [0.46, 0.4, 0.42, 0.66, 0.42, 0.46], AZ = [-0.2, 0.18, -0.14, 0.1, -0.2, 0.16];
    stops.forEach(([x, z], i) => list.push(orbit(x, 1.7, z - 1.9, clamp((mobile ? 26 : 23.5) / avail, D[i], 58), EL[i] + (mobile ? 0.06 : 0), AZ[i])));
    list.push(orbit(0, -2, 3, wide, 0.92, 0));
    return list;
  }, [size, stops]);

  useEffect(() => {
    live.controls = {
      zoom: (k) => { const c = ctl.current; if (!c) return; const d = camera.position.clone().sub(c.target); d.setLength(clamp(d.length() * k, 26, 340)); camera.position.copy(c.target).add(d); c.update(); touch(); },
      reset: () => { freeSince.current = -1; touch(); },
    };
  }, [camera]);

  useFrame((_, raw) => {
    const dt = Math.min(raw, 0.05), cam = camera as THREE.PerspectiveCamera, { still, section } = useStore.getState(), c = cur.current;
    const u = clamp(live.u, 0, EXPLORE), i = Math.min(EXPLORE - 1, Math.floor(u)), f = u - i;
    const k = still ? (f > (1 + HOLD) / 2 ? 1 : 0) : smooth(HOLD * (i === 0 ? 0.25 : 1), 1, f);
    const a = poses[i], b = poses[i + 1];
    lerp3(a.t, b.t, k, want.current.t);
    lerp3(a.p, b.p, k, want.current.p);
    if (i === 0) {
      // Tip forward above the clouds first, so the island shows through as they part.
      const q = 2 * k * (1 - k);
      want.current.p.copy(a.p).multiplyScalar((1 - k) ** 2).addScaledVector(OVER.p, q).addScaledVector(b.p, k * k);
      want.current.t.copy(a.t).multiplyScalar((1 - k) ** 2).addScaledVector(OVER.t, q).addScaledVector(b.t, k * k);
    }
    // Rise between stops, and drift a little while held so the depth reads.
    if (i >= 2 && i < 7) want.current.p.y += Math.sin(k * Math.PI) * 9;
    if (i >= 2 && !still) {
      const sway = (Math.min(f, HOLD) / HOLD - 0.5) * 0.16 * (1 - k), d = want.current.p.clone().sub(want.current.t).applyAxisAngle(UP, sway);
      want.current.p.copy(want.current.t).add(d);
    }
    const settle = still || !c.init ? 1 : 1 - Math.exp(-dt * 5.5);
    const controls = ctl.current;
    if (freeSince.current === -1) { freeSince.current = 0; c.p.copy(cam.position); c.t.copy(controls.target); }
    const arrived = section >= EXPLORE && c.p.distanceTo(poses[EXPLORE].p) < 0.6;
    if (section < EXPLORE) freeSince.current = 0;
    else if (arrived && !freeSince.current) { freeSince.current = 1; controls.target.copy(c.t); }
    if (freeSince.current > 0) {
      controls.enabled = true;
      controls.update();
      c.p.copy(cam.position); c.t.copy(controls.target);
    } else {
      controls.enabled = false;
      c.p.lerp(want.current.p, settle); c.t.lerp(want.current.t, settle);
      cam.position.copy(c.p); cam.lookAt(c.t);
    }
    // Slide the view so the subject sits beside the panel, not under it.
    const mobile = size.width < 900, strength = smooth(0.7, 1.4, u);
    const ox = mobile ? 0 : (section >= EXPLORE ? 230 : 205) * strength, oy = mobile ? size.height * (section >= EXPLORE ? (useStore.getState().mode === "replays" ? 0.31 : 0.25) : 0.2) * strength : section >= EXPLORE && useStore.getState().mode === "replays" ? 62 : 0;
    c.ox += (ox - c.ox) * settle; c.oy += (oy - c.oy) * settle;
    cam.setViewOffset(size.width, size.height, c.ox, c.oy, size.width, size.height);
    cam.updateMatrixWorld();
    c.init = true;
  });
  return <OrbitControls ref={ctl} makeDefault={false} enabled={free} enableZoom={false} enablePan={false} enableDamping dampingFactor={0.08} minPolarAngle={0.15} maxPolarAngle={1.32} rotateSpeed={0.6} onChange={touch} />;
}
const OVER = { p: new THREE.Vector3(0, 250, 120), t: new THREE.Vector3(0, -40, 10) };
const UP = new THREE.Vector3(0, 1, 0);

/** Draws at full rate while something is happening, half rate for ambient life, and stops when left alone. */
function Pacer() {
  const { invalidate, gl } = useThree();
  useEffect(() => {
    gl.shadowMap.autoUpdate = false;
    let raf = 0, n = 0, alive = true;
    const loop = () => {
      if (!alive) return;
      raf = requestAnimationFrame(loop);
      if (document.hidden) return;
      const idle = performance.now() - live.lastInput, s = useStore.getState();
      n++;
      if (idle < 1800 || (n % 2 === 0 && (idle < 25000 || s.playing) && !(s.still && idle > 3000))) {
        gl.shadowMap.needsUpdate = idle < 1800 ? n % 2 === 0 : true;
        invalidate();
      }
    };
    touch();
    loop();
    return () => { alive = false; cancelAnimationFrame(raf); };
  }, [invalidate, gl]);
  useFrame((_, dt) => { if (!useStore.getState().still || performance.now() - live.lastInput < 2500) time.value += Math.min(dt, 0.06); }, -1);
  return null;
}

function World({ data }: { data: Data }) {
  const mode = useStore((s) => s.mode), section = useStore((s) => s.section), posIdx = useStore((s) => s.posIdx), gameIdx = useStore((s) => s.gameIdx), stepIdx = useStore((s) => s.stepIdx);
  const home = useMemo(() => tourBoard(data), [data]);
  const tour = useMemo(() => tourTiles(home), [home]);
  const tourSet = useMemo(() => new Set(tour), [tour]);
  const stops = useMemo(() => tour.map((id) => xz([home.tiles[id].cx, home.tiles[id].cy])), [tour, home]);
  const { geo, water } = useIsland(home);
  const story = section < EXPLORE || mode === "leaderboard";
  const pos = data.positions[posIdx], game = data.games[gameIdx], step = game.steps[stepIdx];
  return (
    <>
      <Rig stops={stops} />
      <mesh geometry={geo} material={sandMat} receiveShadow />
      <mesh material={water} rotation-x={-Math.PI / 2} position-y={-1.25} receiveShadow><circleGeometry args={[900, 64]} /></mesh>
      {story ? (
        <>
          <BoardView id="tour" geometry={home} state={null} story={tourSet} />
          {tour.map((_, i) => <group key={i} position={[stops[i][0], 0, stops[i][1]]}><Demo stop={i} data={data} /></group>)}
        </>
      ) : mode === "positions" ? (
        <><BoardView key={pos.id} id={pos.id} geometry={pos.geometry} state={pos.state} /><MoveSpots key={`m${pos.id}`} /></>
      ) : (
        <><BoardView key={game.game_id} id={game.game_id} geometry={game.geometry} state={step.state} roll={step.event.type === "ROLL" ? step.roll?.number : null} /><TableTalk /></>
      )}
      <Clouds />
    </>
  );
}

export default function Scene({ data }: { data: Data }) {
  return (
    <Canvas
      frameloop="demand" shadows={{ type: THREE.PCFShadowMap }} dpr={[1, small() ? 1.5 : 1.75]}
      camera={{ fov: 35, near: 2, far: 900, position: [0, 172, 205] }}
      gl={{ antialias: true, powerPreference: "high-performance", toneMapping: THREE.NeutralToneMapping, toneMappingExposure: 1.0 }}
      onPointerMove={touch} onPointerDown={touch}
    >
      <color attach="background" args={[SKY]} />
      <fog attach="fog" args={[SKY, 260, 820]} />
      <Daylight />
      <Pacer />
      <World data={data} />
    </Canvas>
  );
}
