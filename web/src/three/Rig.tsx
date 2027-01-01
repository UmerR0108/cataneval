/** The camera. Every move is a timed flight along a smooth path, so how someone scrolls never changes how it looks. */
import { OrbitControls } from "@react-three/drei";
import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { OrbitControls as OrbitImpl } from "three-stdlib";
import { isSide, room, roomAt, type Room } from "@/lib/layout";
import { EXPLORE, live, touch, useStore } from "@/lib/store";
import { cloudUniforms, time } from "./materials";
import { look, settleQuality } from "./post";
import { clamp, smooth } from "./terrain";

interface Pose { p: THREE.Vector3; t: THREE.Vector3 }
interface Key extends Pose { at: number }
const v = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z);
const orbit = (tx: number, ty: number, tz: number, d: number, el: number, az: number): Pose => ({ t: v(tx, ty, tz), p: v(tx + Math.sin(az) * Math.cos(el) * d, ty + Math.sin(el) * d, tz + Math.cos(az) * Math.cos(el) * d) });

/** Cubic path through timed keys, at rest at both ends. */
function along(keys: Key[], f: number, pick: "p" | "t", out: THREE.Vector3) {
  let i = 0;
  while (i < keys.length - 2 && f > keys[i + 1].at) i++;
  const a = keys[i], b = keys[i + 1], h = b.at - a.at, t = clamp((f - a.at) / h), t2 = t * t, t3 = t2 * t;
  const slope = (k: number, axis: "x" | "y" | "z") => (k === 0 || k === keys.length - 1 ? 0 : (keys[k + 1][pick][axis] - keys[k - 1][pick][axis]) / (keys[k + 1].at - keys[k - 1].at));
  for (const ax of ["x", "y", "z"] as const)
    out[ax] = (2 * t3 - 3 * t2 + 1) * a[pick][ax] + (t3 - 2 * t2 + t) * h * slope(i, ax) + (3 * t2 - 2 * t3) * b[pick][ax] + (t3 - t2) * h * slope(i + 1, ax);
}

interface Flight { keys: Key[]; dur: number; t: number; to: number; from: number; ox: number; oy: number; blur: number; part0: number }
const EXHIBIT_SECONDS = [3.2, 2.4, 3, 3.3, 3, 3];
/** Minimum time at a tile before the next scroll counts. */
const PAUSE = 2500;
/** When two flights in a row are asked for, the next may begin once this much has played. */
const HANDOVER = 0.84;
/** What has to stay in view at each stop, in tile units: [x from, x to, top, z from, z to], then labels as [x, y, z, half width px, half height px]. */
const SHOW: { box: number[]; labels: number[][]; d: number; el: number; az: number }[] = [
  { box: [-7, 7, 3.4, -3.8, -1.4], labels: [[-6, 4.1, -2.6, 36, 24], [6, 4.1, -2.6, 36, 24]], d: 21, el: 0.47, az: -0.2 },
  { box: [-7, 7, 3.6, -2.6, -1.8], labels: [[-4.95, 4.35, -2.2, 52, 22], [4.95, 4.35, -2.2, 52, 22]], d: 21.5, el: 0.4, az: 0.18 },
  { box: [-7, 7, 4, -3.2, -1.1], labels: [[-6, 5, -2.2, 42, 22], [6, 2, -2.2, 42, 22]], d: 22, el: 0.44, az: -0.14 },
  { box: [-6.1, 6.7, 1.8, -5.4, 1.7], labels: [[-4.1, 2.4, -5.2, 52, 13], [4.7, 1.2, -4.5, 128, 13], [4.7, 1.2, 0.8, 128, 13]], d: 22, el: 0.64, az: 0.1 },
  { box: [-4.3, 4.3, 2.3, -6, 0.6], labels: [[-1.7, 4.4, -4.7, 165, 55], [1.7, 4.4, -4.7, 165, 55], [-2.9, 0.1, 0.3, 45, 13]], d: 19.5, el: 0.42, az: -0.2 },
  { box: [-7, 7, 2.2, -3, 1.2], labels: [[-4.7, 2.6, -2.4, 46, 13], [4.7, 2.6, -2.4, 46, 13]], d: 20.5, el: 0.46, az: 0.16 },
];
const probe = new THREE.PerspectiveCamera(35, 1, 1, 900);
/** The closest view of an exhibit that fits all of it, labels included, inside the free space. */
function frame(i: number, x: number, z: number, r: Room, w: number, h: number) {
  const { box: [x0, x1, top, z0, z1], labels, d: near, el, az } = SHOW[i], pad = 12, s = Math.min(1, (w < 980 ? 0.7 : 1));
  const pts = [x0, x1].flatMap((a) => [0, top].flatMap((b) => [z0, z1].map((c) => [a, b, c, pad, pad]))).concat(labels.map(([a, b, c, hw, hh]) => [a, b, c, hw * s + 6, hh * s + 6]));
  // The mountain labels switch to a short form in smaller windows.
  if (w < 1200) for (const p of pts) if (p[3] > 80 && i === 3) p[3] = 76 * s + 6;
  const look = (d: number) => {
    const pose = orbit(x, 1.7, z - 1.9, d, el, az), b = [1e9, 1e9, -1e9, -1e9];
    probe.aspect = w / h; probe.updateProjectionMatrix(); probe.position.copy(pose.p); probe.lookAt(pose.t); probe.updateMatrixWorld();
    for (const [a, y, c, hw, hh] of pts) {
      const q = v(x + a, y, z + c).project(probe), px = ((q.x + 1) / 2) * w, py = ((1 - q.y) / 2) * h;
      b[0] = Math.min(b[0], px - hw); b[1] = Math.min(b[1], py - hh); b[2] = Math.max(b[2], px + hw); b[3] = Math.max(b[3], py + hh);
    }
    return { pose, b, fits: b[2] - b[0] <= r.r - r.l && b[3] - b[1] <= r.b - r.t };
  };
  let d = near;
  while (d < 62 && !look(d).fits) d += 0.5;
  const { pose, b } = look(d);
  return { pose, slide: [(b[0] + b[2] - r.l - r.r) / 2, (b[1] + b[3] - r.t - r.b) / 2] as [number, number] };
}

