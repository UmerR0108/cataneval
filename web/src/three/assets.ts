/** Loads the texture set and the sky, straight to the GPU where possible. */
import * as THREE from "three";
import { HDRLoader } from "three/examples/jsm/loaders/HDRLoader.js";
import { foliageMap, maps } from "./materials";
import { hasTile, putTile, type Terrain, type TileGeo } from "./terrain";

const url = (f: string) => `${import.meta.env.BASE_URL}tex/${f}`;
async function bitmap(f: string, size?: number) {
  const r = await fetch(url(f));
  if (!r.ok) throw new Error(`${f}: ${r.status}`);
  return createImageBitmap(await r.blob(), { premultiplyAlpha: "none", colorSpaceConversion: "none", ...(size ? { resizeWidth: size, resizeHeight: size, resizeQuality: "high" as const } : {}) });
}
export const nextFrame = () => new Promise<void>((r) => { const t = setTimeout(r, 60); requestAnimationFrame(() => { clearTimeout(t); setTimeout(r); }); });

function setup(t: THREE.Texture, srgb: boolean) {
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.minFilter = THREE.LinearMipmapLinearFilter; t.magFilter = THREE.LinearFilter;
  t.anisotropy = 6; t.flipY = false;
  t.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
  return t;
}
async function flat(f: string, srgb: boolean, into = new THREE.Texture()) {
  into.image = await bitmap(f); setup(into, srgb); into.needsUpdate = true;
  return into;
}
/** One texture holding every surface, filled a layer at a time so no frame stalls. */
async function stack(gl: THREE.WebGLRenderer, letter: string, count: number, size: number, srgb: boolean) {
  const t = new THREE.DataArrayTexture(null, size, size, count);
  setup(t, srgb); t.generateMipmaps = true; t.source.dataReady = false; t.needsUpdate = true;
  const files = Array.from({ length: count }, (_, i) => bitmap(`${letter}${i}.webp`, size < 1024 ? size : undefined));
  for (let i = 0; i < count; i++) {
    const src = new THREE.Texture(await files[i] as unknown as HTMLImageElement);
    src.colorSpace = t.colorSpace; src.flipY = false;
    if (i === 0) gl.initTexture(t);
    t.generateMipmaps = i === count - 1;
    gl.copyTextureToTexture(src, t, null, new THREE.Vector3(0, 0, i));
    (src.image as unknown as ImageBitmap).close();
    await nextFrame();
  }
  return t;
}

export async function loadClouds(gl: THREE.WebGLRenderer) {
  maps.cloud.value = await flat("clouds.webp", false);
  maps.cloud.value.wrapS = maps.cloud.value.wrapT = THREE.ClampToEdgeWrapping;
  gl.initTexture(maps.cloud.value);
}
export async function loadSurfaces(gl: THREE.WebGLRenderer, scene: THREE.Scene, size: number) {
  const sky = new HDRLoader().loadAsync(url("sky.hdr"));
  const [c, n, water, foam] = await Promise.all([stack(gl, "s", 11, size, true), stack(gl, "n", 11, size, false), flat("water.webp", false), flat("foam.webp", false), flat("foliage.webp", true, foliageMap)]);
  maps.color.value = c; maps.normal.value = n; maps.water.value = water; maps.foam.value = foam;
  foliageMap.wrapS = foliageMap.wrapT = THREE.ClampToEdgeWrapping;
  for (const t of [water, foam, foliageMap]) { gl.initTexture(t); await nextFrame(); }
  const hdr = await sky, pm = new THREE.PMREMGenerator(gl);
  hdr.mapping = THREE.EquirectangularReflectionMapping;
  scene.environment = pm.fromEquirectangular(hdr).texture;
  hdr.dispose(); pm.dispose();
}

type Part = { attrs: [string, Float32Array, number][]; index: Uint16Array | Uint32Array | null };
/** Build a list of tiles in a worker. If workers are blocked, tiles are simply built when first shown. */
export function buildTiles(list: [Terrain, number, boolean][]) {
  const todo = list.filter((t) => !hasTile(...t));
  return new Promise<void>((done) => {
    if (!todo.length) return done();
    let w: Worker, left = todo.length;
    const end = () => { w?.terminate(); done(); };
    try { w = new Worker(new URL("./tiles.worker.ts", import.meta.url), { type: "module" }); } catch { return done(); }
    w.onerror = end;
    w.onmessage = (e: MessageEvent<{ id: number; parts: Record<keyof TileGeo, Part> }>) => {
      const made = Object.fromEntries(Object.entries(e.data.parts).map(([k, p]) => {
        const g = new THREE.BufferGeometry();
        for (const [name, array, size] of p.attrs) g.setAttribute(name, new THREE.BufferAttribute(array, size));
        if (p.index) g.setIndex(new THREE.BufferAttribute(p.index, 1));
        g.computeBoundingSphere();
        return [k, g];
      })) as unknown as TileGeo;
      putTile(...todo[e.data.id], made);
      if (!--left) end();
    };
    todo.forEach(([res, variant, story], id) => w.postMessage({ id, res, variant, story }));
  });
}
