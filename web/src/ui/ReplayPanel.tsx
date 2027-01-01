import { ChevronFirst, ChevronLeft, ChevronRight, Pause, Play } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Slider } from "@/components/ui/slider";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { agent, cap, resText, type Data, type Game, type GameEvent, type Step, type Trade } from "@/lib/data";
import { EXPLORE, useStore } from "@/lib/store";
import { cn } from "@/lib/utils";
import { Dot, Hand } from "./bits";

const AWARD: Record<string, string> = { longest_road: "Longest Road", largest_army: "Largest Army" };
const nameOf = (g: Game, c: string) => agent(g.seats.find((s) => s.color === c)!.agent).name;
const tidy = (s: string) => s.replace(/\b(RED|BLUE|ORANGE|WHITE|WOOD|BRICK|SHEEP|WHEAT|ORE|DESERT)\b/g, (m) => (/RED|BLUE|ORANGE|WHITE/.test(m) ? cap(m) : m.toLowerCase())).replace(/ — /g, ", ").replace(" → ", " for ").replace(/ at n\d+/, "").replace(/ n\d+ to/, " a settlement to").replace(/ \d+–\d+$/, "");

function detail(ev: GameEvent) {
  const out: string[] = [];
  if (ev.type === "ROLL" && ev.dice![2] !== 7 && !Object.keys(ev.gains ?? {}).length) out.push("Nobody collects.");
  if (ev.type === "CONFIRM_TRADE") out.push(`${resText(ev.give)} for ${resText(ev.ask)}.`);
  if (ev.type === "DISCARD") out.push(`Loses ${resText(ev.cards)}.`);
  if (ev.type === "BUY_DEVELOPMENT_CARD") out.push(`Draws ${ev.card}.`);
  if (ev.type === "MOVE_ROBBER") out.push(ev.stolen ? `Steals 1 ${ev.stolen.toLowerCase()} from ${cap(ev.victim!)}.` : "Nothing to steal.");
  for (const [c, m] of Object.entries(ev.gains ?? {})) out.push(`${cap(c)} gets ${resText(m)}.`);
  for (const a of ev.awards ?? []) out.push(a.color ? `${cap(a.color)} takes ${AWARD[a.award]}${a.from ? ` from ${cap(a.from)}` : ""}.` : `${cap(a.from!)} loses ${AWARD[a.award]}.`);
  return out.join(" ");
}

const PIPS: Record<number, [number, number][]> = { 1: [[1, 1]], 2: [[0, 0], [2, 2]], 3: [[0, 0], [1, 1], [2, 2]], 4: [[0, 0], [2, 0], [0, 2], [2, 2]], 5: [[0, 0], [2, 0], [1, 1], [0, 2], [2, 2]], 6: [[0, 0], [2, 0], [0, 1], [2, 1], [0, 2], [2, 2]] };
const Die = ({ n, red }: { n: number; red?: boolean }) => <svg viewBox="0 0 24 24" className="size-8" aria-hidden><rect x="1" y="1" width="22" height="22" rx="4" fill={red ? "#a8352b" : "#e2b957"} />{PIPS[n].map(([x, y]) => <circle key={`${x}${y}`} cx={6.5 + x * 5.5} cy={6.5 + y * 5.5} r="2" fill={red ? "#fff" : "#4a2f10"} />)}</svg>;

