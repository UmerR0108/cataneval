import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { PHASES, agent, pct, type LbRow, type Leaderboard } from "@/lib/data";
import { cn } from "@/lib/utils";

type Key = "mean_gain_over_random" | "mean_crossfit_loss" | "statistically_tied_best_rate" | "blunder_10pct_rate" | "invalid_rate" | "total_estimated_cost_usd";
const COLS: [Key, string, string, (r: LbRow) => string][] = [
  ["mean_gain_over_random", "Gain", "Win chance gained over a random legal move", (r) => pct(r.mean_gain_over_random, true)],
  ["statistically_tied_best_rate", "Top move", "How often the pick was the best move, or statistically tied with it", (r) => pct(r.statistically_tied_best_rate, false, 0)],
  ["blunder_10pct_rate", "Blunders", "How often the pick gave up 10 or more points of win chance", (r) => pct(r.blunder_10pct_rate, false, 0)],
  ["mean_crossfit_loss", "Loss vs best", "Average win chance given up against the best move", (r) => pct(r.mean_crossfit_loss)],
  ["invalid_rate", "Invalid", "Replies with no usable move", (r) => pct(r.invalid_rate)],
  ["total_estimated_cost_usd", "Cost", "Cash cost of the full exam, or the subscription's list-price equivalent", (r) => (r.total_estimated_cost_usd ? `$${r.total_estimated_cost_usd.toFixed(2)}` : r.total_list_equiv_cost_usd ? `$0 ($${r.total_list_equiv_cost_usd.toFixed(0)} plan)` : "$0")],
];
const TIER = { frontier: "#1d5470", local: "#4d7f45", bot: "#87939a" };

