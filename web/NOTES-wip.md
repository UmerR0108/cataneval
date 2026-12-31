# Work in progress: second version of the 3D site

Paused 2026-12-31. Branch `site-3d`, local only. Delete this file before the site ships.

**State of the build:** no app code has changed since `de5c070`, the first 3D version. The new textures are not used by anything yet. The build was not rerun after adding them. `public/tex` (9.8 MB) will be copied into `docs/` by the next `npm run build`.

**Do not push to `master` (the live site) until the user approves it.** They were told to say "ship it" and have not.

## What the user asked for

Feedback on the first version: "not high quality enough and its very choppy. it should be smooth."

1. More of a fly down from the clouds that reveals a Catan board that is a little larger. The ocean has more texture, and each tile is more high texture as well.
2. One scroll plays the whole opening (clouds open, zoom to the board), so it doesn't depend on how the user scrolls. Once it opens and shows the first thing, they can scroll to the next.
3. Scrolling between tiles works the same way: a scroll begins a sequence, rather than what's showing depending on how much they scroll.
4. Techniques:
   - Triplanar mapping: fix the diagonal streaks on mountains and on slopes round number tokens.
   - Ambient occlusion: trees, sheep and tokens look like they float.
   - Normal and roughness maps: rock, dirt and wood shouldn't look like smooth clay.
   - Image-based lighting with an HDRI environment map.
   - Water shader with depth-based color, Fresnel reflections and shoreline foam ("your water is one repeating ripple pattern right now").
   - Instance variation: random size, tilt and color per object ("wheat and pine trees look copy-pasted").
   - Terrain blending: replace the blurry tan glow round tokens with a natural dirt edge.
   - Tilt-shift depth of field: blur the far background for a miniature look.
   - Tone mapping and color grading as the final pass.

Still standing from earlier:

- Professional look, no vibe-coded gradients or neon colors, shadcn or similar components.
- Opens on a plain, simple sky with "How well do LLMs play Catan?"; clouds part to reveal the board.
- Then visits each terrain and locks and zooms onto that piece of the board. Methodology and definitions are part of the board, not just text: wood trees and piles, sheep going around.
- Ends on an interactive, detailed 3D board for exploring the 300 v1 positions, the leaderboard and the replays.
- Work on a branch and show a preview before it goes live.

## Done

- First 3D version, commit `de5c070`. `check.mjs` passed 21/21 on it.
- `tools/pace.mjs`: measures frame pacing at 1463x820, DPR 1.75. `OLD=1` drives the first version.
- `tools/assets.py`: builds everything in `public/tex`. The three slow cloud jobs at a time took most of a 2m44s run; the rest took 11s.
- `tools/serve.mjs`: serves a built folder at `http://localhost:5200/cataneval/` (takes the folder as its argument). It was stopped at the pause, so the preview link is down until it is restarted.
- `public/tex`: first pass of all textures, see below.

## Frame pacing of the first version

Measured on the AMD 890M integrated GPU, DPR 1.75:

| Part | Median | p95 | Worst | Notes |
|---|---|---|---|---|
| Intro | 16.8 ms | 56.3 ms | 546 ms | 7 frames over 34 ms, 731 draws, 0.69M triangles |
| Stop 2 | | | 56 ms | |
| Stops 3 and 4 | | about 18 ms | about 30 ms | |
| At rest | | | | 812 draws, 1.20M triangles |

An earlier claim of about 116-119 fps was wrong: it was taken at DPR 1 and only counted animation callbacks. Always measure at DPR 1.75 or more.

Likely causes, from reading the code: shader compile, geometry build and a React re-render landing mid-intro; camera tied to the wheel; ambient motion drawn on alternate frames; a 4096 shadow map redrawn constantly; per-instance matrices updated in JS every frame.

## Textures in `public/tex`

Surface scans and `sky.hdr` (`kloofendal_48d_partly_cloudy_puresky`, 1k) are CC0 from Poly Haven; credit them in the README. The rest is generated.

`s{i}.webp` is color, flattened and centred on mid grey so the shader can tint it. `n{i}.webp` is normal x, normal y, roughness. All 1024 px. **The index is the texture array layer, so keep this order:**

