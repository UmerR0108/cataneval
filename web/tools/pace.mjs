// Real frame pacing at laptop resolution: node tools/pace.mjs [intro|stops|board]  (URL, DPR to override)
import { chromium } from "playwright-core";
const part = process.argv[2] ?? "intro", dpr = Number(process.env.DPR ?? 1.75);
const b = await chromium.launch({ channel: "chrome", headless: true, args: ["--use-angle=d3d11"] });
const p = await b.newPage({ viewport: { width: 1463, height: 820 }, deviceScaleFactor: dpr });
await p.addInitScript(() => {
  window.__d = { calls: 0, tris: 0 }; window.__long = [];
  const P = WebGL2RenderingContext.prototype;
  for (const n of ["drawElements", "drawArrays", "drawElementsInstanced", "drawArraysInstanced"]) {
    const o = P[n];
    P[n] = function (...a) { __d.calls++; __d.tris += ((n.startsWith("drawElements") ? a[1] : a[2]) / 3) * (n.endsWith("Instanced") ? a.at(-1) : 1); return o.apply(this, a); };
  }
});
await p.goto(process.env.URL ?? "http://localhost:5200/cataneval/");
await p.waitForFunction(() => window.__quality, null, { timeout: 60000 });
console.log(part, "quality", JSON.stringify(await p.evaluate(() => __quality)));
await p.waitForTimeout(1500);
const run = async (name, ms, act = async () => {}) => {
  // Frames are counted when the page really drew something.
  await p.evaluate(() => { window.__t = []; window.__f = []; let l = performance.now(); __d.calls = __d.tris = 0; window.__on = true; const f = () => { const n = performance.now(); if (__d.calls) { __t.push(n - l); __f.push([__d.calls, __d.tris]); l = n; __d.calls = __d.tris = 0; } if (__on) requestAnimationFrame(f); }; requestAnimationFrame(f); });
  await act(); await p.waitForTimeout(ms);
  console.log(name.padEnd(12), await p.evaluate(() => { __on = false; const raw = __t.slice(2), t = [...raw].sort((a, b) => a - b), f = __f.slice(2), q = (k) => t[Math.floor(t.length * k)]?.toFixed(1); return `frames ${t.length}  median ${q(0.5)}ms  p95 ${q(0.95)}  p99 ${q(0.99)}  worst ${t.at(-1)?.toFixed(0)}  >25ms: ${t.filter((x) => x > 25).length}  draws ${Math.max(...f.map((x) => x[0]))}  Mtris ${(Math.max(...f.map((x) => x[1])) / 1e6).toFixed(2)}`; }));
};
const notch = () => p.mouse.wheel(0, 100);
await p.mouse.move(500, 400);
if (part === "intro") { await run("intro", 8600, notch); await run("logs", 3500); }
if (part === "stops") { await notch(); await p.waitForTimeout(11000); for (let i = 2; i <= 6; i++) await run(`to stop ${i}`, 6000, notch); await run("to board", 3600, notch); }
if (part === "board") { await p.getByRole("button", { name: "Skip to the board" }).click(); await run("skip down", 6200); await run("spin", 2500, async () => { await p.mouse.move(400, 450); await p.mouse.down(); await p.mouse.move(700, 430, { steps: 40 }); await p.mouse.up(); }); await p.getByRole("button", { name: "Positions" }).click(); await run("positions", 2500); await p.getByRole("button", { name: "Replays" }).click(); await run("replays", 2500); }
await b.close();
