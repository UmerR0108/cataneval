// Behaviour check: node tools/check.mjs   (dev server or preview must be running)
import { chromium } from "playwright-core";
const base = process.env.URL ?? "http://localhost:5199/";
const b = await chromium.launch({ channel: "chrome", headless: true, args: ["--use-angle=d3d11"] });
let bad = 0;
const ok = (n, v, x = "") => { if (!v) bad++; console.log(v ? "ok  " : "FAIL", n, x); };
const errors = [];
const ready = (p) => p.waitForFunction(() => window.__quality, null, { timeout: 60000 });
const card = (p, name) => p.getByRole("heading", { name });
const open = async (hash, opt = {}) => {
  const p = await (await b.newContext({ viewport: { width: 1440, height: 900 }, ...opt })).newPage();
  p.on("pageerror", (e) => errors.push(e.message)); p.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  await p.goto(base + hash); await ready(p); await p.waitForTimeout(hash ? 1500 : 800);
  return p;
};
const tasks = [
  async () => { // positions: guess on the board, reveal, move on
    const p = await open("#view=positions&pos=pos_0282");
    const spot = p.locator("button", { hasText: "Build a road" }).first();
    await spot.hover(); await spot.click();
    ok("guess is marked", await p.getByText("Your pick", { exact: true }).isVisible());
    await p.getByRole("button", { name: "Check my move" }).click(); await p.waitForTimeout(1200);
    ok("answers appear", await p.getByText("What the models played").isVisible());
    ok("board labels appear", (await p.locator(".tag:visible").count()) >= 1, `(${await p.locator(".tag:visible").allTextContents()})`);
    await p.getByRole("button", { name: "Next position" }).click(); await p.waitForTimeout(900);
    ok("next position hides answers", (await p.getByText("What the models played").count()) === 0);
    ok("link updates", /pos=pos_(?!0282)/.test(p.url()), p.url().split("#")[1]);
    // Click discs directly on the 3D board.
    await p.goto("about:blank"); await p.goto(base + "#view=positions&pos=pos_0219"); await ready(p); await p.waitForTimeout(2500);
    let hit = false;
    for (let y = 250; y < 700 && !hit; y += 14) for (let x = 200; x < 800 && !hit; x += 18) {
      await p.mouse.move(x, y);
      if ((await p.evaluate(() => document.body.style.cursor)) === "pointer") { await p.mouse.click(x, y); hit = true; }
    }
    await p.waitForTimeout(300);
    ok("clicking a disc on the board picks a move", hit && (await p.getByText("Your pick", { exact: true }).count()) === 1);
  },
  async () => { // replay
    const p = await open("#view=replays&game=0&step=20");
    ok("speech bubble on the board", (await p.locator(".bubble:visible").count()) > 0);
    await p.keyboard.press("ArrowRight"); await p.waitForTimeout(200);
    ok("arrow key steps", await p.getByText("21 of 293").isVisible());
    await p.getByRole("button", { name: "Play", exact: true }).click(); await p.waitForTimeout(9000);
    const at = Number((await p.getByText(/^\d+ of 293$/).textContent()).split(" ")[0]);
    ok("playback advances", at > 22, `(step ${at})`);
    await p.getByRole("button", { name: "Pause" }).click();
    await p.getByRole("button", { name: "Next trade offer" }).click(); await p.waitForTimeout(300);
    ok("next offer shows an offer", (await p.getByText(/offers/).count()) > 0);
    await p.getByRole("tab", { name: "Private notes" }).click();
    ok("private notes show", await p.getByText(/Written at step/).first().isVisible());
    await p.locator("[role=combobox]").first().click(); await p.getByRole("option").nth(3).click(); await p.waitForTimeout(800);
    ok("switching game resets", await p.getByText(/^0 of /).isVisible());
  },
  async () => { // spin, terrain click, idle, frame rate
    const p = await open("#view=leaderboard");
    await p.waitForTimeout(1500);
    const before = await p.screenshot({ clip: { x: 200, y: 200, width: 500, height: 400 } });
    await p.mouse.move(450, 450); await p.mouse.down(); await p.mouse.move(700, 430, { steps: 8 }); await p.mouse.up(); await p.waitForTimeout(500);
    ok("drag spins the board", !before.equals(await p.screenshot({ clip: { x: 200, y: 200, width: 500, height: 400 } })));
    ok("drag did not trigger a terrain", await p.getByText("Gemini and Opus 5 tie for first").isVisible());
    await p.mouse.move(400, 300); const z0 = await p.screenshot({ clip: { x: 200, y: 200, width: 500, height: 400 } }); await p.mouse.wheel(0, -300); await p.waitForTimeout(700);
    ok("wheel over the board zooms", !z0.equals(await p.screenshot({ clip: { x: 200, y: 200, width: 500, height: 400 } })) && await p.getByText("Gemini and Opus 5 tie for first").isVisible());
    await p.mouse.move(480, 460); await p.waitForTimeout(400);
    ok("terrain hint on hover", (await p.locator(".tag:visible", { hasText: "see what it explains" }).count()) === 1);
    await p.mouse.click(480, 460); await p.waitForTimeout(3600);
    ok("terrain click opens its stop", await p.locator("article:visible").count() === 1);
  },
  async () => { // one scroll plays the whole opening, however it is done
    const p = await open("");
    await p.mouse.move(600, 500);
    await p.mouse.wheel(0, 40); await p.waitForTimeout(1000);
    for (let i = 0; i < 12; i++) { await p.mouse.wheel(0, 120); await p.waitForTimeout(40); }
    ok("words clear the view during the flight", !(await p.locator("h1").isVisible()) && !(await card(p, "300 decisions to get right").isVisible())); for (let i = 0; i < 25; i++) { await p.mouse.wheel(0, 120); await p.waitForTimeout(40); }
    await p.waitForTimeout(9000);
    ok("one small scroll lands on the forest, extra scrolling changes nothing", await card(p, "300 decisions to get right").isVisible());
    // A trackpad flick: a burst that keeps coasting well past arrival.
    for (let i = 0; i < 70; i++) { await p.mouse.wheel(0, Math.max(1, 90 * 0.94 ** i)); await p.waitForTimeout(i === 55 ? 250 : 45); }
    await p.waitForTimeout(900);
    ok("a coasting flick moves one stop", await card(p, "Every move, played out 128 times").isVisible());
    // Flick again while the last flick is still coasting: no pause in between.
    const flick = async (n, top) => { for (let i = 0; i < n; i++) { await p.mouse.wheel(0, Math.max(2, top * 0.93 ** i)); await p.waitForTimeout(40); } };
    await p.waitForTimeout(2500); await flick(50, 45); await p.waitForTimeout(3500); await flick(40, 30); await flick(40, 45); await p.waitForTimeout(6200);
    ok("after the pause a flick counts, and the one during it does not", await card(p, "Which gaps are real").isVisible());
  },
  async () => { // keys, scrolling back, buttons
    const p = await open("");
    await p.mouse.move(600, 500); await p.keyboard.press("ArrowDown"); await p.waitForTimeout(11000); await p.keyboard.press("ArrowDown"); await p.waitForTimeout(6200);
    await p.keyboard.press("ArrowDown"); await p.waitForTimeout(6200);
    ok("arrow key moves one stop", await card(p, "The score is gain over random").isVisible());
    await p.mouse.wheel(0, -100); await p.waitForTimeout(6200);
    ok("scrolling up goes back", await card(p, "Every move, played out 128 times").isVisible());
    await p.getByRole("button", { name: "Wheat fields", exact: true }).last().click(); await p.waitForTimeout(6200);
    ok("the card's button moves on", await card(p, "The score is gain over random").isVisible());
    await p.getByRole("button", { name: "CatanEval" }).click(); await p.waitForTimeout(5000);
    ok("the name returns to the sky", await p.locator("h1").isVisible());
  },
  async () => { // a tile holds for a moment, and its exhibit always plays to the end
    const p = await open(""), at = (i) => p.evaluate((i) => [window.__live.shown[i], window.__live.clock[i]], i);
    await p.mouse.move(600, 500); await p.mouse.wheel(0, 100);
    await card(p, "300 decisions to get right").waitFor({ state: "visible", timeout: 12000 });
    const t0 = Date.now(), runs = []; let prev = (await at(0))[0];
    while (Date.now() - t0 < 1900) { await p.mouse.wheel(0, 120); await p.waitForTimeout(100); const [v] = await at(0); runs.push(v > prev || v === 1); prev = v; }
    ok("scrolling while an exhibit plays never stops it", runs.every(Boolean), `(${runs.length} samples)`);
    ok("scrolls in the first two seconds do not leave the tile", await card(p, "300 decisions to get right").isVisible());
    await p.keyboard.press("ArrowDown"); await p.waitForTimeout(100);
    ok("nor does a key", await card(p, "300 decisions to get right").isVisible());
    await p.waitForTimeout(2500); await p.mouse.wheel(0, 120);
    await card(p, "Every move, played out 128 times").waitFor({ state: "visible", timeout: 6000 }); await p.waitForTimeout(300);
    const [half] = await at(1);
    await p.getByRole("button", { name: "Wheat fields", exact: true }).last().click(); await p.waitForTimeout(500);
    const [more] = await at(1); await p.waitForTimeout(3500);
    ok("leaving early with the button lets the exhibit finish", half < 1 && more > half && (await at(1))[0] === 1, `(${half.toFixed(2)}, ${more.toFixed(2)}, then ${(await at(1))[0]})`);
  },
  async () => { // scrolling down again while the sky is still arriving
    const p = await open("");
    await p.mouse.move(600, 500); await p.keyboard.press("ArrowDown"); await p.waitForTimeout(9500);
    await p.keyboard.press("ArrowUp"); await p.waitForTimeout(300);
    let on = true; const roll = (async () => { while (on) { await p.mouse.wheel(0, 70); await p.waitForTimeout(25); } })();
    await p.locator("h1").waitFor({ state: "visible" }); await p.locator("h1").waitFor({ state: "hidden", timeout: 12000 });
    const t0 = Date.now(); await card(p, "300 decisions to get right").waitFor({ state: "visible", timeout: 12000 }); const took = Date.now() - t0;
    on = false; await roll;
    ok("nonstop scrolling from the sky still plays the whole way down", took > 3200, `(${took} ms after the title left)`);
    ok("no typing cursor on plain text", await p.evaluate(() => getComputedStyle(document.querySelector("h1")).caretColor === "rgba(0, 0, 0, 0)"));
  },
  async () => { // phone: swipe; and a scroll made before loading has finished is kept
    const p = await (await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })).newPage();
    p.on("pageerror", (e) => errors.push(e.message));
    await p.goto(base); await p.locator("h1").waitFor(); await p.waitForSelector("canvas");
    const swipe = (d) => p.evaluate((d) => { const t = (y) => new Touch({ identifier: 1, target: document.body, clientX: 180, clientY: y }); dispatchEvent(new TouchEvent("touchstart", { touches: [t(500)], changedTouches: [t(500)] })); dispatchEvent(new TouchEvent("touchend", { touches: [], changedTouches: [t(500 - d)] })); }, d);
    await swipe(140); await p.waitForTimeout(150);
    ok("an early swipe says it is getting ready", await p.getByText("Setting up the board").isVisible());
    await ready(p); await p.waitForTimeout(11000);
    ok("then plays by itself", await card(p, "300 decisions to get right").isVisible());
    await swipe(140); await p.waitForTimeout(3600);
    ok("swipe moves one stop", await card(p, "Every move, played out 128 times").isVisible());
    ok("nothing spills sideways", await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  },
  async () => { // reduced motion, reading order
    const p = await open("", { reducedMotion: "reduce" });
    ok("one h1", (await p.locator("h1").count()) === 1);
    await p.mouse.move(600, 500); await p.mouse.wheel(0, 100); await p.waitForTimeout(2500);
    ok("flights play even when system animations are off", !(await p.locator("h1").isVisible()) && !(await card(p, "300 decisions to get right").isVisible()));
    await p.waitForTimeout(6500); await p.getByRole("button", { name: "Back" }).first().click(); await p.waitForTimeout(5000);
    await p.getByRole("button", { name: /Turn off camera flights/ }).click();
    await p.mouse.wheel(0, 100); await p.waitForTimeout(700);
    ok("with flights off, a scroll cuts to the stop", await card(p, "300 decisions to get right").isVisible());
    await p.mouse.wheel(0, 100); await p.waitForTimeout(700);
    ok("and the next scroll moves on", await card(p, "Every move, played out 128 times").isVisible());
    await p.getByRole("button", { name: "Leaderboard" }).click(); await p.waitForTimeout(1200);
    ok("skip reaches the leaderboard", await p.getByText("Gemini and Opus 5 tie for first").isVisible());
    await p.getByRole("tab", { name: "All numbers" }).click();
    ok("full table", (await p.getByRole("row").count()) === 9);
  },
];
// A few pages at a time: more than that and the graphics card slows down enough to distort the scroll timing.
const left = [...tasks].reverse();
await Promise.all([1, 2, 3, 4].map(async () => { for (let t; (t = left.shift()); ) await t().catch((e) => ok("task crashed", false, e.message.slice(0, 300))); }));
ok("no page errors", !errors.length, [...new Set(errors)].join(" | ").slice(0, 600));
await b.close();
process.exit(bad ? 1 : 0);
