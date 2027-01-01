import { useFrame } from "@react-three/fiber";
import { useEffect, useId, useLayoutEffect, useRef, useSyncExternalStore, type CSSProperties, type ReactNode } from "react";
import * as THREE from "three";
import { room } from "@/lib/layout";

/** DOM labels that follow points in the scene. One overlay renders them all, outside the canvas. */
interface Entry { node: ReactNode; className: string; style?: CSSProperties; el: HTMLDivElement | null }
const pins = new Map<string, Entry>(), subs = new Set<() => void>();
let snap: [string, Entry][] = [];
const changed = () => { snap = [...pins]; subs.forEach((f) => f()); };

export function Pin({ at, className = "tag", style, show, inside, children }: { /** Keep clear of the card and menus. */ inside?: boolean; at: [number, number, number]; className?: string; style?: CSSProperties; show?: () => boolean; children: ReactNode }) {
  const id = useId(), ref = useRef<THREE.Group>(null!);
  useLayoutEffect(() => {
    pins.set(id, { node: children, className, style, el: pins.get(id)?.el ?? null });
    changed();
  });
  useEffect(() => () => { pins.delete(id); changed(); }, [id]);
  useFrame(({ camera, size }) => {
    const el = pins.get(id)?.el;
    if (!el) return;
    if (show && !show()) { if (el.style.visibility !== "hidden") el.style.visibility = "hidden"; return; }
    ref.current.getWorldPosition(v);
    v.project(camera);
    const ahead = v.z < 1;
    el.style.visibility = ahead ? "visible" : "hidden";
    if (!ahead) return;
    let x = ((v.x + 1) / 2) * size.width, y = ((1 - v.y) / 2) * size.height;
    // Nudge labels that would be cut off at an edge; ones fully out of view stay out.
    const w = el.offsetWidth / 2 + 4, h = el.offsetHeight / 2;
    if (x > 0 && x < size.width) x = Math.min(size.width - w, Math.max(w, x));
    if (y > 0) y = Math.max(62 + h, y);
    if (inside) { x = Math.max(room.l + w, Math.min(room.r - w, x)); y = Math.max(room.t + h, Math.min(room.b - h, y)); }
    el.style.transform = `translate(${x}px, ${y}px) translate(-50%, -50%)`;
  });
  return <group ref={ref} position={at} />;
}
const v = new THREE.Vector3();

export function PinLayer() {
  const list = useSyncExternalStore((f) => (subs.add(f), () => subs.delete(f)), () => snap);
  return (
    <div className="pointer-events-none absolute inset-0 overflow-hidden">
      {list.map(([id, p]) => <div key={id} ref={(el) => { const e = pins.get(id); if (e) e.el = el; }} className="absolute top-0 left-0" style={{ visibility: "hidden" }}><div className={p.className} style={p.style}>{p.node}</div></div>)}
    </div>
  );
}
