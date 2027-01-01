import { Component, Suspense, lazy, useEffect, useState, type ReactNode } from "react";
import { loadData } from "@/lib/data";
import { PinLayer } from "@/three/pins";
import { EXPLORE, live, nudge, openMode, startHash, touch, useStore, waiting } from "@/lib/store";
import { Explorer } from "@/ui/Explorer";
import { Header, Story } from "@/ui/Story";

const Scene = lazy(() => import("@/three/Scene"));

/** The words and numbers still work if 3D can't start. */
class Fallback extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch() {
    live.has3D = false;
    useStore.setState((s) => ({ ready: true, queued: null, stop: s.queued ?? s.stop, landed: s.queued ?? s.stop }));
  }
  render() {
    return this.state.failed ? <p className="absolute inset-x-0 bottom-3 text-center text-sm">The 3D board needs WebGL, which this browser has turned off. Everything else on the page still works.</p> : this.props.children;
  }
}
const hasWebGL = () => { try { return !!document.createElement("canvas").getContext("webgl2"); } catch { return false; } };
function Need3D({ children }: { children: ReactNode }) {
  if (!hasWebGL()) throw new Error("no webgl");
  return children;
}

/** Any scroll, swipe or arrow key plays the next part of the tour. How far or fast it was doesn't matter. */
function useSteps(ready: boolean) {
  useEffect(() => {
    if (!ready) return;
    const off = new AbortController(), on = { passive: true, signal: off.signal } as const;
    let last = 0, pull = 0, low = 0, moved = 0, y0 = 0, x0 = 0;
    const overPanel = (t: EventTarget | null) => t instanceof Element && !!t.closest(".scroller, [role=listbox], [role=dialog]");
    addEventListener("wheel", (e) => {
      touch();
      const now = e.timeStamp, gap = now - last, fresh = gap > 160, dy = e.deltaMode ? e.deltaY * 30 : e.deltaY;
      last = now;
      if (e.ctrlKey) return;
      if (useStore.getState().stop === EXPLORE) { if (!overPanel(e.target)) live.controls?.zoom(Math.exp(Math.max(-60, Math.min(60, dy)) * 0.0022)); return; }
      // Trackpads keep coasting after a flick, always slowing down. So after a step, a scroll counts as new
      // when it follows a pause, picks up speed again, or is a real wheel notch.
      const size = Math.abs(dy);
      if (live.busy || waiting() || now - moved < 450) { pull = Infinity; low = size; return; }
      // A stutter in the tail of a flick is not a pause: it has to be a longer one, or a bigger scroll than the tail was.
      if (fresh && (pull !== Infinity || gap > 450 || size > low * 1.6 + 5)) pull = 0;
      else if (pull === Infinity) { if (size < 60 && size < low * 1.6 + 5) { low = Math.min(low, size); return; } pull = 0; }
      pull += dy;
      if (Math.abs(pull) >= 12) { nudge(pull > 0 ? 1 : -1); pull = Infinity; low = size; moved = now; }
    }, on);
    addEventListener("touchstart", (e) => { touch(); y0 = e.touches[0].clientY; x0 = e.touches[0].clientX; }, on);
    addEventListener("touchend", (e) => {
      const dy = y0 - e.changedTouches[0].clientY, dx = x0 - e.changedTouches[0].clientX;
      if (useStore.getState().stop < EXPLORE && Math.abs(dy) > 36 && Math.abs(dy) > Math.abs(dx)) nudge(dy > 0 ? 1 : -1);
    }, on);
    addEventListener("keydown", (e) => {
      touch();
      if (useStore.getState().stop === EXPLORE || e.metaKey || e.ctrlKey || e.altKey) return;
      const onButton = e.target instanceof Element && e.target.closest("button, a");
      if (["ArrowDown", "PageDown", "ArrowRight"].includes(e.key) || (e.key === " " && !e.shiftKey && !onButton)) nudge(1);
      else if (["ArrowUp", "PageUp", "ArrowLeft"].includes(e.key) || (e.key === " " && e.shiftKey && !onButton)) nudge(-1);
    }, on);
    addEventListener("pointerdown", touch, on);
    return () => off.abort();
  }, [ready]);
}

/** Links can point at one position or one step of a game. */
function useDeepLink(ready: boolean) {
  useEffect(() => {
    if (!ready) return;
    const { data } = useStore.getState(), view = startHash.get("view");
    if (view) {
      const pos = data!.positions.findIndex((p) => p.id === startHash.get("pos")), game = Number(startHash.get("game") ?? 0), step = Number(startHash.get("step") ?? 0);
      const gameIdx = data!.games[game] ? game : 0;
      useStore.setState({ posIdx: Math.max(0, pos), gameIdx, stepIdx: Math.min(Math.max(0, step || 0), data!.games[gameIdx].steps.length - 1) });
      openMode(useStore.getState().mode, true);
    }
    let t = 0;
    return useStore.subscribe((s) => {
      clearTimeout(t);
      t = window.setTimeout(() => {
        const q = s.stop < EXPLORE ? (s.queued === null ? "" : location.hash) : s.mode === "positions" ? `#view=positions&pos=${s.data!.positions[s.posIdx].id}` : s.mode === "replays" ? `#view=replays&game=${s.gameIdx}&step=${s.stepIdx}` : "#view=leaderboard";
        if (q !== location.hash) history.replaceState(null, "", q || location.pathname + location.search);
      }, 400);
    });
  }, [ready]);
}

export default function App() {
  const data = useStore((s) => s.data);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    // Board numbers and cards are painted with these faces, so wait for them.
    Promise.all([loadData(), document.fonts.load('700 40px "Besley Variable"'), document.fonts.load('600 32px "Schibsted Grotesk Variable"')])
      .then(([d]) => useStore.setState({ data: d }))
      .catch((e) => setError(String(e.message ?? e)));
  }, []);
  useSteps(!!data);
  useDeepLink(!!data);
  return (
    <>
      <div className="fixed inset-0 z-0 h-lvh bg-[#a9cde4]">
        {data && <Fallback><Need3D><Suspense fallback={null}><Scene data={data} /><PinLayer /></Suspense></Need3D></Fallback>}
      </div>
      <Header />
      <main className="pointer-events-none fixed inset-0 z-10">
        <Story />
        {data && <Explorer data={data} />}
      </main>
      {error && <p role="alert" className="fixed inset-x-4 bottom-4 z-50 mx-auto max-w-md rounded-md bg-white p-4 text-sm shadow-lg">The results didn't load ({error}). Reload the page to try again.</p>}
    </>
  );
}
