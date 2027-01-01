// Every stop at many window sizes: no label may touch a card, a menu or the edge. node tools/fit.mjs [folder for screenshots]
import { chromium } from "playwright-core";
const base = process.env.URL ?? "http://localhost:5200/cataneval/", out = process.argv[2];
const sizes = [[1000, 650], [1024, 768], [900, 860], [768, 1024], [1280, 640], [1463, 820], [1920, 1080], [700, 600], [844, 390], [390, 844], [600, 900], [960, 1000]];
const NAMES = ["Forest", "Brick hills", "Wheat fields", "Mountains", "Pasture", "Desert"];
const b = await chromium.launch({ channel: "chrome", headless: true, args: ["--use-angle=d3d11"] });
let bad = 0; const left = [...sizes].reverse();
const one = async ([w, h]) => {
  const p = await (await b.newContext({ viewport: { width: w, height: h }, reducedMotion: "reduce" })).newPage();
  await p.addInitScript(() => localStorage.setItem("motion", "off"));
  await p.goto(base); await p.waitForFunction(() => window.__quality, null, { timeout: 60000 }); await p.mouse.move(w / 3, h / 3);
  for (let i = 1; i <= 6; i++) {
    await p.keyboard.press("ArrowDown"); await p.waitForTimeout(900);
    const hits = await p.evaluate(() => {
      const seen = (e) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true }), R = (e) => e.getBoundingClientRect();
      const tags = [...document.querySelectorAll(".tag, .bubble")].filter((e) => seen(e) && Number(getComputedStyle(e).opacity) > 0.5), cards = [...document.querySelectorAll("article, #stops, header > *")].filter(seen), out = [];
      const hit = (a, c, m = 0) => a.left < c.right - m && a.right > c.left + m && a.top < c.bottom - m && a.bottom > c.top + m;
      if (!document.querySelector("article:not([inert])")) out.push("no card");
      if (!tags.length) out.push("no labels");
      tags.forEach((t, k) => { const a = R(t); for (const c of cards) if (hit(a, R(c))) out.push(`"${t.textContent.slice(0, 18)}" under ${c.id || c.tagName}`); for (const o of tags.slice(k + 1)) if (hit(a, R(o), 3)) out.push(`"${t.textContent.slice(0, 18)}" on "${o.textContent.slice(0, 18)}"`); if (a.left < 0 || a.right > innerWidth || a.top < 0 || a.bottom > innerHeight) out.push(`"${t.textContent.slice(0, 18)}" off screen`); });
      return out;
    });
    if (hits.length) { bad++; console.log(`FAIL ${w}x${h} ${NAMES[i - 1]}: ${hits.slice(0, 4).join("; ")}`); }
    if (out) await p.screenshot({ path: `${out}/fit-${w}x${h}-${i}.png` });
  }
  await p.keyboard.press("ArrowDown"); await p.waitForTimeout(900);
  if (out) await p.screenshot({ path: `${out}/fit-${w}x${h}-7.png` });
  for (const view of ["Positions", "Replays"]) {
    await p.getByRole("button", { name: view, exact: true }).click(); await p.waitForTimeout(700);
    const spills = await p.evaluate(() => {
      const panel = document.getElementById("explore-panel"), P = panel.getBoundingClientRect(), out = [];
      if (panel.scrollWidth > panel.clientWidth) out.push("panel is too wide");
      for (const e of document.querySelectorAll("section[aria-label='Explore the board'] :is(button, span, p)")) {
        const r = e.getBoundingClientRect();
        if (!r.width || r.width < 3 || !e.textContent.trim()) continue;
        if (r.right > innerWidth + 1) out.push(`"${e.textContent.slice(0, 18)}" off screen`);
        if (!panel.contains(e) && r.left < P.right && r.right > P.left + 1 && r.top < P.bottom && r.bottom > P.top + 1) out.push(`"${e.textContent.slice(0, 18)}" over the panel`);
      }
      return out;
    });
    if (spills.length) { bad++; console.log(`FAIL ${w}x${h} ${view}: ${spills.slice(0, 4).join("; ")}`); }
    if (out) await p.screenshot({ path: `${out}/fit-${w}x${h}-${view}.png` });
  }
  await p.context().close();
};
await Promise.all([1, 2, 3].map(async () => { for (let s; (s = left.shift()); ) await one(s).catch((e) => { bad++; console.log("FAIL", s.join("x"), e.message.slice(0, 200)); }); }));
console.log(bad ? `${bad} problems` : `ok   ${sizes.length} window sizes, every stop and view, nothing overlaps`);
await b.close(); process.exit(bad ? 1 : 0);
