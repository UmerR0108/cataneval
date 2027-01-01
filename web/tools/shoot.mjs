// Visual check against the dev server: node tools/shoot.mjs <outDir> <WxH> <shot,shot,...>
// A shot is a stop number (3, or 3@1.5 for 1.5s after arriving), fly@2.5 (2.5s into the opening flight), or a hash such as view=positions.
import { chromium } from "playwright-core";
const [out, size = "1440x900", list = "0"] = process.argv.slice(2);
const [width, height] = size.split("x").map(Number);
const b = await chromium.launch({ channel: "chrome", headless: true, args: ["--use-angle=d3d11"] });
const page = await b.newPage({ viewport: { width, height }, deviceScaleFactor: Number(process.env.DPR ?? 1), hasTouch: width < 900, isMobile: width < 900 });
const seen = new Set();
page.on("console", (m) => { const t = m.text().slice(0, 1500); if (["error", "warning"].includes(m.type()) && !seen.has(t) && seen.add(t)) console.log(m.type(), t); });
page.on("pageerror", (e) => console.log("PAGEERROR", e.message.slice(0, 600)));
const base = process.env.URL ?? "http://localhost:5199/";
const store = (f, ...a) => page.evaluate(([f, a]) => import("/src/lib/store.ts").then((m) => (0, eval)(f)(m, ...a)), [f.toString(), a]);
const open = async (hash) => {
  await page.goto("about:blank"); await page.goto(base + hash);
  const t = Date.now();
  await page.waitForFunction(() => window.__quality, null, { timeout: 60000 });
  return Date.now() - t;
};
console.log("ready after", await open(""), "ms", JSON.stringify(await page.evaluate(() => window.__quality)));
for (const s of list.split(",")) {
  const [what, at] = s.split("@");
  if (what === "fly") { await store((m) => { m.useStore.setState({ stop: 0, cut: true, landed: 0 }); }); await page.waitForTimeout(300); await store((m) => m.goTo(1)); await page.waitForTimeout(Number(at) * 1000); }
  else if (/^\d$/.test(what)) { await store((m, n) => { m.useStore.setState({ stop: n, cut: true, landed: n }); }, Number(what)); await page.waitForTimeout(Number(at ?? 7) * 1000); }
  else { await open(`#${what}`); await page.waitForTimeout(3000); }
  await page.screenshot({ path: `${out}/${s.replace(/[^\w.]+/g, "_")}_${width}.png` });
}
await b.close();
