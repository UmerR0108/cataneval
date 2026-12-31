// Real frame pacing at laptop resolution: node tools/pace.mjs  (URL=... to override)
import { chromium } from "playwright-core";
const dpr = Number(process.env.DPR ?? 1.75);
const b = await chromium.launch({ channel: "chrome", headless: true, args: ["--use-angle=d3d11"] });
const p = await b.newPage({ viewport: { width: 1463, height: 820 }, deviceScaleFactor: dpr });
await p.addInitScript(() => {
  window.__d = { calls: 0, tris: 0 };
  const P = WebGL2RenderingContext.prototype;
  for (const n of ["drawElements", "drawArrays", "drawElementsInstanced", "drawArraysInstanced"]) {
    const o = P[n];
    P[n] = function (...a) { __d.calls++; __d.tris += ((n.startsWith("drawElements") ? a[1] : a[2]) / 3) * (n.endsWith("Instanced") ? a.at(-1) : 1); return o.apply(this, a); };
  }
});
await p.goto(process.env.URL ?? "http://localhost:5200/cataneval/");
await p.waitForSelector("canvas"); await p.waitForTimeout(Number(process.env.WAIT ?? 5000));
const run = async (name, ms, act) => {
  await p.evaluate(() => { window.__t = []; window.__f = []; let l = performance.now(), c = __d.calls; __d.calls = c = 0; __d.tris = 0; window.__on = true; const f = () => { const n = performance.now(); if (__d.calls) { __t.push(n - l); __f.push([__d.calls, __d.tris]); l = n; __d.calls = 0; __d.tris = 0; } if (__on) requestAnimationFrame(f); }; requestAnimationFrame(f); });
  await act(); await p.waitForTimeout(ms);
  console.log(name.padEnd(16), await p.evaluate(() => { __on = false; const t = __t.slice(2).sort((a, b) => a - b), f = __f.slice(2), q = (k) => t[Math.floor(t.length * k)]?.toFixed(1); return `frames ${t.length}  median ${q(0.5)}ms  p95 ${q(0.95)}  p99 ${q(0.99)}  worst ${t.at(-1)?.toFixed(0)}  >34ms: ${t.filter((x) => x > 34).length}  draws ${Math.max(...f.map((x) => x[0]))}  Mtris ${(Math.max(...f.map((x) => x[1])) / 1e6).toFixed(2)}`; }));
};
const wheel = async (n) => { for (let i = 0; i < n; i++) { await p.mouse.wheel(0, 100); await p.waitForTimeout(40); } };
await p.mouse.move(500, 400);
const steps = process.env.OLD ? 24 : 3;
await run("intro", process.env.OLD ? 300 : 7500, () => wheel(steps));
for (const n of ["stop 2", "stop 3", "stop 4"]) await run(n, process.env.OLD ? 300 : 4000, () => wheel(steps));
await run("at rest", 2000, async () => {});
await b.close();