/** What just happened, plus the playback controls. Sits over the board. */
export function ReplayBar({ data }: { data: Data }) {
  const { gameIdx, stepIdx, playing, speed, go, set } = useStore();
  const g = data.games[gameIdx], step = g.steps[stepIdx], ev = step.event, last = g.steps.length - 1;
  useEffect(() => {
    if (!playing) return;
    const words = (step.talk ?? []).reduce((n, t) => n + t.msg.length, 0);
    const t = setTimeout(() => go(stepIdx + 1, 1), speed + Math.min(4200, words * 16) * (speed / 1150));
    return () => clearTimeout(t);
  }, [playing, stepIdx, speed, go, step]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const s = useStore.getState(), t = e.target as HTMLElement;
      if (s.stop < EXPLORE || s.mode !== "replays" || t.closest("input,select,textarea,[role=slider],[role=tab],[role=combobox],[role=option]")) return;
      if (e.key === " " && !t.closest("button,a,summary")) s.set({ playing: !s.playing });
      else if (e.key === "ArrowRight") s.go(s.stepIdx + 1, 1);
      else if (e.key === "ArrowLeft") s.go(s.stepIdx - 1, -1);
      else return;
      e.preventDefault();
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, []);
  const nextOffer = g.trades.find((t) => t.step > stepIdx), more = detail(ev), rate = speed === 1150 ? "1" : speed > 1150 ? "0.6" : speed === 640 ? "1.8" : "3.4";
  return (
    <div className="pointer-events-auto @container w-full max-w-3xl self-center rounded-lg bg-white p-3 shadow-lg sm:p-4">
      <div className="flex min-h-12 items-start gap-3">
        <div className="min-w-0 flex-1" aria-live={playing ? "off" : "polite"}>
          <p className="text-[13px] text-muted-foreground">{step.setup ? "Setup" : `Turn ${step.turn}`}, {nameOf(g, step.active_color)} to play</p>
          <p className="flex flex-wrap items-center gap-x-2 text-[15px] font-semibold"><Dot seat={ev.color} />{tidy(ev.label)}{more && <span className="font-normal text-muted-foreground @max-lg:hidden">{more}</span>}</p>
        </div>
        {step.dice_roll && <div className="flex items-center gap-1.5" role="img" aria-label={`Rolled ${step.dice_roll[2]}`}><Die n={step.dice_roll[0]} red /><Die n={step.dice_roll[1]} /></div>}
      </div>
      <Slider className="my-3" aria-label="Replay position" min={0} max={last} value={[stepIdx]} onValueChange={(v) => { set({ playing: false }); go(Array.isArray(v) ? v[0] : (v as number), 0); }} />
      <div className="flex items-center gap-1.5">
        <Button size="icon" variant="ghost" aria-label="Back to the start" onClick={() => { set({ playing: false }); go(0); }}><ChevronFirst /></Button>
        <Button size="icon" variant="ghost" aria-label="Previous step" onClick={() => go(stepIdx - 1, -1)}><ChevronLeft /></Button>
        <Button className="w-22" onClick={() => { if (!playing && stepIdx === last) go(0); set({ playing: !playing }); }}>{playing ? <><Pause /> Pause</> : <><Play /> Play</>}</Button>
        <Button size="icon" variant="ghost" aria-label="Next step" onClick={() => go(stepIdx + 1, 1)}><ChevronRight /></Button>
        <Button variant="outline" className="@max-[480px]:hidden" disabled={!nextOffer} onClick={() => nextOffer && go(nextOffer.step, 1)}>Next trade offer</Button>
        <Button variant="ghost" aria-label={`Playback speed ${rate} times. Change speed`} onClick={() => set({ speed: speed > 1150 ? 1150 : speed === 1150 ? 640 : speed === 640 ? 340 : 1900 })}>{rate}x</Button>
        <span className="ml-auto whitespace-nowrap text-[13px] text-muted-foreground tabular-nums">{stepIdx} of {last}</span>
      </div>
    </div>
  );
}

