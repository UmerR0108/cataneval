import { ArrowDown, ArrowLeft, ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { RES_HEX } from "@/lib/data";
import { EXPLORE, STOP_NAMES, TERRAINS, asksForLess, goTo, openMode, setStill, useStore } from "@/lib/store";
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
  const stop = useStore((s) => s.stop), mode = useStore((s) => s.mode);
  const links = [["leaderboard", "Leaderboard"], ["positions", "Positions"], ["replays", "Replays"]] as const;
  return (
    <header className="pointer-events-none fixed inset-x-0 top-0 z-30 flex h-14 items-center justify-between px-2.5 sm:px-6">
      <button onClick={() => goTo(0)} className="pointer-events-auto h-9 rounded-md bg-white px-2 font-heading text-sm sm:px-3 sm:text-base font-bold tracking-tight shadow-sm focus-visible:outline-2">CatanEval</button>
      <nav aria-label="Explore" className="pointer-events-auto flex items-center gap-0.5 rounded-md bg-white p-1 shadow-sm">
        {links.map(([m, label]) => (
          <Button key={m} size="sm" className="max-sm:px-2 max-sm:text-xs" variant={stop === EXPLORE && mode === m ? "default" : "ghost"} aria-current={stop === EXPLORE && mode === m ? "page" : undefined} onClick={() => openMode(m)}>{label}</Button>
        ))}
        <Button size="sm" variant="ghost" className="max-sm:hidden" nativeButton={false} render={<a href="https://github.com/UmerR0108/cataneval" target="_blank" rel="noreferrer" />}>GitHub</Button>
      </nav>
    </header>
  );
}

function Stops() {
  const stop = useStore((s) => s.stop), warm = useStore((s) => !s.ready);
  const on = stop >= 1 && stop < EXPLORE;
  return (
    <nav id="stops" aria-label="Terrain stops" inert={!on} className={cn("absolute bottom-5 left-5 z-20 flex gap-1 rounded-md bg-white p-1 shadow-sm transition-opacity duration-300 max-lg:hidden", on ? "pointer-events-auto visible opacity-100" : warm ? "opacity-[0.01]" : "invisible opacity-0")}>
      {TERRAINS.map((s, i) => (
        <button key={s} onClick={() => goTo(i + 1)} aria-current={stop === i + 1 ? "step" : undefined}
          className={cn("flex items-center gap-2 rounded px-2.5 py-1.5 text-[13px] font-medium text-muted-foreground hover:text-foreground focus-visible:outline-2", stop === i + 1 && "bg-secondary text-foreground")}>
          <i className="size-2.5 rounded-[2px]" style={{ background: RES_HEX[s] }} />{STOP_NAMES[i]}
        </button>
      ))}
    </nav>
  );
}

function Hero() {
  const stop = useStore((s) => s.stop), waiting = useStore((s) => !s.ready && s.queued !== null), direct = useStore((s) => s.queued === EXPLORE && s.cut);
  const on = stop === 0 && !direct, still = useStore((s) => s.still);
  return (
    <>
      <section inert={!on} className={cn("absolute inset-0 flex flex-col items-center px-6 pt-[17svh] text-center transition-[opacity,translate,visibility] duration-700 ease-in", on ? "visible opacity-100" : "invisible -translate-y-6 opacity-0")}>
        <h1 className="max-w-[15ch] font-heading text-[clamp(2.6rem,7.2vw,6.25rem)] leading-[1.02] font-extrabold tracking-[-0.025em] text-[#14303f]">How well do LLMs play Catan?</h1>
        <p className="mt-6 max-w-[46ch] text-lg leading-relaxed text-[#1f3f50] sm:text-xl">CatanEval tests language models on hard Catan decisions, then seats them at one table to trade, talk, and compete.</p>
        <div className="pointer-events-auto mt-8 flex flex-wrap justify-center gap-3">
          <Button size="lg" className="h-11 px-5 text-base" onClick={() => goTo(1)}>Fly down <ArrowDown /></Button>
          <Button size="lg" variant="outline" className="h-11 border-transparent px-5 text-base" onClick={() => openMode("leaderboard")}>Skip to the board</Button>
        </div>
        {(asksForLess || still) && <button className="pointer-events-auto mt-5 rounded px-2 py-1 text-[15px] text-[#1f3f50] underline underline-offset-4 hover:text-[#14303f] focus-visible:outline-2" onClick={() => setStill(!still)}>{still ? "Turn on camera flights" : "Prefer less motion? Turn off camera flights"}</button>}
      </section>
      <p role="status" className={cn("absolute inset-x-0 bottom-8 text-center text-[15px] font-medium text-[#14303f] transition-opacity", waiting ? "opacity-100" : "opacity-0")}>{waiting ? "Setting up the board" : ""}</p>
    </>
  );
}

export function Story() {
  const landed = useStore((s) => s.landed);
  // Painted once, practically invisible, while loading: the first paint of a card would otherwise interrupt a flight.
  const warm = useStore((s) => !s.ready);
  return (
    <>
      <Hero />
      <Stops />
      {warm && <div aria-hidden className="absolute bottom-24 left-6 space-y-2 opacity-[0.01]"><div className="bubble bubble-lg" style={{ borderColor: "#2f659f" }}>Offer</div><div className="tag tag-stack"><b>1</b>Tag</div><div className="tag tag-yes">Tag <b>x</b></div><div className="tag tag-seat"><i style={{ background: "#b23a30" }} />Tag</div></div>}
      {COPY.map((c, i) => {
        const on = landed === i + 1;
        return (
          <article key={c.title} id={`card-${i + 1}`} inert={!on} aria-labelledby={`t-${i}`}
            className={cn("absolute inset-x-4 bottom-4 max-h-[46svh] overflow-y-auto rounded-lg bg-white shadow-lg transition-[opacity,visibility] sm:inset-x-6 sm:bottom-6 side:inset-x-auto side:top-1/2 side:right-4 side:bottom-auto side:max-h-[min(80svh,calc(100svh-8rem))] side:w-[clamp(270px,32vw,370px)] side:-translate-y-1/2 xl:right-12",
              on ? "pointer-events-auto visible opacity-100 duration-500" : warm ? "visible opacity-[0.01]" : "invisible opacity-0 duration-200")}>
            <div className="h-2" style={{ background: RES_HEX[TERRAINS[i]] }} />
            <div className="p-5 sm:p-6">
              <h2 id={`t-${i}`} className="font-heading text-2xl leading-tight font-bold sm:text-[1.7rem]">{c.title}</h2>
              {c.body.map((p) => <p key={p} className="mt-3 text-[15px] leading-relaxed text-muted-foreground sm:text-base">{p}</p>)}
              <div className="mt-5 flex items-center justify-between">
                <Button variant="ghost" size="sm" className="-ml-2.5" onClick={() => goTo(i)}><ArrowLeft /> Back</Button>
                <Button size="sm" onClick={() => (i === 5 ? openMode("leaderboard") : goTo(i + 2))}>{i === 5 ? "Explore the board" : STOP_NAMES[i + 1]} <ArrowRight /></Button>
              </div>
            </div>
          </article>
        );
      })}
    </>
  );
}