const SKY: Pose = { p: v(0, 172, 205), t: v(0, 168, 60) };

export function Rig({ stops }: { stops: [number, number][] }) {
  const { camera, size } = useThree();
  const ctl = useRef<OrbitImpl>(null!);
  const s = useRef({ p: SKY.p.clone(), t: SKY.t.clone(), ox: 0, oy: 0, blur: 0, part: 0, since: 0, at: 0, free: false, flight: null as Flight | null });
  const [fonts, setFonts] = useState(false);
  useEffect(() => { let on = true; document.fonts.ready.then(() => on && setFonts(true)); return () => { on = false; }; }, []);

  /** Each stop's camera, and how far to slide the picture so its subject sits in the middle of the free space. */
  const { poses, slide, rooms } = useMemo(() => {
    const { width: w, height: h } = size, rooms = Array.from({ length: EXPLORE + 1 }, (_, i) => roomAt(i, w, h));
    const poses: Pose[] = [SKY], slide: [number, number][] = [[0, 0]];
    stops.forEach(([x, z], i) => { const f = frame(i, x, z, rooms[i + 1], w, h); poses.push(f.pose); slide.push(f.slide); });
    const r = rooms[EXPLORE], rw = r.r - r.l, rh = r.b - r.t;
    poses.push(orbit(0, -2, 2, clamp(Math.max((147 * h) / rw, (118 * h) / rh), 118, 330), 0.9, 0));
    slide.push([w / 2 - (r.l + r.r) / 2, h / 2 - (r.t + r.b) / 2]);
    return { poses, slide, rooms };
  }, [size, stops, fonts]);

  const offset = (stop: number) => {
    const [x, y] = slide[stop];
    // The replay bar takes the bottom of the board's space.
    return stop === EXPLORE && useStore.getState().mode === "replays" ? [x, y + (isSide() ? 62 : size.height * 0.06)] : [x, y];
  };

  useEffect(() => {
    live.controls = {
      zoom: (k) => { const c = ctl.current; if (!s.current.free) return; const d = camera.position.clone().sub(c.target); d.setLength(clamp(d.length() * k, 26, 340)); zoomTo.current = d.length(); touch(); },
      reset: () => { const c = s.current; if (!c.free) return; start(EXPLORE, 1.4); touch(); },
    };
  });
  const zoomTo = useRef(0);

  const start = (to: number, dur?: number) => {
    const c = s.current, here: Pose = { p: c.p.clone(), t: c.t.clone() }, goal = poses[to];
    // Nearly back in the sky counts as the sky, so leaving again always plays the full way down.
    const from = c.flight?.to === 0 && c.part < 0.5 ? 0 : c.at;
    const keys: Key[] = [{ at: 0, ...here }];
    let time = dur ?? 0;
    if (!dur) {
      if (from === 0 && c.part < 0.5 && to > 0) {
        // Out of the sky: tip over, drop through the clouds, take in the whole board, then on to the stop.
        const w = poses[EXPLORE], d = w.p.clone().sub(w.t), reveal = (k: number, az: number) => w.t.clone().add(d.clone().multiplyScalar(k).applyAxisAngle(UP, az));
        const direct = to === EXPLORE, end = direct ? 1 : 0.7;
        keys.push({ at: 0.27 * end, p: v(0, 196, 150), t: v(0, 60, 22) }, { at: 0.56 * end, p: v(-4, 158, 112), t: v(0, 4, 5) });
        if (!direct) keys.push({ at: 0.82 * end, p: reveal(0.84, -0.1), t: v(0, -2, 3) }, { at: end, p: reveal(0.74, -0.04), t: v(goal.t.x * 0.25, -1, 3 + goal.t.z * 0.25) });
        time = direct ? 4.3 : 5.4;
      } else if (to === 0) {
        keys.push({ at: 0.55, p: v(0, 190, 150), t: v(0, 90, 30) });
        time = 4.2;
      } else {
        const far = here.t.distanceTo(goal.t), mid = here.p.clone().lerp(goal.p, 0.5), lift = to === EXPLORE || from === EXPLORE ? 0 : 7 + far * 0.24;
        mid.y += lift; mid.addScaledVector(mid.clone().sub(here.t.clone().lerp(goal.t, 0.5)).setY(0).normalize(), lift * 0.5);
        keys.push({ at: 0.5, p: mid, t: here.t.clone().lerp(goal.t, 0.5) });
        time = clamp(2.1 + far * 0.016, 2.3, 3.2);
      }
    }
    keys.push({ at: 1, ...goal });
    c.flight = { keys, dur: time, t: 0, to, from, ox: c.ox, oy: c.oy, blur: c.blur, part0: c.part };
    c.free = false; zoomTo.current = 0;
    if (ctl.current) ctl.current.enabled = false;
    live.busy = true;
  };

  const land = (to: number) => {
    const c = s.current;
    c.at = to; c.since = 0; c.flight = null; live.busy = false; settleQuality();
    if (to === 0) { live.shown.fill(0); live.clock.fill(0); }
    if (to === EXPLORE && ctl.current) { c.free = true; camera.position.copy(c.p); camera.lookAt(c.t); ctl.current.target.copy(c.t); ctl.current.enabled = true; }
    if (useStore.getState().landed !== to) useStore.setState({ landed: to });
  };

  // A new stop starts a flight; a cut (reduced motion, shared links) lands at once.
  useEffect(() => {
    if (!s.current.free) ctl.current.enabled = false;
    const go = (to: number, cut: boolean) => {
      if (!cut) return start(to);
      const c = s.current;
      c.free = false; c.flight = null; ctl.current.enabled = false;
      c.p.copy(poses[to].p); c.t.copy(poses[to].t); [c.ox, c.oy] = offset(to); c.part = to ? 1 : 0; c.blur = blurAt(to);
      if (to >= 1 && to < EXPLORE) live.shown[to - 1] = live.clock[to - 1] = 0;
      land(to);
    };
    const now = useStore.getState();
    if (now.stop !== s.current.at && !s.current.flight) go(now.stop, now.cut);
    else if (!s.current.flight && !s.current.free) { s.current.p.copy(poses[s.current.at].p); s.current.t.copy(poses[s.current.at].t); [s.current.ox, s.current.oy] = offset(s.current.at); }
    else if (s.current.free) start(EXPLORE, 0.6);
    return useStore.subscribe((a, b) => { if (a.stop !== b.stop) go(a.stop, a.cut); });
  }, [poses]);

  useFrame((_, raw) => {
    // A slow frame delays the move a hair; it never makes the camera jump.
    const dt = Math.min(raw, 1 / 24), cam = camera as THREE.PerspectiveCamera, c = s.current, { still } = useStore.getState(), fl = c.flight;
    if (fl) {
      fl.t += dt;
      const f = clamp(fl.t / fl.dur), e = smooth(0, 1, f);
      along(fl.keys, f, "p", c.p); along(fl.keys, f, "t", c.t);
      const [ox, oy] = offset(fl.to), late = fl.from === 0 && fl.part0 < 0.5 ? smooth(0.6, 1, f) : e;
      c.ox = fl.ox + (ox - fl.ox) * late; c.oy = fl.oy + (oy - fl.oy) * late;
      c.blur = fl.blur + (blurAt(fl.to) - fl.blur) * late;
      c.part = fl.to === 0 ? Math.min(fl.part0, 1 - smooth(0.35, 0.95, f)) : Math.max(fl.part0, smooth(fl.to === EXPLORE ? 0.1 : 0.07, fl.to === EXPLORE ? 0.88 : 0.66, f));
      look.mist = 0.22 * Math.exp(-(((c.p.y - 131) / 12) ** 2)) * (1 - smooth(0.55, 1, c.part)) * (fl.to === 0 || fl.from === 0 ? 1 : 0);
      if (f >= HANDOVER && fl.to !== 0) { live.busy = false; if (useStore.getState().landed !== fl.to) { live.openAt = performance.now() + PAUSE; useStore.setState({ landed: fl.to }); } }
      // Back at a tile already seen: its exhibit packs up on the way in, then plays again.
      if (fl.to >= 1 && fl.to < EXPLORE) { const i = fl.to - 1; if (f > 0.72) play(i, dt); else { live.clock[i] = 0; live.shown[i] = Math.max(0, live.shown[i] - dt / 0.8); } }
      cam.position.copy(c.p); cam.lookAt(c.t);
      if (f >= 1) land(fl.to);
      touch();
    } else if (c.free) {
      const o = ctl.current;
      if (zoomTo.current) {
        const d = cam.position.clone().sub(o.target), l = d.length(), n = l + (zoomTo.current - l) * (1 - Math.exp(-dt * 11));
        cam.position.copy(o.target).add(d.setLength(n));
        if (Math.abs(n - zoomTo.current) < 0.05) zoomTo.current = 0; else touch();
      }
      o.update();
      c.p.copy(cam.position); c.t.copy(o.target);
      const [ox, oy] = offset(EXPLORE), k = 1 - Math.exp(-dt * 6);
      c.ox += (ox - c.ox) * k; c.oy += (oy - c.oy) * k;
    } else {
      // Settled at a stop: a slow drift, eased in, keeps the depth readable.
      c.since += dt;
      const goal = poses[c.at];
      c.p.copy(goal.p); c.t.copy(goal.t);
      if (c.at > 0 && !still) {
        const a = Math.sin(c.since * 0.22) * 0.07 * smooth(0, 4, c.since);
        c.p.sub(c.t).applyAxisAngle(UP, a).add(c.t); c.p.y += Math.sin(c.since * 0.17) * 0.35 * smooth(0, 4, c.since);
      }
      [c.ox, c.oy] = offset(c.at);
      if (c.at >= 1 && c.at < EXPLORE) play(c.at - 1, still ? 99 : dt);
      cam.position.copy(c.p); cam.lookAt(c.t);
    }
    // Whatever was already playing when the camera left carries on to the end.
    const here = fl ? fl.to : c.at;
    Object.assign(room, rooms[here]);
    if (here !== EXPLORE) for (let i = 0; i < 6; i++) if (i !== here - 1 && live.clock[i] > 0 && live.shown[i] < 1) play(i, dt);
    if (c.at === EXPLORE || fl?.to === EXPLORE) for (let i = 0; i < 6; i++) live.shown[i] = Math.min(1, live.shown[i] + dt / 1.5);
    cloudUniforms.uPart.value = c.part;
    look.focus = c.p.distanceTo(c.t); look.blur = c.blur; look.ao = smooth(0.35, 0.9, c.part);
    if (!fl) look.mist = 0;
    cam.setViewOffset(size.width, size.height, c.ox, c.oy, size.width, size.height);
    cam.updateMatrixWorld();
  }, -2);
  void time;
  return <OrbitControls ref={ctl} makeDefault={false} enableZoom={false} enablePan={false} enableDamping dampingFactor={0.08} minPolarAngle={0.15} maxPolarAngle={1.32} rotateSpeed={0.6} onChange={touch} />;
}
const blurAt = (stop: number) => (stop === 0 ? 0 : stop === EXPLORE ? 0.35 : 1);
const play = (i: number, dt: number) => { live.clock[i] += dt; live.shown[i] = clamp(live.clock[i] / EXHIBIT_SECONDS[i]); };
const UP = v(0, 1, 0);