| i | Scan | Meant for |
|---|---|---|
| 0 | leafy_grass | pasture |
| 1 | forrest_ground_01 | forest floor |
| 2 | farm_soil | wheat field |
| 3 | cracked_red_ground | clay |
| 4 | rock_face_03 | mountains, triplanar |
| 5 | aerial_beach_01 | beach and desert sand |
| 6 | brown_mud_dry | dirt round tokens |
| 7 | raw_plank_wall | wood |
| 8 | pine_bark | bark |
| 9 | roof_slates_02 | roofs |
| 10 | medieval_red_brick | brick |

- `water.webp`: tileable waves, r and g = slope, b = height. `foam.webp`: grey foam web, a separate file (the `water()` docstring says it is in alpha, which is out of date).
- `foliage.webp`: 2x2 cutouts. Top row spruce branch, leaf cluster; bottom row grass tuft, wheat clump. Each cell is 512 px.
- `clouds.webp`: 5 clouds side by side, 448 px each. Rows 0-255 are the side view, rows 272-495 the view from above.

From one contact sheet (layers 2, 6, 8, 9 and 10 and most normals not looked at yet):

- **Clouds are not good enough.** They read as cotton balls stuck together and fill little of their cell. They need more and smaller lobes, stronger edge erosion and a larger size.
- Grass and forest floor have a purple cast. Tinting may hide it; otherwise lower the kept chroma (0.8 in `surface()`).
- Spruce branch, grass, wheat, rock, planks, waves and foam look usable.

## Design decisions, not built yet

**Interaction.** No page scroll: a fixed stage with a `stop` number. 0 = sky, 1-6 = WOOD, BRICK, WHEAT, ORE, SHEEP, DESERT, 7 = board. One wheel gesture, swipe, key or button moves one step. Input and trackpad inertia are ignored until the sequence is about 75-85% done; a new gesture needs a gap over 150 ms. Scrolling up goes back. Cards get Next and Back buttons. At the board, the panel scrolls normally and the wheel zooms the board. Reduced motion gets cuts.

**Camera.** Time-based keyed splines with eased ends and clamped dt, so a hitch can't jump. Always starts from the current pose.
- Intro, about 6.5 s: sky, tip down, fall through parting clouds, whole board shown large, swoop to the forest, where the exhibit plays itself.
- Between tiles, about 2.6 s, with a raised pull-back in the middle and a gentle drift after arrival.
- Exhibits run on time since arrival. Board framed larger (width 166 to about 140).

**Smoothness.** Compile shaders, upload textures and build all tile geometry behind the opening sky; queue the first scroll until ready. Shadow map redrawn only when content changes, blob shadows under sheep. Exhibit animation in the vertex shader. Full refresh in transitions, steady 60 at rest, stop after about 45 s idle. Adaptive DPR and quality tiers.

**Terrain.** Ground projected from above, rock triplanar, dirt round tokens blended by noise and height using per-vertex weights (replaces the `#c9b184` glow in `terrain.ts`). Tint towards the palette so the board stays readable. Finer ORE mesh.

**Foliage.** Alpha-cut cards from the atlas with random size, tilt and hue, and upward-biased normals.

**Light.** `sky.hdr` through PMREM, sun clamped, turned to match the directional light. The opening sky stays plain.

**Ocean.** The wave map at several scales and directions, color by depth with clear shallows over sand, Fresnel reflections of the sky map, foam from coast distance, slight swell.

**Final passes.** N8AO at half resolution plus contact darkening baked into terrain colors; depth-based tilt-shift blur; tone mapping, grade and a slight vignette in one pass. MSAA or SMAA, whichever measures cheaper.

## Left to do

1. Fix the clouds; look at the texture layers not checked yet.
2. Stop-based sequence state machine: `src/lib/store.ts`, `src/App.tsx`, `src/ui/Story.tsx`, camera in `src/three/Scene.tsx`, `progress()` in `src/three/demos.tsx`.
3. Terrain, foliage, water and cloud shaders; HDRI light; instance variation.
4. AO, tilt-shift, tone mapping and grade.
5. Warm-up, static shadows, quality tiers.
6. Move `check.mjs` and `shoot.mjs` to the new stops (both assume section scrolling). Compare `pace.mjs` with the table above.
7. Rebuild `docs/`, rerun the checks on the production build and `tests/test_web_export.py`, credit Poly Haven in the README, delete this file, commit, show the preview.

## Exact next step

In `cloud()` in `tools/assets.py`, make the clouds fuller and less ball-like (more, smaller lobes; stronger noise erosion), rerun `cloud0` to `cloud4` then `cloudatlas`, and look at the result. Then start on item 2.
