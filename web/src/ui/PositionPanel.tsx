import { ChevronLeft, ChevronRight } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { PHASES, cap, pct, plainMove, type Data, type ModelPick, type Move } from "@/lib/data";
import { useStore } from "@/lib/store";
import { cn } from "@/lib/utils";
import { Dot, Hand } from "./bits";

function verdict(m: ModelPick) {
  if (!m.valid) return { v: "destructive" as const, t: "No usable answer" };
  if (m.tied_best) return { v: "default" as const, t: "Tied for best" };
  return { v: m.blunder ? ("destructive" as const) : ("secondary" as const), t: `${m.blunder ? "Blunder: " : ""}${pct(Math.max(0, m.crossfit_loss))} lost` };
}
/** The exam labels carry tile notes in brackets; keep them, but quieter than the move itself. */
function Label({ text }: { text: string }) {
  const { head, note } = plainMove(text);
  return <>{head}{note && <span className="block text-[13px] text-muted-foreground">{note}</span>}</>;
}

export function PositionPanel({ data }: { data: Data }) {
  const { posIdx, set, guess, shown, focusMove, hoverMove } = useStore();
  const [phase, setPhase] = useState("all");
  const pos = data.positions[posIdx], mine = pos.moves.find((m) => m.move_number === guess[pos.id]), open = !!shown[pos.id];
  const list = data.positions.map((p, i) => ({ p, i })).filter(({ p }) => phase === "all" || p.phase === phase);
  const at = list.findIndex((x) => x.i === posIdx);
  const show = (i: number) => set({ posIdx: i, hoverMove: null, focusMove: null });
  const step = (d: number) => show(list[(at + d + list.length) % list.length].i);
  const moves = open ? [...pos.moves].sort((a, b) => a.rank - b.rank) : [...pos.moves].sort((a, b) => a.move_number - b.move_number);
  const picks = (n: number) => pos.models.filter((m) => m.valid && m.chosen_move === n).map((m) => m.label);
  const me = pos.state.players.find((p) => p.color === pos.active_color)!;
  const phaseItems = [{ value: "all", label: `All decisions (${data.positions.length})` }, ...Object.entries(PHASES).map(([value, l]) => ({ value, label: `${l} (${data.positions.filter((p) => p.phase === value).length})` }))];
  return (
    <div className="p-5">
      <div className="flex items-center justify-between gap-2">
        <Select items={phaseItems} value={phase} onValueChange={(v) => { setPhase(v as string); const f = data.positions.findIndex((p) => v === "all" || p.phase === v); if (v !== "all") show(f); }}>
          <SelectTrigger aria-label="Kind of decision" className="min-w-0 flex-1 sm:max-w-56"><SelectValue /></SelectTrigger>
          <SelectContent>{phaseItems.map((x) => <SelectItem key={x.value} value={x.value}>{x.label}</SelectItem>)}</SelectContent>
        </Select>
        <div className="flex shrink-0 items-center gap-1">
          <Button size="icon" variant="outline" aria-label="Previous position" onClick={() => step(-1)}><ChevronLeft /></Button>
          <span className="min-w-14 text-center text-sm tabular-nums">{at + 1} of {list.length}</span>
          <Button size="icon" variant="outline" aria-label="Next position" onClick={() => step(1)}><ChevronRight /></Button>
        </div>
      </div>

      <h2 className="mt-5 font-heading text-2xl font-bold">What would you play?</h2>
      <p className="mt-2 flex flex-wrap items-center gap-x-1.5 text-[15px] text-muted-foreground">You are <Dot seat={pos.active_color} /><b className="font-semibold text-foreground">{cap(pos.active_color)}</b> on turn {pos.turn}, with {me.actual_vp} {me.actual_vp === 1 ? "point" : "points"}. {pos.moves.length} legal moves.</p>
      <div className="mt-3 space-y-1.5 rounded-md bg-secondary p-3">
        {pos.state.players.map((p) => (
          <div key={p.color} className="flex items-center gap-2 text-sm"><Dot seat={p.color} /><span className="w-14 font-medium">{cap(p.color)}</span>
            {p.hand ? <Hand hand={p.hand} /> : <span className="text-muted-foreground">{p.hand_total} {p.hand_total === 1 ? "card" : "cards"}{p.dev_cards ? `, ${p.dev_cards} development` : ""}{p.knights ? `, ${p.knights} knights` : ""}</span>}
            <span className="whitespace-nowrap ml-auto tabular-nums">{p.actual_vp ?? p.vp} VP</span></div>
        ))}
      </div>

      {!open ? (
        <div className="mt-4">
          <Button className="h-10 w-full" onClick={() => set({ shown: { ...shown, [pos.id]: true } })}>{mine ? "Check my move" : "Show the answers"}</Button>
          <p className="mt-2 text-[13px] text-muted-foreground">{mine ? "Your pick is on the board. You can still change it." : "Choose a move on the board or from the list first, if you want to play along."}</p>
        </div>
      ) : (
        <div className="mt-4 rounded-md border p-4">
          {mine ? (
            <p className="text-[15px] leading-relaxed">{mine.tied_best ? <><b>Good move.</b> It wins {pct(mine.win_prob, false, 0)} of playouts, which is the best or statistically tied with it.</> : <><b>Your move wins {pct(mine.win_prob, false, 0)} of playouts.</b> The best one wins {pct(pos.best_win_prob, false, 0)}. You ranked {mine.rank} of {pos.moves.length}.</>}</p>
          ) : <p className="text-[15px]">The best move wins <b>{pct(pos.best_win_prob, false, 0)}</b> of playouts. A random one wins {pct(pos.mean_win_prob, false, 0)}.</p>}
          <p className="mt-1 text-[13px] text-muted-foreground">Taller columns on the board win more often. Green ones are tied for best.</p>
        </div>
      )}

      {open && (
        <>
          <h3 className="mt-6 font-heading text-lg font-bold">What the models played</h3>
          <div className="mt-2 divide-y border-y">
            {pos.models.map((m) => {
              const v = verdict(m);
              return (
                <details key={m.key} className="group py-2.5" onToggle={(e) => { if (e.currentTarget.open && m.valid) set({ focusMove: m.chosen_move }); }}>
                  <summary className="cursor-pointer list-none rounded focus-visible:outline-2">
                    <span className="flex items-center justify-between gap-2"><b className="font-semibold">{m.label}</b><Badge variant={v.v}>{v.t}</Badge></span>
                    <span className="mt-0.5 block text-sm">{m.valid ? <Label text={m.chosen_label} /> : "The reply hit its length limit before naming a move."}</span>
                    <span className="mt-1 block text-[13px] text-primary underline underline-offset-2 group-open:hidden">Read its answer</span>
                  </summary>
                  <p className="scroller mt-2 max-h-64 overflow-y-auto rounded-md bg-secondary p-3 text-sm leading-relaxed whitespace-pre-wrap">{m.reasoning || (m.key === "value_fn" ? "This bot scores each move with a fixed formula, so it has no explanation." : "The reply was empty.")}</p>
                </details>
              );
            })}
          </div>
        </>
      )}

      <h3 className="mt-6 font-heading text-lg font-bold">{open ? "Every legal move, best first" : "Legal moves"}</h3>
      <ul className="mt-2">
        {moves.map((m: Move) => {
          const on = (hoverMove ?? focusMove ?? guess[pos.id]) === m.move_number, who = open ? picks(m.move_number) : [];
          return (
            <li key={m.move_number}>
              <button aria-pressed={guess[pos.id] === m.move_number}
                onMouseEnter={() => set({ hoverMove: m.move_number })} onMouseLeave={() => set({ hoverMove: null })} onFocus={() => set({ hoverMove: m.move_number })} onBlur={() => set({ hoverMove: null })}
                onClick={() => set(open ? { focusMove: m.move_number } : { guess: { ...guess, [pos.id]: m.move_number } })}
                className={cn("flex w-full items-start gap-3 rounded-md px-2 py-2 text-left text-sm focus-visible:outline-2", on ? "bg-accent" : "hover:bg-secondary")}>
                <span className="min-w-0 flex-1"><Label text={m.label} />
                  {(who.length > 0 || guess[pos.id] === m.move_number) && <span className="mt-1 flex flex-wrap gap-1">{guess[pos.id] === m.move_number && <Badge>Your pick</Badge>}{who.map((w) => <Badge key={w} variant="outline">{w}</Badge>)}</span>}
                </span>
                {open && <span className="w-20 shrink-0 text-right"><span className={cn("font-semibold tabular-nums", m.tied_best && "text-good")} title={`± ${pct(m.se)} standard error`}>{pct(m.win_prob)}</span>
                  <span className="mt-1 block h-1.5 rounded-[1px] bg-secondary"><span className="block h-full rounded-[1px]" style={{ width: `${(m.win_prob / Math.max(pos.best_win_prob, 0.01)) * 100}%`, background: m.tied_best ? "#3f7d56" : "#8fa3ae" }} /></span></span>}
              </button>
            </li>
          );
        })}
      </ul>
      <p className="mt-4 text-[13px] leading-relaxed text-muted-foreground">36 of the 300 positions are shown, picked for big differences between moves, so they are harder than average. The rest stay private to keep the answer key out of training data.</p>
    </div>
  );
}