export function ReplayPanel({ data }: { data: Data }) {
  const { gameIdx, stepIdx, set, dir } = useStore();
  const g = data.games[gameIdx], step = g.steps[stepIdx], prev = dir > 0 && stepIdx ? g.steps[stepIdx - 1] : null, over = stepIdx === g.steps.length - 1;
  const items = data.games.map((x, i) => ({ value: String(i), label: `${agent(x.winner_agent).short} wins in ${x.turns} turns (${x.suite})` }));
  const partial = g.run_games_completed < g.run_games_planned;
  const off = [!g.features.counter_offers && "counter-offers", !g.features.chat && "table talk", !g.features.notes && "private notes"].filter(Boolean) as string[];
  return (
    <div className="p-5">
      <Select items={items} value={String(gameIdx)} onValueChange={(v) => set({ gameIdx: Number(v), stepIdx: 0, playing: false, dir: 0 })}>
        <SelectTrigger aria-label="Choose a game" className="w-full"><SelectValue /></SelectTrigger>
        <SelectContent>{items.map((x) => <SelectItem key={x.value} value={x.value}>{x.label}</SelectItem>)}</SelectContent>
      </Select>
      <p className="mt-2 text-[13px] leading-relaxed text-muted-foreground">
        {g.total_trades_offered} offers led to {g.total_trades_completed} deals. It cost ${g.total_cost_usd.toFixed(2)} in cash{g.total_list_equiv_cost_usd ? `, plus about $${g.total_list_equiv_cost_usd.toFixed(2)} of plan usage` : ""}.
        {partial ? ` Exported after ${g.run_games_completed} of ${g.run_games_planned} games in this run.` : ""}{off.length ? ` This run had no ${new Intl.ListFormat("en", { type: "disjunction" }).format(off)}.` : ""} One game says little about which model is stronger.
      </p>
      <ul className="mt-4 divide-y border-y">
        {g.seats.map((s) => {
          const p = step.state.players.find((x) => x.color === s.color)!, was = prev?.state.players.find((x) => x.color === s.color);
          const turn = step.active_color === s.color, hidden = (p.actual_vp ?? p.vp) - p.vp;
          return (
            <li key={s.color} className={cn("px-2 py-2.5", turn && "bg-accent")}>
              <div className="flex items-center gap-2"><Dot seat={s.color} /><b className="font-semibold">{agent(s.agent).name}</b>{over && s.won && <Badge>Winner</Badge>}<span className="ml-auto font-heading text-lg leading-none font-bold tabular-nums">{p.actual_vp}<span className="ml-1 font-sans text-xs font-normal text-muted-foreground">VP</span></span></div>
              <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-muted-foreground"><Hand hand={p.hand ?? [0, 0, 0, 0, 0]} prev={was?.hand} /><span>{step.deals[s.color]} {step.deals[s.color] === 1 ? "deal" : "deals"}</span>{p.knights > 0 && <span>{p.knights} {p.knights === 1 ? "knight" : "knights"}</span>}{p.dev_cards > 0 && <span>{p.dev_cards} dev</span>}{hidden > 0 && <span className="text-warn">{hidden} VP hidden</span>}{p.longest_road && <span className="font-medium text-foreground">Longest Road</span>}{p.largest_army && <span className="font-medium text-foreground">Largest Army</span>}</div>
            </li>
          );
        })}
      </ul>
      <VPChart g={g} />
      <Tabs defaultValue="turn" className="mt-5">
        <TabsList className="w-full"><TabsTrigger value="turn">This turn</TabsTrigger><TabsTrigger value="notes">Private notes</TabsTrigger><TabsTrigger value="trades">All trades</TabsTrigger></TabsList>
        <TabsContent value="turn"><TurnFeed g={g} step={step} /></TabsContent>
        <TabsContent value="notes"><Notes g={g} at={stepIdx} /></TabsContent>
        <TabsContent value="trades"><Ledger g={g} /></TabsContent>
      </Tabs>
    </div>
  );
}

