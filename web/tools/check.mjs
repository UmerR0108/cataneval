// Behaviour check: node tools/check.mjs   (dev server or preview must be running)
import { chromium } from "playwright-core";
const base = process.env.URL ?? "http://localhost:5199/";
const b = await chromium.launch({ channel: "chrome", headless: true, args: ["--use-angle=d3d11"] });
let bad = 0;
const ok = (n, v, x = "") => { if (!v) bad++; console.log(v ? "ok  " : "FAIL", n, x); };
const errors = [];
const open = async (hash, opt = {}) => {
  const p = await (await b.newContext({ viewport: { width: 1440, height: 900 }, ...opt })).newPage();
  p.on("pageerror", (e) => errors.push(e.message)); p.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  await p.goto(base + hash); await p.waitForSelector("canvas"); await p.waitForTimeout(3500);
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
    ok("board labels appear", (await p.locator(".tag").count()) >= 1, `(${await p.locator(".tag").allTextContents()})`);
    await p.getByRole("button", { name: "Next position" }).click(); await p.waitForTimeout(900);
    ok("next position hides answers", (await p.getByText("What the models played").count()) === 0);
    ok("link updates", /pos=pos_(?!0282)/.test(p.url()), p.url().split("#")[1]);
    // Click discs directly on the 3D board.
    await p.goto("about:blank"); await p.goto(base + "#view=positions&pos=pos_0219"); await p.waitForSelector("canvas"); await p.waitForTimeout(4500);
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
    ok("speech bubble on the board", (await p.locator(".bubble").count()) > 0);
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
    ok("drag did not trigger a terrain", await p.evaluate(() => scrollY + innerHeight >= document.documentElement.scrollHeight - 4));
    await p.mouse.move(480, 460); await p.waitForTimeout(400);
    ok("terrain hint on hover", (await p.locator(".tag", { hasText: "see what it explains" }).count()) === 1);
    await p.mouse.click(480, 460); await p.waitForTimeout(500);
    ok("terrain click opens its stop", await p.evaluate(() => scrollY + innerHeight < document.documentElement.scrollHeight - 100));
    const fps = await p.evaluate(() => new Promise((r) => { let n = 0; const t = performance.now(), f = () => { n++; dispatchEvent(new Event("wheel")); performance.now() - t < 3000 ? requestAnimationFrame(f) : r(Math.round(n / 3)); }; f(); }));
    ok("frame rate while moving", fps >= 40, `(${fps} fps on integrated graphics)`);
  },
  async () => { // reduced motion, reading order
    const p = await open("", { reducedMotion: "reduce" });
    ok("one h1", (await p.locator("h1").count()) === 1);
    await p.getByRole("button", { name: "Skip to the board" }).click(); await p.waitForTimeout(1200);
    ok("skip reaches the leaderboard", await p.getByText("Gemini and Opus 5 tie for first").isVisible());
    await p.getByRole("tab", { name: "All numbers" }).click();
    ok("full table", (await p.getByRole("row").count()) === 9);
  },
];
await Promise.all(tasks.map((t) => t().catch((e) => ok("task crashed", false, e.message.slice(0, 300)))));
ok("no page errors", !errors.length, [...new Set(errors)].join(" | ").slice(0, 600));
await b.close();
process.exit(bad ? 1 : 0);
