import { RES, RES_HEX } from "@/lib/data";
import { cn } from "@/lib/utils";

export const Dot = ({ seat }: { seat: string }) => <i className="inline-block size-2.5 shrink-0 rounded-full ring-1 ring-black/15" style={{ background: seat === "WHITE" ? "#f3efe5" : `var(--seat-${seat.toLowerCase()})` }} />;

export function Hand({ hand, prev }: { hand: number[]; prev?: number[] | null }) {
  return (
    <span className="flex gap-1">
      {RES.map((r, i) => {
        const d = prev ? hand[i] - prev[i] : 0;
        return <span key={r} title={`${hand[i]} ${r.toLowerCase()}`} className={cn("min-w-6 rounded-[3px] px-1 text-center text-xs leading-5 font-semibold text-white tabular-nums", !hand[i] && "opacity-25", d && "ring-2 ring-foreground/50")} style={{ background: RES_HEX[r] }}>{hand[i]}<span className="sr-only"> {r.toLowerCase()}</span></span>;
      })}
    </span>
  );
}