function VPChart({ g }: { g: Game }) {
  const { stepIdx, go } = useStore();
  const W = 420, H = 130, l = 20, b = 20, n = g.steps.length - 1, top = Math.max(10, ...g.seats.map((s) => s.final_vp)) + 0.5;
  const X = (i: number) => l + (i / n) * (W - l - 6), Y = (v: number) => H - b - (v / top) * (H - b - 6);
  const paths = useMemo(() => g.seats.map((s, k) => {
    let d = "", last: number | null = null;
    g.steps.forEach((st, i) => {
      const v = st.state.players.find((p) => p.color === s.color)!.actual_vp!;
      if (v === last) return;
      const y = (Y(v) + (k - 1.5) * 1.5).toFixed(1);
      d += last === null ? `M${X(i).toFixed(1)},${y}` : `H${X(i).toFixed(1)}V${y}`;
      last = v;
    });
    return { d: `${d}H${W - 6}`, s };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }), [g]);
  return (
    <figure className="mt-4">
      <figcaption className="text-[13px] text-muted-foreground">Victory points over the game, including hidden ones. Click to jump.</figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} className="mt-1 w-full cursor-pointer" role="img" aria-label="Victory points over time for each player" onClick={(e) => { const r = e.currentTarget.getBoundingClientRect(); go(Math.round((((e.clientX - r.left) / r.width) * W - l) / (W - l - 6) * n)); }}>
        {[0, 5, 10].map((v) => <g key={v}><line x1={l} x2={W - 6} y1={Y(v)} y2={Y(v)} stroke={v === 10 ? "#8ea1ac" : "#dde5e9"} /><text x={l - 5} y={Y(v) + 4} textAnchor="end" fontSize="11" fill="#566a76">{v}</text></g>)}
        {g.trades.filter((t) => t.deal_step !== undefined).map((t) => <line key={t.id} x1={X(t.deal_step!)} x2={X(t.deal_step!)} y1={H - b + 4} y2={H - b + 11} stroke="#2f6b47" strokeWidth="2" />)}
        {paths.map(({ d, s }) => <path key={s.color} d={d} fill="none" stroke={`var(--seat-${s.color.toLowerCase()})`} strokeWidth={s.won ? 2.8 : 1.7} />)}
        <line x1={X(stepIdx)} x2={X(stepIdx)} y1={2} y2={H - b + 12} stroke="#1b2d38" strokeWidth="1.4" />
      </svg>
      <p className="text-[13px] text-muted-foreground">Green ticks are completed trades.</p>
    </figure>
  );
}

const Quote = ({ children }: { children: string }) => <span className="mt-1 block leading-relaxed">“{children}”</span>;

/** Shows only what has happened by `at`, so the replay never gives away an outcome early. */
function TradeCard({ g, t, at }: { g: Game; t: Trade; at: number }) {
  const answered = at > t.step, settled = at >= t.end_step, done = settled && t.deal_step !== undefined, close = g.steps[t.end_step];
  const status = !answered ? "Waiting for answers" : !settled ? "Deciding" : done ? `${t.resolution === "counter" ? "Counter accepted" : "Deal"} with ${cap(t.partner!)}` : t.resolution === "cancel" ? "Walked away" : "No takers";
  return (
    <div className="my-2 rounded-md border p-3 text-sm">
      <div className="flex items-center justify-between gap-2"><span className="flex items-center gap-2"><Dot seat={t.offerer} /><b className="font-semibold">{nameOf(g, t.offerer)}</b></span><Badge variant={done ? "default" : "secondary"}>{status}</Badge></div>
      <p className="mt-1.5">Gives <b>{resText(t.give)}</b>, wants <b>{resText(t.ask)}</b></p>
      {t.message && <Quote>{t.message}</Quote>}
      {answered && t.responses.map((r) => (
        <div key={r.responder} className="mt-2 border-l-4 pl-2.5" style={{ borderColor: `var(--seat-${r.responder.toLowerCase()})` }}><b className="font-semibold">{nameOf(g, r.responder)}</b> {r.auto_rejected ? "can't pay" : { accept: "accepts", reject: "declines", counter: "counters" }[r.decision]}{r.decision === "counter" && <>: gives <b>{resText(r.counter_give)}</b> for <b>{resText(r.counter_ask)}</b></>}{r.message && <Quote>{r.message}</Quote>}</div>
      ))}
      {done && t.resolution === "counter" && <p className="mt-2 text-good">Final terms: gave <b>{resText(t.executed_give)}</b>, got <b>{resText(t.executed_ask)}</b></p>}
      {settled && close.event.type !== "TRADE_RESPONSES" && close.talk?.map((m, i) => <Quote key={i}>{m.msg}</Quote>)}
    </div>
  );
}

