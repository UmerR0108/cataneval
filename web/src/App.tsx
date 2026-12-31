import { Component, Suspense, lazy, useEffect, useState, type ReactNode } from "react";
import { loadData } from "@/lib/data";
import { PinLayer } from "@/three/pins";
import { EXPLORE, live, openMode, startHash, touch, useStore } from "@/lib/store";
import { Explorer } from "@/ui/Explorer";
import { Header, Story } from "@/ui/Story";

const Scene = lazy(() => import("@/three/Scene"));

/** The words and numbers still work if 3D can't start. */
class Fallback extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed ? <p className="absolute inset-x-0 bottom-3 text-center text-sm">The 3D board needs WebGL, which this browser has turned off. Everything else on the page still works.</p> : this.props.children;
  }
}
const hasWebGL = () => { try { return !!document.createElement("canvas").getContext("webgl2"); } catch { return false; } };
function Need3D({ children }: { children: ReactNode }) {
  if (!hasWebGL()) throw new Error("no webgl");
  return children;
}

function useScroll(ready: boolean) {
  useEffect(() => {
    if (!ready) return;
    let tops: number[] = [], heights: number[] = [];
    const read = () => {
      let i = 0;
      while (i < EXPLORE && scrollY >= tops[i + 1] - 2) i++;
      live.u = i + (i < EXPLORE ? Math.max(0, scrollY - tops[i]) / heights[i] : 0);
      document.documentElement.style.setProperty("--hero", String(Math.max(0, Math.min(1, 1 - (live.u - 0.2) / 0.16))));
      touch();
      if (useStore.getState().section !== i) useStore.setState({ section: i, ...(i < EXPLORE ? { playing: false } : {}) });
    };
    const measure = () => {
      const els = Array.from({ length: EXPLORE + 1 }, (_, i) => document.getElementById(`section-${i}`)!);
      tops = els.map((e) => e.offsetTop); heights = els.map((e) => e.offsetHeight);
      read();
    };
    measure();
    addEventListener("scroll", read, { passive: true });
    addEventListener("resize", measure);
    for (const e of ["pointerdown", "keydown", "wheel", "touchmove"]) addEventListener(e, touch, { passive: true });
    return () => { removeEventListener("scroll", read); removeEventListener("resize", measure); };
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
      openMode(useStore.getState().mode);
    }
    let t = 0;
    return useStore.subscribe((s) => {
      clearTimeout(t);
      t = window.setTimeout(() => {
        const q = s.section < EXPLORE ? "" : s.mode === "positions" ? `#view=positions&pos=${s.data!.positions[s.posIdx].id}` : s.mode === "replays" ? `#view=replays&game=${s.gameIdx}&step=${s.stepIdx}` : "#view=leaderboard";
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
  useScroll(!!data);
  useDeepLink(!!data);
  return (
    <>
      <div className="fixed inset-0 z-0 h-lvh bg-[#a9cde4]">
        {data && <Fallback><Need3D><Suspense fallback={null}><Scene data={data} /><PinLayer /></Suspense></Need3D></Fallback>}
      </div>
      <Header />
      <main className="pointer-events-none relative z-10">
        <Story />
        <section id={`section-${EXPLORE}`} aria-label="Explore the board" className="h-svh">{data && <Explorer data={data} />}</section>
      </main>
      {error && <p role="alert" className="fixed inset-x-4 bottom-4 z-50 mx-auto max-w-md rounded-md bg-white p-4 text-sm shadow-lg">The results didn't load ({error}). Reload the page to try again.</p>}
    </>
  );
}
