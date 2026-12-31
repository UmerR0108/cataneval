// Visual check: node tools/shoot.mjs <outDir> <WxH> <shot,shot,...>
// A shot is a scroll position in sections (2.4 = 40% through section 2) or a hash such as view=positions.
import { chromium } from "playwright-core";
const [out, size = "1440x900", list = "0"] = process.argv.slice(2);
const [width, height] = size.split("x").map(Number);
const b = await chromium.launch({ channel: "chrome", headless: true, args: ["--use-angle=d3d11", "--enable-gpu", "--ignore-gpu-blocklist"] });
const page = await b.newPage({ viewport: { width, height }, hasTouch: width < 900, isMobile: width < 900 });
page.on("console", (m) => { if (["error", "warning"].includes(m.type())) console.log(m.type(), m.text().slice(0, 400)); });
page.on("pageerror", (e) => console.log("PAGEERROR", e.message.slice(0, 600)));
const base = process.env.URL ?? "http://localhost:5199/";
await page.goto(base);
await page.waitForSelector("canvas", { timeout: 20000 });
await page.waitForTimeout(3500);
console.log("gpu:", await page.evaluate(() => { const g = document.createElement("canvas").getContext("webgl2"), e = g.getExtension("WEBGL_debug_renderer_info"); return g.getParameter(e.UNMASKED_RENDERER_WEBGL); }));
for (const s of list.split(",")) {
  const name = s.replace(/[^\w.]+/g, "_");
  if (/^[\d.]+$/.test(s)) {
    await page.evaluate((u) => { const i = Math.floor(u), e = document.getElementById(`section-${i}`); scrollTo({ top: e.offsetTop + (u - i) * e.offsetHeight, behavior: "instant" }); }, Number(s));
  } else { await page.goto("about:blank"); await page.goto(`${base}#${s}`); await page.waitForSelector("canvas"); await page.waitForTimeout(2500); }
  await page.waitForTimeout(2600);
  await page.screenshot({ path: `${out}/${name}_${width}.png` });
}
console.log("overflow-x:", await page.evaluate(() => document.documentElement.scrollWidth - innerWidth));
await b.close();