function TurnFeed({ g, step }: { g: Game; step: Step }) {
  const go = useStore((s) => s.go), cur = step.idx, ref = useRef<HTMLUListElement>(null);
  return (
    <ul ref={ref} className="space-y-0.5">
      {g.steps.filter((s) => s.turn === step.turn && s.setup === step.setup && s.idx <= cur).map((s) => {
        const next = g.steps[s.idx + 1], card = s.event.trade !== undefined && (s.idx === cur || !next || next.event.trade !== s.event.trade);
        return (
          <li key={s.idx}>
            <button onClick={() => go(s.idx)} aria-current={s.idx === cur ? "step" : undefined} className={cn("flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-sm hover:bg-secondary focus-visible:outline-2", s.idx === cur && "bg-accent font-medium")}><Dot seat={s.event.color} />{tidy(s.event.label)}</button>
            {card && <TradeCard g={g} t={g.trades[s.event.trade!]} at={cur} />}
            {s.talk?.filter((m) => !m.event.startsWith("trade_")).map((m, i) => <p key={i} className="my-2 border-l-4 pl-2.5 text-sm" style={{ borderColor: `var(--seat-${m.speaker.toLowerCase()})` }}><b className="font-semibold">{nameOf(g, m.speaker)}</b><Quote>{m.msg}</Quote></p>)}
          </li>
        );
      })}
    </ul>
  );
}

function Notes({ g, at }: { g: Game; at: number }) {
  const go = useStore((s) => s.go);
  if (!g.features.notes) return <p className="py-3 text-sm text-muted-foreground">Models had no private notepad in this run.</p>;
  const latest: Record<string, { text: string; step: number }> = {};
  for (let i = 0; i <= at; i++) for (const [c, text] of Object.entries(g.steps[i].notes ?? {})) latest[c] = { text: text!, step: i };
  const seats = g.seats.filter((s) => latest[s.color]);
  if (!seats.length) return <p className="py-3 text-sm text-muted-foreground">No notes yet. Press play to see what each model writes to itself.</p>;
  return seats.map((s) => <div key={s.color} className="border-b py-3 text-sm last:border-0"><div className="flex items-center gap-2"><Dot seat={s.color} /><b className="font-semibold">{agent(s.agent).name}</b><button className="ml-auto text-[13px] text-primary underline underline-offset-2" onClick={() => go(latest[s.color].step)}>Written at step {latest[s.color].step}</button></div><p className="mt-1.5 leading-relaxed whitespace-pre-wrap">{latest[s.color].text}</p></div>);
}

function Ledger({ g }: { g: Game }) {
  const go = useStore((s) => s.go);
  const [reveal, setReveal] = useState(false);
  if (!g.trades.length) return <p className="py-3 text-sm text-muted-foreground">Nobody made an offer in this game.</p>;
  if (!reveal) return <div className="py-3 text-sm"><p className="text-muted-foreground">This lists all {g.trades.length} negotiations, including ones the replay hasn't reached.</p><Button variant="outline" className="mt-3" onClick={() => setReveal(true)}>Show all trades</Button></div>;
  return (
    <ul>{g.trades.map((t) => {
      const deal = t.deal_step !== undefined;
      return <li key={t.id}><button onClick={() => go(t.step)} className="flex w-full items-start gap-2 rounded px-2 py-1.5 text-left text-sm hover:bg-secondary focus-visible:outline-2"><span className="w-9 shrink-0 text-muted-foreground tabular-nums">T{t.turn}</span><span className="pt-1"><Dot seat={t.offerer} /></span><span className="flex-1">{resText(deal ? t.executed_give : t.give)} for {resText(deal ? t.executed_ask : t.ask)}</span><span className={cn("shrink-0", deal ? "font-medium text-good" : "text-muted-foreground")}>{deal ? `Deal with ${cap(t.partner!)}` : t.resolution === "cancel" ? "Walked away" : "No takers"}</span></button></li>;
    })}</ul>
  );
}
