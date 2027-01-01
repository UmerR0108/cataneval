import { Minus, Plus, RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { Data } from "@/lib/data";
import { EXPLORE, goTo, live, useStore } from "@/lib/store";
import { cn } from "@/lib/utils";
import { LeaderboardPanel } from "./LeaderboardPanel";
import { PositionPanel } from "./PositionPanel";
import { ReplayBar, ReplayPanel } from "./ReplayPanel";

export function Explorer({ data }: { data: Data }) {
  const mode = useStore((s) => s.mode), on = useStore((s) => s.landed === EXPLORE);
  return (
    <section aria-label="Explore the board" inert={!on} className={cn("absolute inset-0 grid transition-[opacity,visibility] duration-500", on ? "visible opacity-100" : "invisible opacity-0", "h-full grid-rows-[50svh_1fr] side:grid-cols-[1fr_clamp(300px,42vw,460px)] side:grid-rows-1")}>
      <div className="relative flex min-w-0 flex-col justify-end p-3 sm:p-5">
        <div className="pointer-events-auto absolute top-16 left-2.5 flex flex-col gap-1 rounded-md bg-white p-1 shadow-sm sm:left-5">
          <Button size="icon-sm" variant="ghost" aria-label="Zoom in" onClick={() => live.controls?.zoom(0.8)}><Plus /></Button>
          <Button size="icon-sm" variant="ghost" aria-label="Zoom out" onClick={() => live.controls?.zoom(1.25)}><Minus /></Button>
          <Button size="icon-sm" variant="ghost" aria-label="Reset view" onClick={() => live.controls?.reset()}><RotateCcw /></Button>
        </div>
        {mode === "replays" ? <ReplayBar data={data} /> : (
          <p className="self-start select-none rounded-md bg-white px-3 py-1.5 text-[13px] text-muted-foreground shadow-sm max-lg:hidden">
            {mode === "leaderboard" ? "Drag to spin, scroll to zoom. Click a terrain to see what it explains." : "Drag to spin, scroll to zoom. Point at a disc to preview that move, and click to choose it."}
          </p>
        )}
      </div>
      <div id="explore-panel" className="scroller pointer-events-auto min-h-0 overflow-y-auto bg-white shadow-xl side:pt-14">
        {mode === "leaderboard" && <LeaderboardPanel lb={data.lb} />}
        {mode === "positions" && <PositionPanel data={data} />}
        {mode === "replays" && <ReplayPanel data={data} />}
        <div className="border-t px-5 py-4 text-[13px] text-muted-foreground">
          <button className="underline underline-offset-2 hover:text-foreground" onClick={() => goTo(1)}>Take the tour again</button>
        </div>
      </div>
    </section>
  );
}