export function LeaderboardPanel({ lb }: { lb: Leaderboard }) {
  const [sort, setSort] = useState<{ k: Key; d: 1 | -1 }>({ k: "mean_gain_over_random", d: -1 });
  const byGain = [...lb.leaderboard].sort((a, b) => b.mean_gain_over_random - a.mean_gain_over_random);
  const rows = [...lb.leaderboard].sort((a, b) => (a[sort.k] - b[sort.k]) * sort.d);
  const v2 = lb.v2_validation, x = (v: number) => Math.max(0, Math.min(100, ((v + 0.01) / 0.125) * 100));
  return (
    <div className="p-5">
      <h2 className="font-heading text-2xl font-bold">Gemini and Opus 5 tie for first</h2>
      <p className="mt-2 text-[15px] leading-relaxed text-muted-foreground">Across 300 positions, both clearly beat the strongest bot. The gap between the two of them is too small to call.</p>
      <ol className="mt-5 space-y-3">
        {byGain.map((r) => {
          const a = agent(r.agent), [lo, hi] = r.ci95_gain_over_random;
          return (
            <li key={r.agent}>
              <div className="flex justify-between text-sm"><span className="font-semibold">{a.name}</span><span className="font-semibold tabular-nums">{pct(r.mean_gain_over_random, true)}</span></div>
              <div className="relative mt-1 h-3 rounded-[2px] bg-secondary">
                <div className="absolute inset-y-0 rounded-[2px]" style={{ left: `${x(0)}%`, width: `${x(r.mean_gain_over_random) - x(0)}%`, background: TIER[a.tier] }} />
                <div className="absolute top-1/2 h-px bg-foreground" style={{ left: `${x(lo)}%`, width: `${x(hi) - x(lo)}%` }} title={`95% interval: ${pct(lo, true)} to ${pct(hi, true)}`} />
                {[lo, hi].map((v) => <div key={v} className="absolute top-0.5 bottom-0.5 w-px bg-foreground" style={{ left: `${x(v)}%` }} />)}
              </div>
            </li>
          );
        })}
      </ol>
      <p className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-muted-foreground">
        {([["frontier", "Frontier model"], ["local", "Runs on a laptop"], ["bot", "Bot or baseline"]] as const).map(([k, l]) => <span key={k} className="flex items-center gap-1.5"><i className="size-2.5 rounded-[2px]" style={{ background: TIER[k] }} />{l}</span>)}
        <span>Thin lines show 95% intervals</span>
      </p>

      <Tabs defaultValue="gaps" className="mt-7">
        <TabsList className="w-full"><TabsTrigger value="gaps">Real gaps</TabsTrigger><TabsTrigger value="phases">By decision</TabsTrigger><TabsTrigger value="all">All numbers</TabsTrigger></TabsList>
        <TabsContent value="gaps">
          <ul className="divide-y">
            {lb.comparisons.map((c) => (
              <li key={c.a + c.b} className="flex items-start justify-between gap-3 py-2.5">
                <div><b className="font-semibold">{agent(c.a).short}</b> vs {agent(c.b).short}<div className="text-[13px] text-muted-foreground">{pct(c.mean_diff, true)} ({pct(c.ci95[0], true)} to {pct(c.ci95[1], true)}), p = {c.p_value}</div></div>
                <Badge variant={c.significant ? "default" : "secondary"}>{c.significant ? "Real gap" : "Too close to call"}</Badge>
              </li>
            ))}
          </ul>
        </TabsContent>
        <TabsContent value="phases"><Phases rows={byGain} counts={lb.exam_metadata.phase_counts} /></TabsContent>
        <TabsContent value="all">
          <Table>
            <TableHeader><TableRow><TableHead className="sticky left-0 bg-white">Player</TableHead>
              {COLS.map(([k, label, tip]) => (
                <TableHead key={k} className="px-1 text-right" aria-sort={sort.k === k ? (sort.d === 1 ? "ascending" : "descending") : "none"}>
                  <Button size="sm" variant="ghost" title={tip} className={cn("px-1.5", sort.k === k && "underline underline-offset-4")} onClick={() => setSort({ k, d: sort.k === k ? (-sort.d as 1 | -1) : k === "mean_gain_over_random" || k === "statistically_tied_best_rate" ? -1 : 1 })}>{label}</Button>
                </TableHead>
              ))}</TableRow></TableHeader>
            <TableBody>{rows.map((r) => <TableRow key={r.agent}><TableCell className="sticky left-0 bg-white font-medium">{agent(r.agent).name}</TableCell>{COLS.map(([k, , , f]) => <TableCell key={k} className="text-right tabular-nums">{f(r)}</TableCell>)}</TableRow>)}</TableBody>
          </Table>
        </TabsContent>
      </Tabs>

      <h3 className="mt-7 font-heading text-lg font-bold">Trading is worth having</h3>
      <p className="mt-2 text-[15px] leading-relaxed text-muted-foreground">In {v2.games_per_arm} bot games with trading on, the bots that could trade won {v2.trading_on.wins}. With trading switched off, the same bots won {v2.trading_off.wins} of {v2.games_per_arm}. That makes trading worth about {v2.did.pp_per_seat} points of win rate per seat (p = {v2.did.p_value}).</p>
    </div>
  );
}

function Phases({ rows, counts }: { rows: LbRow[]; counts: Record<string, number> }) {
  const shown = rows.filter((r) => r.agent !== "first_legal"), phases = Object.entries(counts).sort((a, b) => b[1] - a[1]);
  return (
    <>
      <Table>
        <TableHeader><TableRow><TableHead className="sticky left-0 bg-white">Decision</TableHead>{shown.map((r) => <TableHead key={r.agent} className="px-1.5 text-right text-xs">{agent(r.agent).short}</TableHead>)}</TableRow></TableHeader>
        <TableBody>
          {phases.map(([p, n]) => (
            <TableRow key={p}><TableCell className="sticky left-0 bg-white font-medium">{PHASES[p]} <span className="text-muted-foreground">({n})</span></TableCell>
              {shown.map((r) => {
                const s = r.by_phase[p], g = s.mean_gain_over_random, noise = Math.abs(g) < 1.96 * s.se_gain_over_random;
                return <TableCell key={r.agent} title={`${agent(r.agent).name}: ${pct(g, true)} ± ${pct(1.96 * s.se_gain_over_random)}`} className={cn("px-1.5 text-right tabular-nums", noise && "text-muted-foreground")} style={{ background: noise ? undefined : `color-mix(in oklab, #1d5470 ${Math.min(42, g * 210)}%, white)` }}>{(g * 100).toFixed(1)}</TableCell>;
              })}</TableRow>
          ))}
        </TableBody>
      </Table>
      <p className="mt-2 text-[13px] text-muted-foreground">Points of win chance gained over random. Uncolored cells are within noise of zero.</p>
    </>
  );
}
