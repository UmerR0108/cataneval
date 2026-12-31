import { ArrowDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { RES_HEX } from "@/lib/data";
import { EXPLORE, SECTION_VH, STOPS, STOP_NAMES, goToSection, openMode, useStore } from "@/lib/store";
import { cn } from "@/lib/utils";

const COPY: { title: string; body: string[] }[] = [
  { title: "300 decisions to get right", body: ["Whole games are slow and full of luck. So the exam freezes 300 moments from four-player games and asks each model for a single move.", "Every log here is one of those moments, stacked by the kind of decision it asks for."] },
  { title: "Every move, played out 128 times", body: ["To score a move, a bot plays the rest of the game 128 times from that point and counts the wins.", "These walls are the three legal roads in one exam position. Each red brick is a playout that was won."] },
  { title: "The score is gain over random", body: ["If you followed this model instead of picking a legal move blindly, how much more often would you win?", "Taller wheat means a bigger gain, in percentage points of win chance. The random player ends up near zero, as it should."] },
  { title: "Which gaps are real", body: ["Each track measures the gap between two players. The ore covers the range where the true gap probably lies, with 95% confidence.", "If the ore reaches the red gate at zero, the exam can't tell those two apart."] },
  { title: "Then they sit down and trade", body: ["In the arena, four players finish a whole game together. They make offers, counter them, talk, and keep private notes.", "The sheep are reading real lines from the first recorded game."] },
  { title: "What stays hidden", body: ["Models never see other players' cards. The playouts don't peek either: each one deals the unseen cards again.", "Some answers are still hidden from us too. The mixed table has played only four games, which is far too few to rank anyone."] },
];

export function Header() {
  const { section, mode } = useStore();
  const links = [["leaderboard", "Leaderboard"], ["positions", "Positions"], ["replays", "Replays"]] as const;
  return (
    <header className="pointer-events-none fixed inset-x-0 top-0 z-30 flex h-14 items-center justify-between px-2.5 sm:px-6">
      <button onClick={() => goToSection(0)} className="pointer-events-auto h-9 rounded-md bg-white px-2 font-heading text-sm sm:px-3 sm:text-base font-bold tracking-tight shadow-sm focus-visible:outline-2">CatanEval</button>
      <nav aria-label="Explore" className="pointer-events-auto flex items-center gap-0.5 rounded-md bg-white p-1 shadow-sm">
        {links.map(([m, label]) => (
          <Button key={m} size="sm" className="max-sm:px-2 max-sm:text-xs" variant={section >= EXPLORE && mode === m ? "default" : "ghost"} aria-current={section >= EXPLORE && mode === m ? "page" : undefined} onClick={() => openMode(m)}>{label}</Button>
        ))}
        <Button size="sm" variant="ghost" className="max-sm:hidden" nativeButton={false} render={<a href="https://github.com/UmerR0108/cataneval" target="_blank" rel="noreferrer" />}>GitHub</Button>
      </nav>
    </header>
  );
}

function Stops() {
  const section = useStore((s) => s.section);
  if (section < 1 || section >= EXPLORE) return null;
  return (
    <nav aria-label="Terrain stops" className="pointer-events-auto fixed bottom-5 left-5 z-20 flex gap-1 rounded-md bg-white p-1 shadow-sm max-lg:hidden">
      {STOPS.map((s, i) => (
        <button key={s} onClick={() => goToSection(i + 2)} aria-current={section === i + 2 ? "step" : undefined}
          className={cn("flex items-center gap-2 rounded px-2.5 py-1.5 text-[13px] font-medium text-muted-foreground hover:text-foreground focus-visible:outline-2", section === i + 2 && "bg-secondary text-foreground")}>
          <i className="size-2.5 rounded-[2px]" style={{ background: RES_HEX[s] }} />{STOP_NAMES[i]}
        </button>
      ))}
    </nav>
  );
}

export function Story() {
  const h = { height: `${SECTION_VH * 100}svh` };
  return (
    <>
      <Stops />
      <section id="section-0" style={h} className="pointer-events-auto">
        <div className="sticky top-0 flex h-svh flex-col items-center px-6 pt-[17svh] text-center" style={{ opacity: "var(--hero, 1)" }}>
          <h1 className="max-w-[15ch] font-heading text-[clamp(2.6rem,7.2vw,6.25rem)] leading-[1.02] font-extrabold tracking-[-0.025em] text-[#14303f]">How well do LLMs play Catan?</h1>
          <p className="mt-6 max-w-[46ch] text-lg leading-relaxed text-[#1f3f50] sm:text-xl">CatanEval tests language models on hard Catan decisions, then seats them at one table to trade, talk, and compete.</p>
          <div className="mt-8 flex flex-wrap justify-center gap-3">
            <Button size="lg" className="h-11 px-5 text-base" onClick={() => goToSection(1, false)}>Fly down <ArrowDown /></Button>
            <Button size="lg" variant="outline" className="h-11 border-transparent px-5 text-base" onClick={() => openMode("leaderboard")}>Skip to the board</Button>
          </div>
        </div>
      </section>
      <section id="section-1" style={h} className="pointer-events-auto">
        <div className="sticky top-0 flex h-svh items-end p-4 sm:p-6 lg:items-center lg:justify-end lg:pr-12">
          <div className="w-full rounded-lg bg-white p-6 shadow-lg lg:w-[370px]">
            <h2 className="font-heading text-[1.7rem] leading-tight font-bold">The whole test is on this island</h2>
            <p className="mt-3 text-base leading-relaxed text-muted-foreground">Each terrain shows how one part of CatanEval works. Keep scrolling to visit all six. After that, the board is yours to spin and explore.</p>
          </div>
        </div>
      </section>
      {COPY.map((c, i) => (
        <section key={c.title} id={`section-${i + 2}`} style={h} className="pointer-events-auto" aria-labelledby={`t-${i}`}>
          <div className="sticky top-0 flex h-svh items-end p-4 sm:p-6 lg:items-center lg:justify-end lg:pr-12">
            <article className="w-full overflow-hidden rounded-lg bg-white shadow-lg lg:w-[370px]">
              <div className="h-2" style={{ background: RES_HEX[STOPS[i]] }} />
              <div className="p-5 sm:p-6">
                <h2 id={`t-${i}`} className="font-heading text-2xl leading-tight font-bold sm:text-[1.7rem]">{c.title}</h2>
                {c.body.map((p) => <p key={p} className="mt-3 text-[15px] leading-relaxed text-muted-foreground sm:text-base">{p}</p>)}
              </div>
            </article>
          </div>
        </section>
      ))}
    </>
  );
}
