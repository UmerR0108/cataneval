/**
 * Museum-grade Illustrated SVG Settlers of Catan Board Renderer.
 * Authentic 5th-Edition Catan visual language:
 *   - 6-piece interlocking flat-top hexagonal ocean frame with beveled walnut rim
 *   - Sandy island shoreline & turquoise coastal shallows
 *   - Custom layered SVG illustrations for all 6 terrain types (Forest, Pasture, Fields, Hills, Mountains, Desert)
 *   - Wooden plank harbor piers with custom resource-icon medallions (2:1 / 3:1)
 *   - Aged cream parchment number chits with classic serif typography, scaled sizing, crimson 6/8 & probability pips
 *   - 3D-beveled painted wooden Roads, Settlements, Cities, and sculpted hooded Robber pawn
 *   - Interactive move target previews, rolled-number harvest halos, and model pick badges
 *   - Optional player seats in the four corners, so offers, trades and steals are visible on the table
 *
 * The SVG has two layers. `base` (sea, harbors, terrain, number tokens) is expensive and only depends on
 * the board geometry, so it is built once per game. `play` (pieces, robber, highlights, animations) is
 * rebuilt on every step.
 */

export const PLAYER_COLORS = {
  RED: "#e8544e",
  BLUE: "#3b8ef3",
  ORANGE: "#f5932e",
  WHITE: "#f1ede4",
};

const WOOD_PALETTES = {
  RED:    { main: "#d93232", light: "#f47870", dark: "#8e1919", stroke: "#2b0a0a" },
  BLUE:   { main: "#2572d9", light: "#6cb0ff", dark: "#15458a", stroke: "#091b38" },
  ORANGE: { main: "#ea7f15", light: "#ffb85c", dark: "#9e4d05", stroke: "#331703" },
  WHITE:  { main: "#f4efe4", light: "#ffffff", dark: "#c4baa6", stroke: "#26231d" },
};

const RESOURCE_NAMES = {
  WOOD: "Forest (Wood)",
  BRICK: "Hills (Brick)",
  WHEAT: "Fields (Wheat)",
  SHEEP: "Pasture (Sheep)",
  ORE: "Mountains (Ore)",
  DESERT: "Desert",
};

const PORT_ACCENTS = {
  WOOD:  "#2b7a46",
  BRICK: "#be4e29",
  WHEAT: "#cc9118",
  SHEEP: "#639e32",
  ORE:   "#59697d",
  ANY:   "#9c722c",
};

// Pointy-top hex vertices (matches Catanatron tile orientation)
function pointyHexPoints(cx, cy, r) {
  const pts = [];
  for (let i = 0; i < 6; i++) {
    const ang = ((-90 + i * 60) * Math.PI) / 180;
    pts.push(`${(cx + r * Math.cos(ang)).toFixed(2)},${(cy + r * Math.sin(ang)).toFixed(2)}`);
  }
  return pts.join(" ");
}

// Flat-top hex vertices (matches Catan's 6-piece outer ocean border frame)
function flatHexPoints(cx, cy, r) {
  const pts = [];
  for (let i = 0; i < 6; i++) {
    const ang = ((i * 60) * Math.PI) / 180;
    pts.push(`${(cx + r * Math.cos(ang)).toFixed(2)},${(cy + r * Math.sin(ang)).toFixed(2)}`);
  }
  return pts.join(" ");
}

// Deterministic pseudo-random helper so each tile's artwork varies organically without flickering
function seededRand(seed) {
  let s = (seed * 1664525 + 1013904223) >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return (s & 0xfffffff) / 0x10000000;
  };
}

// =========================================================================
// 1. Illustrated Terrain Tile Artwork (5th-Edition Catan Style)
// =========================================================================
function drawPineTree(x, y, s, shade) {
  const dark = shade === 0 ? "#12381c" : shade === 1 ? "#1a4e28" : "#226333";
  const mid  = shade === 0 ? "#1d522a" : shade === 1 ? "#286e39" : "#348446";
  const tip  = shade === 0 ? "#2d6d3b" : shade === 1 ? "#3e8b4e" : "#52a35d";
  return `
    <g transform="translate(${x.toFixed(1)}, ${y.toFixed(1)}) scale(${s.toFixed(2)})">
      <ellipse cx="0.8" cy="4.2" rx="6.5" ry="2.4" fill="#0b2412" opacity="0.45"/>
      <rect x="-1.4" y="0.6" width="2.8" height="4.2" rx="0.6" fill="#4f331d"/>
      <polygon points="0,-10.5 7.2,1.6 -7.2,1.6" fill="${dark}"/>
      <polygon points="0,-10.5 -0.2,1.6 -7.2,1.6" fill="${mid}"/>
      <polygon points="0,-14.2 5.6,-3.2 -5.6,-3.2" fill="${mid}"/>
      <polygon points="0,-14.2 -0.2,-3.2 -5.6,-3.2" fill="${tip}"/>
      <polygon points="0,-17.5 3.9,-8.2 -3.9,-8.2" fill="${tip}"/>
    </g>
  `;
}

function drawSheep(x, y, s, flip = 1) {
  return `
    <g transform="translate(${x.toFixed(1)}, ${y.toFixed(1)}) scale(${(s * flip).toFixed(2)}, ${s.toFixed(2)})">
      <ellipse cx="0" cy="3.8" rx="6.2" ry="1.9" fill="#3a6319" opacity="0.42"/>
      <line x1="-3.3" y1="1.5" x2="-3.5" y2="4.2" stroke="#2c2d30" stroke-width="1.2" stroke-linecap="round"/>
      <line x1="-1.1" y1="1.8" x2="-1.2" y2="4.3" stroke="#2c2d30" stroke-width="1.2" stroke-linecap="round"/>
      <line x1="1.5" y1="1.8" x2="1.6" y2="4.3" stroke="#2c2d30" stroke-width="1.2" stroke-linecap="round"/>
      <line x1="3.4" y1="1.5" x2="3.6" y2="4.2" stroke="#2c2d30" stroke-width="1.2" stroke-linecap="round"/>
      <ellipse cx="0" cy="-0.4" rx="5.6" ry="3.6" fill="#dedad0"/>
      <circle cx="-3.0" cy="-1.2" r="2.7" fill="#fbfaf5"/>
      <circle cx="0.2" cy="-2.0" r="3.0" fill="#ffffff"/>
      <circle cx="3.0" cy="-1.0" r="2.5" fill="#f5f2ea"/>
      <circle cx="-1.2" cy="0.5" r="2.3" fill="#f5f2ea"/>
      <circle cx="1.8" cy="0.5" r="2.2" fill="#ece8dc"/>
      <ellipse cx="5.4" cy="-1.6" rx="2.3" ry="1.7" fill="#2c2f36"/>
      <ellipse cx="4.2" cy="-2.5" rx="1.2" ry="0.7" transform="rotate(-28 4.2 -2.5)" fill="#1f2228"/>
      <circle cx="6.0" cy="-1.9" r="0.42" fill="#ffffff"/>
    </g>
  `;
}

function drawWheatCluster(x, y, s, tilt = 0) {
  return `
    <g transform="translate(${x.toFixed(1)}, ${y.toFixed(1)}) rotate(${tilt}) scale(${s.toFixed(2)})">
      <path d="M0,9 Q-1,1 -3,-8" fill="none" stroke="#8a5a0a" stroke-width="1.15"/>
      <path d="M1,9 Q2,1 4,-9" fill="none" stroke="#9d690f" stroke-width="1.15"/>
      <path d="M0.5,9 Q0.5,0 0.5,-11" fill="none" stroke="#b37b14" stroke-width="1.2"/>
      <ellipse cx="-3.3" cy="-8.5" rx="1.9" ry="4.2" transform="rotate(-14 -3.3 -8.5)" fill="#f8dc6d" stroke="#a66f0c" stroke-width="0.55"/>
      <ellipse cx="4.2" cy="-9.2" rx="1.9" ry="4.2" transform="rotate(14 4.2 -9.2)" fill="#f2cc4d" stroke="#a66f0c" stroke-width="0.55"/>
      <ellipse cx="0.5" cy="-11.5" rx="2.1" ry="4.8" fill="#ffe887" stroke="#b0760e" stroke-width="0.55"/>
      <line x1="0.5" y1="-16.2" x2="0.5" y2="-19.2" stroke="#ffe887" stroke-width="0.7"/>
      <line x1="-3.7" y1="-12.5" x2="-4.8" y2="-15.2" stroke="#f8dc6d" stroke-width="0.65"/>
      <line x1="4.7" y1="-13.2" x2="5.8" y2="-15.8" stroke="#f2cc4d" stroke-width="0.65"/>
    </g>
  `;
}

function drawBrickStack(x, y, s) {
  const brick = (bx, by, fill) => `
    <g transform="translate(${bx},${by})">
      <rect x="0" y="0" width="9.5" height="4.2" rx="0.6" fill="${fill}" stroke="#591c0b" stroke-width="0.65"/>
      <line x1="0.8" y1="0.8" x2="8.7" y2="0.8" stroke="#f5a77e" stroke-width="0.65" opacity="0.65"/>
    </g>`;
  return `
    <g transform="translate(${x.toFixed(1)}, ${y.toFixed(1)}) scale(${s.toFixed(2)})">
      <ellipse cx="9.5" cy="10.2" rx="11.5" ry="2.6" fill="#4f1708" opacity="0.45"/>
      ${brick(0, 5.2, "#a8381b")}
      ${brick(10, 5.2, "#9a3116")}
      ${brick(4.8, 1.0, "#c84c29")}
      ${brick(13.5, 1.0, "#b64020")}
      ${brick(8.2, -3.2, "#dc5e36")}
    </g>
  `;
}

function drawMountainPeak(x, y, w, h, snowRatio = 0.38, muted = false) {
  const leftCol  = muted ? "#778599" : "#9aa8bc";
  const rightCol = muted ? "#495466" : "#445063";
  const snowL    = muted ? "#dde5ef" : "#f8fafc";
  const snowR    = muted ? "#b6c2d1" : "#cdd7e3";
  const sx = w * snowRatio;
  const sy = h * snowRatio;
  return `
    <g transform="translate(${x.toFixed(1)}, ${y.toFixed(1)})">
      <polygon points="0,${-h} ${-w * 0.55},0 0,2" fill="${leftCol}"/>
      <polygon points="0,${-h} ${w * 0.55},0 0,2" fill="${rightCol}"/>
      <polygon points="0,${-h} ${-sx * 0.55},${-h + sy} ${-sx * 0.18},${-h + sy * 0.82} 0,${-h + sy * 1.12}" fill="${snowL}"/>
      <polygon points="0,${-h} ${sx * 0.55},${-h + sy} ${sx * 0.22},${-h + sy * 0.78} 0,${-h + sy * 1.12}" fill="${snowR}"/>
      <polyline points="${-w * 0.55},0 0,${-h} ${w * 0.55},0" fill="none" stroke="#2c3442" stroke-width="0.9" stroke-linejoin="round"/>
    </g>
  `;
}

function terrainArtwork(resource, cx, cy, R, seed, uid) {
  const rnd = seededRand(seed + 17);
  let art = "";

  if (resource === "WOOD") {
    // Sunlit mossy glades
    art += `<ellipse cx="${cx - 12}" cy="${cy - 14}" rx="28" ry="18" fill="#3a894d" opacity="0.35"/>`;
    art += `<ellipse cx="${cx + 14}" cy="${cy + 16}" rx="24" ry="14" fill="#133a1e" opacity="0.45"/>`;
    // Ring of rich layered pine trees (back row first for depth, framing central number chit)
    const trees = [
      [-14, -27, 0.92, 0], [11, -28, 0.96, 1], [0, -33, 0.86, 0],
      [-28, -12, 1.02, 1], [27, -14, 1.0, 2], [-34, 4, 0.95, 0], [33, 2, 0.98, 1],
      [-24, 18, 1.08, 2], [24, 17, 1.06, 1], [-10, 31, 1.05, 1], [12, 30, 1.02, 2],
      [0, 36, 0.96, 0],
    ];
    for (const [dx, dy, sc, sh] of trees) {
      const jx = (rnd() - 0.5) * 4.5;
      const jy = (rnd() - 0.5) * 3.5;
      art += drawPineTree(cx + dx + jx, cy + dy + jy, sc, sh);
    }
  } else if (resource === "SHEEP") {
    // Rolling sunlit green pasture hills
    art += `<path d="M${cx - R},${cy - 8} Q${cx - 14},${cy - 30} ${cx + 16},${cy - 14} T${cx + R},${cy - 12} L${cx + R},${cy + R} L${cx - R},${cy + R} Z" fill="#89c446" opacity="0.72"/>`;
    art += `<path d="M${cx - R},${cy + 16} Q${cx - 10},${cy + 2} ${cx + 18},${cy + 14} T${cx + R},${cy + 10} L${cx + R},${cy + R} L${cx - R},${cy + R} Z" fill="#6aa431" opacity="0.78"/>`;
    art += `<path d="M${cx - R},${cy + 30} Q${cx},${cy + 18} ${cx + R},${cy + 28} L${cx + R},${cy + R} L${cx - R},${cy + R} Z" fill="#548723" opacity="0.65"/>`;
    // Tiny rustic wooden pasture fence near upper-left ridge
    art += `
      <g stroke="#7c5634" stroke-width="1.3" stroke-linecap="round" opacity="0.8">
        <line x1="${cx - 32}" y1="${cy - 16}" x2="${cx - 12}" y2="${cy - 22}"/>
        <line x1="${cx - 32}" y1="${cy - 13}" x2="${cx - 12}" y2="${cy - 19}"/>
        <line x1="${cx - 30}" y1="${cy - 17}" x2="${cx - 30}" y2="${cy - 11}"/>
        <line x1="${cx - 21}" y1="${cy - 20}" x2="${cx - 21}" y2="${cy - 14}"/>
        <line x1="${cx - 13}" y1="${cy - 23}" x2="${cx - 13}" y2="${cy - 17}"/>
      </g>
    `;
    // Grass tufts
    const tufts = [[-26, 2], [28, -8], [-6, -32], [18, -26], [-24, 24], [8, 32], [30, 14]];
    for (const [gx, gy] of tufts) {
      art += `<path d="M${cx + gx - 2},${cy + gy} l1,-3.5 l1.2,3.5 l1.4,-3 l0.8,3" fill="none" stroke="#47741d" stroke-width="1" stroke-linecap="round"/>`;
    }
    // 3 miniature white fluffy Catan sheep grazing on the hills
    art += drawSheep(cx - 25 + (rnd() - 0.5) * 4, cy + 12 + (rnd() - 0.5) * 3, 1.05, 1);
    art += drawSheep(cx + 22 + (rnd() - 0.5) * 4, cy - 16 + (rnd() - 0.5) * 3, 0.92, -1);
    art += drawSheep(cx + 12 + (rnd() - 0.5) * 4, cy + 27 + (rnd() - 0.5) * 3, 1.0, -1);
  } else if (resource === "WHEAT") {
    // Diagonal plowed sunlit harvest furrows
    art += `<g opacity="0.32" stroke="#9e690b" stroke-width="3.2">`;
    for (let k = -6; k <= 6; k++) {
      const off = k * 11;
      art += `<line x1="${cx - 56}" y1="${cy + off - 24}" x2="${cx + 56}" y2="${cy + off + 24}"/>`;
    }
    art += `</g>`;
    // Warm sunlit wind-swept golden bands
    art += `<ellipse cx="${cx - 14}" cy="${cy - 18}" rx="34" ry="15" transform="rotate(-18 ${cx - 14} ${cy - 18})" fill="#ffe98a" opacity="0.28"/>`;
    art += `<ellipse cx="${cx + 16}" cy="${cy + 22}" rx="32" ry="14" transform="rotate(-18 ${cx + 16} ${cy + 22})" fill="#9c640b" opacity="0.24"/>`;
    // Lush wheat sheaf clusters framing the tile
    const sheaves = [
      [-28, -10, 0.95, -10], [28, -12, 0.95, 10], [-14, -27, 0.85, -6], [14, -26, 0.85, 8],
      [-30, 14, 1.02, -8], [30, 12, 1.02, 8], [-15, 29, 1.05, -4], [15, 29, 1.05, 5], [0, 34, 0.98, 2],
    ];
    for (const [wx, wy, sc, tilt] of sheaves) {
      art += drawWheatCluster(cx + wx + (rnd() - 0.5) * 3, cy + wy + (rnd() - 0.5) * 2.5, sc, tilt);
    }
  } else if (resource === "BRICK") {
    // Layered terracotta red-clay canyon terraces & cliff bands
    art += `<path d="M${cx - R},${cy - 14} Q${cx - 16},${cy - 34} ${cx + 12},${cy - 22} T${cx + R},${cy - 18} L${cx + R},${cy + R} L${cx - R},${cy + R} Z" fill="#b84a26" opacity="0.82"/>`;
    art += `<path d="M${cx - R},${cy - 14} Q${cx - 16},${cy - 34} ${cx + 12},${cy - 22} T${cx + R},${cy - 18}" fill="none" stroke="#e99165" stroke-width="1.4" opacity="0.7"/>`;
    art += `<path d="M${cx - R},${cy + 14} Q${cx - 20},${cy + 2} ${cx + 10},${cy + 12} T${cx + R},${cy + 8} L${cx + R},${cy + R} L${cx - R},${cy + R} Z" fill="#953618" opacity="0.86"/>`;
    art += `<path d="M${cx - R},${cy + 14} Q${cx - 20},${cy + 2} ${cx + 10},${cy + 12} T${cx + R},${cy + 8}" fill="none" stroke="#df7c50" stroke-width="1.2" opacity="0.65"/>`;
    // Stacked fired terracotta bricks (signature 5th-ed Hills visual)
    art += drawBrickStack(cx - 32, cy + 16, 0.98);
    art += drawBrickStack(cx + 10, cy + 22, 0.95);
    art += drawBrickStack(cx + 11, cy - 29, 0.82);
    // Warm clay pebbles
    art += `<circle cx="${cx - 24}" cy="${cy - 16}" r="2.2" fill="#e08055" opacity="0.7"/>`;
    art += `<circle cx="${cx - 18}" cy="${cy - 14}" r="1.4" fill="#6f220d" opacity="0.6"/>`;
  } else if (resource === "ORE") {
    // Distant alpine ridge backdrop
    art += drawMountainPeak(cx - 16, cy - 6, 46, 36, 0.42, true);
    art += drawMountainPeak(cx + 18, cy - 4, 48, 38, 0.4, true);
    art += drawMountainPeak(cx, cy - 12, 42, 34, 0.44, true);
    // Foreground craggy snow-capped peaks around lower/side flanks
    art += drawMountainPeak(cx - 26, cy + 24, 44, 38, 0.36, false);
    art += drawMountainPeak(cx + 26, cy + 25, 44, 39, 0.38, false);
    art += drawMountainPeak(cx, cy + 44, 52, 32, 0.34, false);
    // Subtle metallic ore glints along lower crags
    art += `<polygon points="${cx - 14},${cy + 26} ${cx - 10},${cy + 23} ${cx - 8},${cy + 28}" fill="#d8e2ef" opacity="0.55"/>`;
    art += `<polygon points="${cx + 15},${cy + 28} ${cx + 19},${cy + 25} ${cx + 20},${cy + 30}" fill="#c6d4e6" opacity="0.5"/>`;
  } else {
    // DESERT: sweeping warm wind-carved Sahara sand dunes
    art += `<path d="M${cx - R},${cy - 8} Q${cx - 16},${cy - 28} ${cx + 14},${cy - 12} T${cx + R},${cy - 18} L${cx + R},${cy + R} L${cx - R},${cy + R} Z" fill="#cca562" opacity="0.82"/>`;
    art += `<path d="M${cx - R},${cy - 8} Q${cx - 16},${cy - 28} ${cx + 14},${cy - 12} T${cx + R},${cy - 18}" fill="none" stroke="#f7e4b2" stroke-width="1.5" opacity="0.75"/>`;
    art += `<path d="M${cx - R},${cy + 14} Q${cx - 8},${cy + 2} ${cx + 20},${cy + 18} T${cx + R},${cy + 12} L${cx + R},${cy + R} L${cx - R},${cy + R} Z" fill="#b78e4c" opacity="0.85"/>`;
    art += `<path d="M${cx - R},${cy + 14} Q${cx - 8},${cy + 2} ${cx + 20},${cy + 18} T${cx + R},${cy + 12}" fill="none" stroke="#f2d89c" stroke-width="1.3" opacity="0.7"/>`;
    // Desert saguaro cactus, subtle wind-blown ripples & scrub tuft
    art += `<path d="M${cx - 18},${cy - 24} Q${cx - 4},${cy - 28} ${cx + 12},${cy - 22}" fill="none" stroke="#f6e3b0" stroke-width="1.0" opacity="0.6"/>`;
    art += `<path d="M${cx - 26},${cy - 17} Q${cx - 12},${cy - 20} ${cx + 2},${cy - 16}" fill="none" stroke="#b58d4d" stroke-width="0.9" opacity="0.45"/>`;
    art += `
      <g transform="translate(${cx - 24}, ${cy + 14})" stroke="#3f6e3a" stroke-linecap="round" fill="none">
        <line x1="0" y1="6" x2="0" y2="-8" stroke-width="2.6"/>
        <path d="M0,-2 L-4.5,-2 L-4.5,-6" stroke-width="1.9"/>
        <path d="M0,0 L4.2,0 L4.2,-4.5" stroke-width="1.9"/>
      </g>
    `;
    // Tiny bleached desert skull / oasis stones (classic 5th-ed Catan Desert detail)
    art += `
      <g transform="translate(${cx + 16}, ${cy + 18})">
        <ellipse cx="0" cy="1.8" rx="6" ry="2.2" fill="#8b6731" opacity="0.4"/>
        <path d="M-3.5,-1 C-3.5,-3.6 3.5,-3.6 3.5,-1 L2.2,2.2 L-2.2,2.2 Z" fill="#f3ebd8" stroke="#967a4e" stroke-width="0.6"/>
        <path d="M-3.2,-2.2 Q-6.8,-4.5 -5.8,-6.2" fill="none" stroke="#ede2c8" stroke-width="1.1" stroke-linecap="round"/>
        <path d="M3.2,-2.2 Q6.8,-4.5 5.8,-6.2" fill="none" stroke="#ede2c8" stroke-width="1.1" stroke-linecap="round"/>
        <circle cx="-1.2" cy="-0.8" r="0.65" fill="#6b512a"/>
        <circle cx="1.2" cy="-0.8" r="0.65" fill="#6b512a"/>
      </g>
    `;
  }

  return `<g clip-path="url(#${uid}-clip-${seed})">${art}</g>`;
}

// =========================================================================
// 2. Harbor Resource Icons & Wooden Piers
// =========================================================================
function portResourceGlyph(resource) {
  if (resource === "WOOD") {
    return `
      <g transform="translate(0, -6) scale(0.56)">
        <rect x="-1.8" y="3" width="3.6" height="5" fill="#59371e"/>
        <polygon points="0,-13 8.5,4 -8.5,4" fill="#1e5e32"/>
        <polygon points="0,-17 6.2,-3 -6.2,-3" fill="#328a4c"/>
      </g>`;
  }
  if (resource === "BRICK") {
    return `
      <g transform="translate(-7.5, -10.5) scale(0.75)">
        <rect x="0" y="5" width="9" height="4.2" rx="0.6" fill="#b84220" stroke="#591c0b" stroke-width="0.7"/>
        <rect x="10" y="5" width="9" height="4.2" rx="0.6" fill="#9e3518" stroke="#591c0b" stroke-width="0.7"/>
        <rect x="5" y="0" width="9" height="4.2" rx="0.6" fill="#d85832" stroke="#591c0b" stroke-width="0.7"/>
      </g>`;
  }
  if (resource === "SHEEP") {
    return `
      <g transform="translate(0, -5.8)">
        <ellipse cx="0" cy="0.5" rx="9.8" ry="6.2" fill="#77b33c" opacity="0.88"/>
        <g transform="scale(1.04)">
          <line x1="-3.0" y1="1.6" x2="-3.2" y2="4.0" stroke="#23262b" stroke-width="1.15" stroke-linecap="round"/>
          <line x1="-0.8" y1="1.8" x2="-0.9" y2="4.1" stroke="#23262b" stroke-width="1.15" stroke-linecap="round"/>
          <line x1="1.4" y1="1.8" x2="1.5" y2="4.1" stroke="#23262b" stroke-width="1.15" stroke-linecap="round"/>
          <line x1="3.1" y1="1.5" x2="3.3" y2="4.0" stroke="#23262b" stroke-width="1.15" stroke-linecap="round"/>
          <ellipse cx="0" cy="-0.4" rx="5.5" ry="3.5" fill="#e6e2d8" stroke="#47543b" stroke-width="0.65"/>
          <circle cx="-2.9" cy="-1.2" r="2.6" fill="#ffffff"/>
          <circle cx="0.2" cy="-2.0" r="2.9" fill="#ffffff"/>
          <circle cx="2.9" cy="-1.0" r="2.4" fill="#f8f6ef"/>
          <ellipse cx="5.2" cy="-1.6" rx="2.2" ry="1.65" fill="#23262b"/>
          <circle cx="5.8" cy="-1.9" r="0.45" fill="#ffffff"/>
        </g>
      </g>`;
  }
  if (resource === "WHEAT") {
    return `
      <g transform="translate(0, -3.2) scale(0.88)">
        <path d="M-0.5,4 Q-2,-2 -4.2,-8" fill="none" stroke="#855208" stroke-width="1.35"/>
        <path d="M0.5,4 Q2,-2 4.2,-8" fill="none" stroke="#855208" stroke-width="1.35"/>
        <path d="M0,4 L0,-9.5" fill="none" stroke="#996009" stroke-width="1.35"/>
        <ellipse cx="-4.3" cy="-7.6" rx="2.2" ry="4.4" transform="rotate(-18 -4.3 -7.6)" fill="#efc036" stroke="#7a4a05" stroke-width="0.7"/>
        <ellipse cx="4.3" cy="-7.6" rx="2.2" ry="4.4" transform="rotate(18 4.3 -7.6)" fill="#efc036" stroke="#7a4a05" stroke-width="0.7"/>
        <ellipse cx="0" cy="-9.2" rx="2.3" ry="4.8" fill="#ffe169" stroke="#7a4a05" stroke-width="0.7"/>
      </g>`;
  }
  if (resource === "ORE") {
    return `
      <g transform="translate(0, -2.5) scale(0.56)">
        <polygon points="-11,2 -2,-14 7,2" fill="#5b687a" stroke="#2c3442" stroke-width="1.2"/>
        <polygon points="-2,-14 -6,-7 2,-7" fill="#f1f5f9"/>
        <polygon points="-2,2 6,-11 13,2" fill="#7c8b9e" stroke="#2c3442" stroke-width="1.2"/>
        <polygon points="6,-11 3,-5 9,-5" fill="#ffffff"/>
      </g>`;
  }
  // ANY (3:1 generic harbor): classic bold Catan '?' emblem
  return `<text x="0" y="-2.5" text-anchor="middle" font-family="var(--font-serif)" font-size="14" font-weight="700" fill="#7a5216">?</text>`;
}

function drawWoodenPier(x1, y1, x2, y2) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const len = Math.hypot(dx, dy);
  if (len < 1) return "";
  const ux = dx / len;
  const uy = dy / len;
  // Pull back slightly from harbor center and node tip
  const sx = x1 + ux * 14;
  const sy = y1 + uy * 14;
  const ex = x2 - ux * 3;
  const ey = y2 - uy * 3;
  // Plank tick marks perpendicular to pier
  const px = -uy * 3.1;
  const py = ux * 3.1;
  let ticks = "";
  const steps = Math.max(2, Math.floor((len - 18) / 7));
  for (let i = 1; i < steps; i++) {
    const t = i / steps;
    const mx = sx + (ex - sx) * t;
    const my = sy + (ey - sy) * t;
    ticks += `<line x1="${(mx - px).toFixed(1)}" y1="${(my - py).toFixed(1)}" x2="${(mx + px).toFixed(1)}" y2="${(my + py).toFixed(1)}" stroke="#4d2c12" stroke-width="0.9" opacity="0.75"/>`;
  }
  return `
    <g>
      <line x1="${sx.toFixed(1)}" y1="${(sy + 1.5).toFixed(1)}" x2="${ex.toFixed(1)}" y2="${(ey + 1.5).toFixed(1)}" stroke="#071a2b" stroke-width="7.2" stroke-linecap="round" opacity="0.55"/>
      <line x1="${sx.toFixed(1)}" y1="${sy.toFixed(1)}" x2="${ex.toFixed(1)}" y2="${ey.toFixed(1)}" stroke="#472811" stroke-width="6.4" stroke-linecap="round"/>
      <line x1="${sx.toFixed(1)}" y1="${sy.toFixed(1)}" x2="${ex.toFixed(1)}" y2="${ey.toFixed(1)}" stroke="#a46d3b" stroke-width="4.2" stroke-linecap="round"/>
      <line x1="${sx.toFixed(1)}" y1="${(sy - 0.6).toFixed(1)}" x2="${ex.toFixed(1)}" y2="${(ey - 0.6).toFixed(1)}" stroke="#cc9862" stroke-width="1.2" stroke-linecap="round" opacity="0.7"/>
      ${ticks}
      <circle cx="${ex.toFixed(1)}" cy="${ey.toFixed(1)}" r="2.6" fill="#7c4e26" stroke="#3a1f0c" stroke-width="1"/>
    </g>
  `;
}

// =========================================================================
// 3. Number Chits, 3D Wooden Pieces & Hooded Robber Pawn
// =========================================================================
function pipDots(cx, cy, pips, color) {
  if (!pips) return "";
  const spacing = 4.2;
  const startX = cx - ((pips - 1) * spacing) / 2;
  let s = "";
  for (let i = 0; i < pips; i++) {
    s += `<circle cx="${(startX + i * spacing).toFixed(1)}" cy="${cy.toFixed(1)}" r="1.35" fill="${color}"/>`;
  }
  return s;
}

function drawWoodenRoad(a, b, colorKey, isNew = false, animateForward = false) {
  const pal = WOOD_PALETTES[colorKey] || WOOD_PALETTES.WHITE;
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const len = Math.hypot(dx, dy);
  if (len < 1) return "";
  const angle = (Math.atan2(dy, dx) * 180) / Math.PI;
  const mx = (a[0] + b[0]) / 2;
  const my = (a[1] + b[1]) / 2;
  const barLen = Math.max(12, len - 20.5);
  const halfL = barLen / 2;
  const innerCls = isNew && animateForward ? "anim-road-place" : "";
  const glowRing = isNew
    ? `<rect class="${animateForward ? "anim-edge-flash" : ""}" x="${(-halfL - 2.5).toFixed(1)}" y="-6.2" width="${(barLen + 5).toFixed(1)}" height="12.4" rx="4" fill="none" stroke="#fde047" stroke-width="2" opacity="0.88"/>`
    : "";
  return `
    <g transform="translate(${mx.toFixed(1)}, ${my.toFixed(1)}) rotate(${angle.toFixed(2)})">
      ${glowRing}
      <g class="${innerCls}">
        <rect x="${(-halfL).toFixed(1)}" y="-2.2" width="${barLen.toFixed(1)}" height="7.6" rx="2.1" fill="#000000" opacity="0.45"/>
        <rect x="${(-halfL).toFixed(1)}" y="-3.8" width="${barLen.toFixed(1)}" height="7.6" rx="2" fill="${pal.main}" stroke="${pal.stroke}" stroke-width="1.35"/>
        <rect x="${(-halfL + 1.2).toFixed(1)}" y="-3.1" width="${(barLen - 2.4).toFixed(1)}" height="2.2" rx="1" fill="${pal.light}" opacity="0.72"/>
        <rect x="${(-halfL + 1.2).toFixed(1)}" y="1.1" width="${(barLen - 2.4).toFixed(1)}" height="2.0" rx="0.8" fill="${pal.dark}" opacity="0.78"/>
      </g>
    </g>
  `;
}

function drawWoodenSettlement(x, y, colorKey, isNew = false, animateForward = false) {
  const pal = WOOD_PALETTES[colorKey] || WOOD_PALETTES.WHITE;
  const innerCls = isNew && animateForward ? "anim-piece-drop" : "";
  const pulse = isNew
    ? (animateForward
        ? `<circle class="anim-ripple" cx="0" cy="0" r="14" fill="none" stroke="${pal.light}" stroke-width="2.6"/><circle class="anim-ripple anim-ripple-2" cx="0" cy="0" r="14" fill="none" stroke="#fde047" stroke-width="1.8"/>`
        : `<circle cx="0" cy="0" r="16" fill="none" stroke="#fde047" stroke-width="2" stroke-dasharray="4,3" opacity="0.85"/>`)
    : "";
  return `
    <g transform="translate(${x.toFixed(1)}, ${y.toFixed(1)})">
      ${pulse}
      <g class="${innerCls}">
        <ellipse cx="0.8" cy="8.2" rx="11.2" ry="4.0" fill="#000000" opacity="0.45"/>
        <polygon points="5.5,-3.2 10.2,-5.0 10.2,6.2 5.5,8.2" fill="${pal.dark}" stroke="${pal.stroke}" stroke-width="1.2" stroke-linejoin="round"/>
        <polygon points="0,-11.5 5.2,-13.0 10.2,-5.0 5.5,-3.2" fill="${pal.light}" stroke="${pal.stroke}" stroke-width="1.2" stroke-linejoin="round"/>
        <polygon points="0,-11.5 5.5,-3.2 5.5,8.2 -8.2,8.2 -8.2,-3.2" fill="${pal.main}" stroke="${pal.stroke}" stroke-width="1.35" stroke-linejoin="round"/>
        <polyline points="-7.6,-3.2 0,-10.8 4.9,-3.4" fill="none" stroke="${pal.light}" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round" opacity="0.8"/>
        <rect x="-2.8" y="2.2" width="3.2" height="5.5" rx="0.7" fill="${pal.dark}" opacity="0.6"/>
      </g>
    </g>
  `;
}

function drawWoodenCity(x, y, colorKey, isNew = false, animateForward = false) {
  const pal = WOOD_PALETTES[colorKey] || WOOD_PALETTES.WHITE;
  const innerCls = isNew && animateForward ? "anim-city-upgrade" : "";
  const pulse = isNew
    ? (animateForward
        ? `<circle class="anim-ripple" cx="0" cy="-1" r="16" fill="none" stroke="#fde047" stroke-width="3"/><circle class="anim-ripple anim-ripple-2" cx="0" cy="-1" r="16" fill="none" stroke="${pal.light}" stroke-width="2.2"/>`
        : `<circle cx="0" cy="-1" r="19" fill="none" stroke="#fde047" stroke-width="2.2" stroke-dasharray="4,3" opacity="0.88"/>`)
    : "";
  return `
    <g transform="translate(${x.toFixed(1)}, ${y.toFixed(1)})">
      ${pulse}
      <g class="${innerCls}">
        <ellipse cx="1.0" cy="9.4" rx="14.0" ry="4.5" fill="#000000" opacity="0.48"/>
        <polygon points="8.6,-2.2 13.0,-4.4 13.0,6.6 8.6,9.0" fill="${pal.dark}" stroke="${pal.stroke}" stroke-width="1.2" stroke-linejoin="round"/>
        <polygon points="-0.5,-2.2 4.2,-4.4 13.0,-4.4 8.6,-2.2" fill="${pal.light}" stroke="${pal.stroke}" stroke-width="1.15" stroke-linejoin="round"/>
        <polygon points="-5.8,-14.4 -1.2,-16.0 4.2,-7.6 -0.5,-5.8" fill="${pal.light}" stroke="${pal.stroke}" stroke-width="1.15" stroke-linejoin="round"/>
        <polygon points="-11.5,9.0 -11.5,-5.8 -5.8,-14.4 -0.5,-5.8 -0.5,-2.2 8.6,-2.2 8.6,9.0" fill="${pal.main}" stroke="${pal.stroke}" stroke-width="1.45" stroke-linejoin="round"/>
        <polyline points="-10.8,-5.8 -5.8,-13.4 -1.2,-6.0" fill="none" stroke="${pal.light}" stroke-width="1.35" stroke-linecap="round" opacity="0.82"/>
        <path d="M-7.5,-1.2 A1.8,1.8 0 0 1 -3.9,-1.2 L-3.9,2.8 L-7.5,2.8 Z" fill="${pal.dark}" opacity="0.72"/>
        <rect x="2.0" y="1.4" width="3.8" height="3.2" rx="0.6" fill="${pal.dark}" opacity="0.65"/>
      </g>
    </g>
  `;
}

// The pawn stands beside the number token, or in the middle of the (token-less) desert.
function robberAnchor(tile) {
  return tile.resource === "DESERT" ? [tile.cx, tile.cy + 2] : [tile.cx + 21, tile.cy - 16];
}

const sameHex = (a, b) => Boolean(a && b) && a[0] === b[0] && a[1] === b[1] && a[2] === b[2];

function drawRobberPawn(tile, glideDelta = null) {
  const [rx, ry] = robberAnchor(tile);
  const innerAttr = glideDelta
    ? `class="anim-robber-glide" style="--rdx:${glideDelta.dx.toFixed(1)}px;--rdy:${glideDelta.dy.toFixed(1)}px"`
    : "";
  const impact = glideDelta
    ? `<ellipse class="anim-ripple" cx="0" cy="10" rx="14" ry="6" fill="none" stroke="#f87171" stroke-width="2.4"/>`
    : "";
  return `
    <g transform="translate(${rx.toFixed(1)}, ${ry.toFixed(1)})">
      <title>Robber — this hex produces nothing</title>
      ${impact}
      <g ${innerAttr}>
        <ellipse cx="0.6" cy="11.4" rx="10.2" ry="3.8" fill="#000000" opacity="0.58"/>
        <ellipse cx="0" cy="10.8" rx="11.2" ry="4.4" fill="none" stroke="#ef4444" stroke-width="1.35" opacity="0.85"/>
        <ellipse cx="0" cy="9.2" rx="8.4" ry="3.1" fill="#3b404a" stroke="#111318" stroke-width="1.25"/>
        <path d="M-6.8,8.5 C-6.8,1.2 -4.6,-3.2 -3.2,-5.4 L3.2,-5.4 C4.6,-3.2 6.8,1.2 6.8,8.5 C4.2,10.2 -4.2,10.2 -6.8,8.5 Z" fill="#525866" stroke="#111318" stroke-width="1.3"/>
        <path d="M0.5,-5.0 L3.0,-5.0 C4.4,-2.8 6.4,1.2 6.4,8.2 C4.6,9.3 2.4,9.6 0.5,9.6 Z" fill="#353a45" opacity="0.8"/>
        <path d="M-4.6,7.4 C-4.8,1.6 -3.4,-1.8 -2.4,-4.2" fill="none" stroke="#9aa3b4" stroke-width="1.25" stroke-linecap="round" opacity="0.65"/>
        <ellipse cx="0" cy="-5.2" rx="4.0" ry="1.4" fill="#343842" stroke="#111318" stroke-width="0.9"/>
        <circle cx="0" cy="-10.2" r="5.1" fill="#5b6270" stroke="#111318" stroke-width="1.3"/>
        <path d="M-2.2,-12.6 A3.2,3.2 0 0 1 1.6,-13.0" fill="none" stroke="#adb6c6" stroke-width="1.3" stroke-linecap="round" opacity="0.75"/>
      </g>
    </g>
  `;
}

const HARVEST_BADGE_COLORS = {
  WOOD:  { bg: "#1c542e", border: "#4cc38a", short: "WOOD" },
  BRICK: { bg: "#8c3318", border: "#f0865d", short: "BRICK" },
  WHEAT: { bg: "#8f620c", border: "#f5cf5b", short: "WHEAT" },
  SHEEP: { bg: "#45751f", border: "#a2df64", short: "SHEEP" },
  ORE:   { bg: "#3b4759", border: "#9fb0c7", short: "ORE" },
};

// Seats sit in the empty corners outside the hexagonal frame, clockwise in turn order.
const SEAT_W = 148;
const SEAT_H = 42;
const SEAT_CORNERS = [
  { x: -338, y: -296, cardsY: -238 },
  { x: 190, y: -296, cardsY: -238 },
  { x: 190, y: 254, cardsY: 238 },
  { x: -338, y: 254, cardsY: 238 },
];

function escXml(v) {
  return String(v ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function drawResourceCard(x, y, resource, cls = "", style = "", scale = 1) {
  return `
    <g transform="translate(${x.toFixed(1)}, ${y.toFixed(1)}) scale(${scale})"><g class="${cls}" style="${style}">
      <rect x="-6.8" y="-9.5" width="13.6" height="19" rx="2.2" fill="#f8efdb" stroke="${PORT_ACCENTS[resource] || PORT_ACCENTS.ANY}" stroke-width="1.7"/>
      <g transform="translate(0, 3.4) scale(0.56)">${portResourceGlyph(resource)}</g>
    </g></g>`;
}

const cardList = (map) => Object.entries(map || {}).flatMap(([res, n]) => Array(n).fill(res));

function drawSeat(seat, corner, isActive, isLit) {
  const right = corner.x > 0;
  const barX = right ? SEAT_W - 5 : 0;
  const textX = right ? SEAT_W - 13 : 13;
  const anchor = right ? "end" : "start";
  return `
    <g transform="translate(${corner.x}, ${corner.y})">
      <rect width="${SEAT_W}" height="${SEAT_H}" rx="7" fill="#121824" stroke="${isLit ? "#fde047" : isActive ? "#d9a75a" : "#3a4457"}" stroke-width="${isLit || isActive ? 2 : 1}"/>
      <rect x="${barX}" y="0" width="5" height="${SEAT_H}" rx="2.5" fill="${PLAYER_COLORS[seat.color]}"/>
      <text x="${textX}" y="17" text-anchor="${anchor}" font-family="var(--font-sans)" font-size="13" font-weight="600" fill="#eef1f6">${escXml(seat.name)}</text>
      <text x="${textX}" y="33" text-anchor="${anchor}" font-family="var(--font-mono)" font-size="11.5" fill="#b4bdcc">${seat.vp} VP · ${seat.cards} card${seat.cards === 1 ? "" : "s"}</text>
    </g>`;
}

/** Row of cards beside a seat, e.g. an offer: [give] → [ask]. */
function drawSwapCards(corner, give, ask) {
  const g = cardList(give);
  const a = cardList(ask);
  const scale = g.length + a.length <= 5 ? 1.3 : 1; // small deals get bigger cards; 4-for-4 still fits
  const pitch = 15.4 * scale;
  const width = (g.length + a.length) * pitch + 15;
  let x = corner.x > 0 ? 338 - width + pitch / 2 : -338 + pitch / 2;
  let out = "";
  for (const res of g) {
    out += drawResourceCard(x, corner.cardsY, res, "", "", scale);
    x += pitch;
  }
  out += `<path d="M${(x - 4).toFixed(1)},${corner.cardsY} h9 m-3.5,-3.5 l3.5,3.5 l-3.5,3.5" fill="none" stroke="#fde047" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>`;
  x += 15;
  for (const res of a) {
    out += drawResourceCard(x, corner.cardsY, res, "", "", scale);
    x += pitch;
  }
  return out;
}

function drawVerdict(corner, decision) {
  const x = corner.x > 0 ? corner.x - 1 : corner.x + SEAT_W + 1;
  const y = corner.y + (corner.y < 0 ? SEAT_H - 4 : 4);
  const look = {
    accept: ["#2f9e6a", "M-4,0.4 l2.8,3 l5.2,-6.2"],
    counter: ["#b9812f", "M-4.5,-2 h8 m-2.4,-2.4 l2.4,2.4 l-2.4,2.4 M4.5,3 h-8 m2.4,-2.4 l-2.4,2.4 l2.4,2.4"],
    reject: ["#b8403b", "M-3.4,-3.4 l6.8,6.8 M3.4,-3.4 l-6.8,6.8"],
  }[decision];
  if (!look) return "";
  return `<g transform="translate(${x}, ${y})"><title>${decision}</title><circle r="9" fill="${look[0]}" stroke="#0b0f17" stroke-width="1.6"/><path d="${look[1]}" fill="none" stroke="#fff" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></g>`;
}

function drawFlyingCards(from, to, resources, startIdx = 0) {
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  // Keep to one side of the line between the seats, so the two halves of a swap pass each other.
  const lane = 15 / Math.hypot(dx, dy);
  const fx = from.x + SEAT_W / 2 - dy * lane;
  const fy = from.y + SEAT_H / 2 + dx * lane;
  return resources
    .map((res, i) => {
      const spread = (i - (resources.length - 1) / 2) * 9;
      return drawResourceCard(fx + spread, fy, res, "anim-card-fly", `--fx:${dx}px;--fy:${dy}px;animation-delay:${(startIdx + i) * 90}ms`);
    })
    .join("");
}

/** Seats plus whatever is changing hands on this step. `seats` is in turn order. */
function drawTable(table, ev, animate) {
  const { seats, activeColor, trade } = table;
  const cornerOf = new Map(seats.map((s, i) => [s.color, SEAT_CORNERS[i]]));
  const lit = new Set();
  let cards = "";
  const type = ev ? ev.type : "";

  if (trade && type.startsWith("TRADE_")) {
    lit.add(trade.offerer);
    cards += drawSwapCards(cornerOf.get(trade.offerer), trade.give, trade.ask);
    if (type !== "TRADE_OFFER") {
      for (const r of trade.responses) {
        const corner = cornerOf.get(r.responder);
        cards += drawVerdict(corner, r.decision);
        if (r.decision === "counter") cards += drawSwapCards(corner, r.counter_give, r.counter_ask);
      }
    }
  } else if (type === "CONFIRM_TRADE") {
    const a = cornerOf.get(ev.color);
    const b = cornerOf.get(ev.partner);
    lit.add(ev.color).add(ev.partner);
    if (animate) {
      const give = cardList(ev.give);
      cards += drawFlyingCards(a, b, give) + drawFlyingCards(b, a, cardList(ev.ask), give.length);
    }
    cards += drawSwapCards(a, ev.give, ev.ask) + drawSwapCards(b, ev.ask, ev.give);
  } else if (type === "MOVE_ROBBER" && ev.victim && ev.stolen) {
    lit.add(ev.victim);
    if (animate) cards += drawFlyingCards(cornerOf.get(ev.victim), cornerOf.get(ev.color), [ev.stolen]);
  } else if (type === "PLAY_MONOPOLY" && animate) {
    for (const [color, lost] of Object.entries(ev.losses || {})) {
      cards += drawFlyingCards(cornerOf.get(color), cornerOf.get(ev.color), cardList(lost));
    }
  } else if (type === "MARITIME_TRADE") {
    cards += drawSwapCards(cornerOf.get(ev.color), ev.give, ev.ask);
  }

  return seats.map((s, i) => drawSeat(s, SEAT_CORNERS[i], s.color === activeColor, lit.has(s.color))).join("") + cards;
}

function drawCompassRose(cx, cy) {
  return `
    <g transform="translate(${cx}, ${cy})" opacity="0.52">
      <circle cx="0" cy="0" r="19" fill="none" stroke="#8fc4e3" stroke-width="0.8" stroke-dasharray="2,2"/>
      <circle cx="0" cy="0" r="14" fill="none" stroke="#8fc4e3" stroke-width="0.65"/>
      <polygon points="0,-17 3.2,-3.2 0,0" fill="#e5c88c"/>
      <polygon points="0,-17 -3.2,-3.2 0,0" fill="#8fc4e3"/>
      <polygon points="0,17 3.2,3.2 0,0" fill="#8fc4e3"/>
      <polygon points="0,17 -3.2,3.2 0,0" fill="#e5c88c"/>
      <polygon points="17,0 3.2,3.2 0,0" fill="#e5c88c"/>
      <polygon points="17,0 3.2,-3.2 0,0" fill="#8fc4e3"/>
      <polygon points="-17,0 -3.2,3.2 0,0" fill="#8fc4e3"/>
      <polygon points="-17,0 -3.2,-3.2 0,0" fill="#e5c88c"/>
      <circle cx="0" cy="0" r="2.2" fill="#e5c88c"/>
      <text x="0" y="-21.5" text-anchor="middle" font-family="var(--font-serif)" font-size="8.5" font-weight="700" fill="#e5c88c">N</text>
    </g>
  `;
}

function drawOceanWaves() {
  const waves = [
    [-252, -16], [-238, -26], [244, -76], [258, -64],
    [226, 94], [242, 106], [-182, -186], [198, -214],
    [-64, 244], [110, 232], [-46, -242], [96, -236],
  ];
  let out = `<g fill="none" stroke="#7dc4e8" stroke-width="1.15" stroke-linecap="round" opacity="0.22">`;
  for (const [wx, wy] of waves) {
    out += `<path d="M${wx - 11},${wy} Q${wx - 5.5},${wy - 3.5} ${wx},${wy} T${wx + 11},${wy}"/>`;
  }
  out += `</g>`;
  return out;
}

/** Everything that depends only on the board layout: sea, harbors, terrain and number tokens. */
function renderBase(svgEl, geom) {
  const R = geom.hex_radius || 52;
  const nodes = geom.nodes;
  const uid = (svgEl.id || "catan").replace(/[^a-zA-Z0-9_-]/g, "");

  // Scoped IDs per SVG instance so hidden tabs never break active-tab defs
  const ids = {
    shadow: `${uid}-shadow`,
    boardShadow: `${uid}-bshadow`,
    coastGlow: `${uid}-cglow`,
    oceanGrad: `${uid}-ocean`,
    frameGrad: `${uid}-frame`,
    chitGrad: `${uid}-chit`,
    oceanClip: `${uid}-oclip`,
    resWOOD: `${uid}-r-wood`,
    resBRICK: `${uid}-r-brick`,
    resWHEAT: `${uid}-r-wheat`,
    resSHEEP: `${uid}-r-sheep`,
    resORE: `${uid}-r-ore`,
    resDESERT: `${uid}-r-desert`,
  };

  let tileClips = "";
  for (const t of geom.tiles) {
    tileClips += `<clipPath id="${uid}-clip-${t.id}"><polygon points="${pointyHexPoints(t.cx, t.cy, R - 1.6)}"/></clipPath>`;
  }

  let svg = `
    <defs>
      <filter id="${ids.shadow}" x="-30%" y="-30%" width="160%" height="160%">
        <feDropShadow dx="0" dy="2.2" stdDeviation="2.4" flood-color="#000000" flood-opacity="0.58"/>
      </filter>
      <filter id="${ids.boardShadow}" x="-10%" y="-10%" width="120%" height="120%">
        <feDropShadow dx="0" dy="8" stdDeviation="10" flood-color="#000000" flood-opacity="0.65"/>
      </filter>
      <filter id="${ids.coastGlow}" x="-15%" y="-15%" width="130%" height="130%">
        <feGaussianBlur stdDeviation="8"/>
      </filter>

      <linearGradient id="${ids.frameGrad}" x1="15%" y1="5%" x2="85%" y2="95%">
        <stop offset="0%" stop-color="#5d422c"/>
        <stop offset="48%" stop-color="#3a2719"/>
        <stop offset="100%" stop-color="#22160d"/>
      </linearGradient>

      <radialGradient id="${ids.oceanGrad}" cx="48%" cy="46%" r="58%">
        <stop offset="0%" stop-color="#2e8ec0"/>
        <stop offset="56%" stop-color="#19608f"/>
        <stop offset="86%" stop-color="#11446b"/>
        <stop offset="100%" stop-color="#0b2d4a"/>
      </radialGradient>

      <radialGradient id="${ids.chitGrad}" cx="38%" cy="32%" r="68%">
        <stop offset="0%" stop-color="#fffcf3"/>
        <stop offset="68%" stop-color="#f2e6ca"/>
        <stop offset="100%" stop-color="#dac69b"/>
      </radialGradient>

      <linearGradient id="${ids.resWOOD}" x1="15%" y1="10%" x2="85%" y2="90%">
        <stop offset="0%" stop-color="#2e733e"/>
        <stop offset="100%" stop-color="#174424"/>
      </linearGradient>
      <linearGradient id="${ids.resSHEEP}" x1="15%" y1="10%" x2="85%" y2="90%">
        <stop offset="0%" stop-color="#a8de5d"/>
        <stop offset="100%" stop-color="#659e2e"/>
      </linearGradient>
      <linearGradient id="${ids.resWHEAT}" x1="15%" y1="10%" x2="85%" y2="90%">
        <stop offset="0%" stop-color="#f4cb4c"/>
        <stop offset="100%" stop-color="#bd8416"/>
      </linearGradient>
      <linearGradient id="${ids.resBRICK}" x1="15%" y1="10%" x2="85%" y2="90%">
        <stop offset="0%" stop-color="#d86f44"/>
        <stop offset="100%" stop-color="#8b3216"/>
      </linearGradient>
      <linearGradient id="${ids.resORE}" x1="15%" y1="10%" x2="85%" y2="90%">
        <stop offset="0%" stop-color="#7c8a9e"/>
        <stop offset="100%" stop-color="#3c4657"/>
      </linearGradient>
      <linearGradient id="${ids.resDESERT}" x1="15%" y1="10%" x2="85%" y2="90%">
        <stop offset="0%" stop-color="#ebd098"/>
        <stop offset="100%" stop-color="#b88e4d"/>
      </linearGradient>

      <clipPath id="${ids.oceanClip}">
        <polygon points="${flatHexPoints(0, 0, 312)}"/>
      </clipPath>
      ${tileClips}
    </defs>
  `;

  // 1. Authentic 6-piece Flat-Top Hexagonal Outer Frame & Mediterranean Ocean
  svg += `
    <g filter="url(#${ids.boardShadow})">
      <polygon points="${flatHexPoints(0, 0, 326)}" fill="url(#${ids.frameGrad})" stroke="#140c06" stroke-width="2.5" stroke-linejoin="round"/>
      <polygon points="${flatHexPoints(0, 0, 319)}" fill="none" stroke="#c9a25e" stroke-opacity="0.48" stroke-width="1.2" stroke-linejoin="round"/>
      <polygon points="${flatHexPoints(0, 0, 312)}" fill="url(#${ids.oceanGrad})" stroke="#0b2339" stroke-width="2.4" stroke-linejoin="round"/>
    </g>
  `;

  // Ocean interior details clipped cleanly to the sea frame
  let seaDetails = "";
  // Faint bathymetric contour rings & 6 interlocking Catan frame seam lines
  seaDetails += `<polygon points="${flatHexPoints(0, 0, 300)}" fill="none" stroke="#8ad2f2" stroke-opacity="0.14" stroke-width="1" stroke-dasharray="6,6"/>`;
  for (let i = 0; i < 6; i++) {
    const ang = ((i * 60) * Math.PI) / 180;
    const x1 = (244 * Math.cos(ang)).toFixed(1);
    const y1 = (244 * Math.sin(ang)).toFixed(1);
    const x2 = (312 * Math.cos(ang)).toFixed(1);
    const y2 = (312 * Math.sin(ang)).toFixed(1);
    seaDetails += `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="#072036" stroke-opacity="0.34" stroke-width="1.3"/>`;
  }
  seaDetails += drawOceanWaves();
  seaDetails += drawCompassRose(-202, 142);

  // Turquoise shallow-water reef halo around the 19-hex island
  seaDetails += `<g filter="url(#${ids.coastGlow})" opacity="0.55">`;
  for (const t of geom.tiles) {
    seaDetails += `<polygon points="${pointyHexPoints(t.cx, t.cy, R + 9)}" fill="#52d6e0"/>`;
  }
  seaDetails += `</g>`;

  // Warm sandy beach coastline peeking around the entire island perimeter
  seaDetails += `<g>`;
  for (const t of geom.tiles) {
    seaDetails += `<polygon points="${pointyHexPoints(t.cx, t.cy, R + 3.8)}" fill="#dfca96" stroke="#b99a60" stroke-width="2.4" stroke-linejoin="round"/>`;
  }
  seaDetails += `</g>`;

  svg += `<g clip-path="url(#${ids.oceanClip})">${seaDetails}</g>`;

  // 2. Maritime Harbors (Wooden Piers + Authentic Trade Medallions)
  for (const port of geom.ports || []) {
    const accent = PORT_ACCENTS[port.resource] || PORT_ACCENTS.ANY;
    const portTitle = port.resource === "ANY" ? "3:1 Generic Harbor" : `2:1 ${port.resource} Harbor`;
    for (const nid of port.nodes || []) {
      const nc = nodes[String(nid)];
      if (!nc) continue;
      svg += drawWoodenPier(port.x, port.y, nc[0], nc[1]);
    }
    svg += `
      <g transform="translate(${port.x.toFixed(1)}, ${port.y.toFixed(1)})" filter="url(#${ids.shadow})">
        <title>${portTitle}</title>
        <circle cx="0" cy="0" r="22" fill="none" stroke="#8ad4f5" stroke-opacity="0.22" stroke-width="1.1"/>
        <circle cx="0" cy="0" r="18.2" fill="#f5ebd4" stroke="${accent}" stroke-width="2.3"/>
        <circle cx="0" cy="0" r="15.2" fill="none" stroke="#c7b082" stroke-width="0.8"/>
        ${portResourceGlyph(port.resource)}
        <line x1="-10.5" y1="2.4" x2="10.5" y2="2.4" stroke="#cbb68b" stroke-width="0.85"/>
        <text x="0" y="12.2" text-anchor="middle" font-family="var(--font-mono)" font-size="9.5" font-weight="700" fill="#231c12">${port.ratio}</text>
      </g>
    `;
  }

  // 3. Illustrated Resource Hex Tiles + Parchment Number Tokens
  for (const t of geom.tiles) {
    const resKey = t.resource || "DESERT";
    const fillGrad = ids[`res${resKey}`] || ids.resDESERT;
    const outerPts = pointyHexPoints(t.cx, t.cy, R - 0.6);
    const bevelPts = pointyHexPoints(t.cx, t.cy, R - 2.6);
    const tileLabel = `${RESOURCE_NAMES[resKey] || resKey}${t.number != null ? ` — rolls on ${t.number} (${t.pips} pip${t.pips === 1 ? "" : "s"})` : ""}`;

    svg += `<g class="catan-tile">`;
    svg += `<title>${tileLabel}</title>`;
    // Base hex gradient fill + sandy mortar seam
    svg += `<polygon points="${outerPts}" fill="url(#${fillGrad})" stroke="#d6be8a" stroke-width="2.2" stroke-linejoin="round"/>`;
    // Rich illustrated terrain artwork clipped to hex
    svg += terrainArtwork(resKey, t.cx, t.cy, R, t.id, uid);
    // Crisp interior bevel frame
    svg += `<polygon points="${bevelPts}" fill="none" stroke="rgba(255,248,225,0.22)" stroke-width="1.1"/>`;
    svg += `<polygon points="${outerPts}" fill="none" stroke="rgba(42,30,16,0.48)" stroke-width="1.1"/>`;

    // Classic 5th-Edition Cream Parchment Number Token
    if (t.number !== null) {
      const isHot = t.number === 6 || t.number === 8;
      const numCol = isHot ? "#c42020" : "#1c1814";
      const fontSize = isHot ? 17.5 : t.pips === 4 ? 15.8 : t.pips === 3 ? 14.8 : t.pips === 2 ? 13.8 : 12.8;
      svg += `
        <g filter="url(#${ids.shadow})">
          <circle cx="${t.cx}" cy="${t.cy}" r="16.8" fill="url(#${ids.chitGrad})" stroke="${isHot ? "#c42020" : "#9c8357"}" stroke-width="1.5"/>
          <circle cx="${t.cx}" cy="${t.cy}" r="14.2" fill="none" stroke="${isHot ? "rgba(196,32,32,0.24)" : "rgba(130,105,65,0.28)"}" stroke-width="0.8"/>
          <text x="${t.cx}" y="${(t.cy + 3.0).toFixed(1)}" text-anchor="middle" font-family="var(--font-serif)" font-size="${fontSize}" font-weight="700" fill="${numCol}">${t.number}</text>
          ${pipDots(t.cx, t.cy + 9.2, t.pips, numCol)}
        </g>
      `;
    }

    svg += `</g>`;
  }
  return svg;
}

/**
 * Render a Settlers of Catan board into `svgEl`.
 * @param {SVGSVGElement} svgEl
 * @param {object} geom - { hex_radius, tiles, nodes, ports }
 * @param {object} state - { robber, buildings, roads }
 * @param {object} [opts]
 * @param {object} [opts.highlightTarget] - candidate move target to preview
 * @param {object[]} [opts.modelMarkers] - labelled model picks
 * @param {object} [opts.roll] - { number, robber } for this turn's roll; `robber` is where the robber stood THEN
 * @param {object} [opts.anim] - { event, animateForward }
 * @param {object} [opts.table] - { seats, activeColor, trade } to draw the players around the board
 */
export function renderCatanBoard(svgEl, geom, state, opts = {}) {
  if (svgEl.__catanGeom !== geom) {
    svgEl.innerHTML = `<g class="layer-base">${renderBase(svgEl, geom)}</g><g class="layer-play"></g>`;
    svgEl.__catanGeom = geom;
  }

  const R = geom.hex_radius || 52;
  const nodes = geom.nodes;
  const highlight = opts.highlightTarget || null;
  const modelMarkers = opts.modelMarkers || [];
  const roll = opts.roll || null;
  const animEv = opts.anim ? opts.anim.event : null;
  const animFwd = Boolean(opts.anim && opts.anim.animateForward);
  const uid = (svgEl.id || "catan").replace(/[^a-zA-Z0-9_-]/g, "");
  const ids = { shadow: `${uid}-shadow` }; // defined in the base layer
  let svg = "";

  // 3b. Per-step tile overlays: producing hexes, robber shade, robber candidate
  for (const t of geom.tiles) {
    if (roll && t.number === roll.number && !sameHex(t.coord, roll.robber)) {
      const pulseCls = animEv && animEv.type === "ROLL" && animFwd ? "anim-hex-harvest" : "";
      svg += `<polygon class="${pulseCls}" points="${pointyHexPoints(t.cx, t.cy, R - 3)}" fill="rgba(253,224,71,0.13)" stroke="#fde047" stroke-width="2.8" stroke-linejoin="round" pointer-events="none"/>`;
      svg += `<circle cx="${t.cx}" cy="${t.cy}" r="16.8" fill="none" stroke="#facc15" stroke-width="2.4" pointer-events="none"/>`;
    }
    if (t.number !== null && sameHex(t.coord, state.robber)) {
      svg += `<circle cx="${t.cx}" cy="${t.cy}" r="17.4" fill="#1d1a16" opacity="0.46" pointer-events="none"/>`;
    }
    if (highlight && highlight.kind === "hex" && sameHex(t.coord, highlight.coord)) {
      svg += `<polygon points="${pointyHexPoints(t.cx, t.cy, R - 2.5)}" fill="rgba(239,68,68,0.28)" stroke="#f87171" stroke-width="3.2" stroke-linejoin="round" pointer-events="none"/>`;
    }
  }

  // 4. 3D Wooden Roads (with slide-in animation when newly placed)
  const newEdgeKey =
    animEv && animEv.type === "BUILD_ROAD" && animEv.edge
      ? `${Math.min(animEv.edge[0], animEv.edge[1])}-${Math.max(animEv.edge[0], animEv.edge[1])}`
      : null;
  for (const road of state.roads || []) {
    const a = nodes[String(road.edge[0])];
    const b = nodes[String(road.edge[1])];
    if (!a || !b) continue;
    const ek = `${Math.min(road.edge[0], road.edge[1])}-${Math.max(road.edge[0], road.edge[1])}`;
    svg += drawWoodenRoad(a, b, road.color, ek === newEdgeKey, animFwd);
  }

  // 5. Highlighted Edge Candidate (hovering BUILD_ROAD)
  if (highlight && highlight.kind === "edge") {
    const a = nodes[String(highlight.edge[0])];
    const b = nodes[String(highlight.edge[1])];
    if (a && b) {
      svg += `<line x1="${a[0]}" y1="${a[1]}" x2="${b[0]}" y2="${b[1]}" stroke="#fbbf24" stroke-width="11" stroke-linecap="round" opacity="0.45"/>`;
      svg += `<line x1="${a[0]}" y1="${a[1]}" x2="${b[0]}" y2="${b[1]}" stroke="#fef08a" stroke-width="4.2" stroke-linecap="round" stroke-dasharray="6,4"/>`;
    }
  }

  // 6. 3D Wooden Settlements & Cities (with drop/upgrade bounce animation when newly placed)
  const newBuildNode =
    animEv && (animEv.type === "BUILD_SETTLEMENT" || animEv.type === "BUILD_CITY")
      ? animEv.node
      : null;
  // Paint back to front so a lower piece overlaps the one behind it.
  const byDepth = [...(state.buildings || [])].sort((p, q) => nodes[String(p.node)][1] - nodes[String(q.node)][1]);
  for (const bld of byDepth) {
    const pt = nodes[String(bld.node)];
    if (!pt) continue;
    const isNew = bld.node === newBuildNode;
    svg += bld.kind === "CITY"
      ? drawWoodenCity(pt[0], pt[1], bld.color, isNew, animFwd)
      : drawWoodenSettlement(pt[0], pt[1], bld.color, isNew, animFwd);
  }

  // 6b. Sculpted Hooded Robber Pawn (drawn above roads/buildings so glide animation arcs cleanly across the island!)
  const robberTile = geom.tiles.find((t) => sameHex(t.coord, state.robber));
  if (robberTile) {
    let glideDelta = null;
    const fromTile =
      animEv && animEv.type === "MOVE_ROBBER" && animFwd ? geom.tiles.find((t) => sameHex(t.coord, animEv.from)) : null;
    if (fromTile && fromTile.id !== robberTile.id) {
      const [fx, fy] = robberAnchor(fromTile);
      const [tx, ty] = robberAnchor(robberTile);
      glideDelta = { dx: fx - tx, dy: fy - ty };
      svg += `<path class="anim-robber-trail" d="M${fx.toFixed(1)},${fy.toFixed(1)} Q${((fx + tx) / 2).toFixed(1)},${((fy + ty) / 2 - 34).toFixed(1)} ${tx.toFixed(1)},${ty.toFixed(1)}" fill="none" stroke="#f87171" stroke-width="2.2" stroke-dasharray="5,4" stroke-linecap="round"/>`;
    }
    svg += drawRobberPawn(robberTile, glideDelta);
  }

  // 6c. Floating +Resource popups over the hexes that just paid out. `gains` comes from the actual hand
  // changes, so a payout the bank could not cover never gets a badge.
  if (animEv && animEv.gains && animFwd && (animEv.type === "ROLL" || animEv.type === "BUILD_SETTLEMENT")) {
    const isRoll = animEv.type === "ROLL";
    const bldByNode = new Map((state.buildings || []).map((bld) => [bld.node, bld]));
    let popIdx = 0;
    for (const t of geom.tiles) {
      const hb = HARVEST_BADGE_COLORS[t.resource];
      const pays = isRoll ? roll && t.number === roll.number && !sameHex(t.coord, roll.robber) : t.nodes.includes(animEv.node);
      if (!hb || !pays) continue;
      const payouts = new Map();
      for (const nid of isRoll ? t.nodes : [animEv.node]) {
        const bld = bldByNode.get(nid);
        if (!bld || !(animEv.gains[bld.color] || {})[t.resource]) continue;
        payouts.set(bld.color, (payouts.get(bld.color) || 0) + (bld.kind === "CITY" ? 2 : 1));
      }
      let slot = 0;
      for (const [pColor, amt] of payouts) {
        const ox = t.cx + (payouts.size > 1 ? (slot % 2 === 0 ? -14 : 14) : 0);
        const oy = t.cy - 22 - slot * 22;
        svg += `
          <g transform="translate(${ox.toFixed(1)}, ${oy.toFixed(1)})">
            <g class="anim-float-gain" style="animation-delay:${popIdx * 65}ms" pointer-events="none">
              <rect x="-31" y="-10" width="62" height="19" rx="9.5" fill="${hb.bg}" stroke="${hb.border}" stroke-width="1.35"/>
              <circle cx="-21.5" cy="-0.5" r="4" fill="${PLAYER_COLORS[pColor]}" stroke="#090c11" stroke-width="1"/>
              <text x="6" y="3" text-anchor="middle" font-family="var(--font-mono)" font-size="9.5" font-weight="700" fill="#ffffff">+${amt} ${hb.short}</text>
            </g>
          </g>
        `;
        slot++;
        popIdx++;
      }
    }
  }

  // 7. Highlighted Node Candidate (hovering BUILD_SETTLEMENT / BUILD_CITY)
  if (highlight && highlight.kind === "node") {
    const pt = nodes[String(highlight.node)];
    if (pt) {
      svg += `
        <g transform="translate(${pt[0]}, ${pt[1]})" filter="url(#${ids.shadow})">
          <circle cx="0" cy="0" r="16.5" fill="rgba(251, 191, 36, 0.28)" stroke="#fde047" stroke-width="2.4"/>
          <circle cx="0" cy="0" r="6" fill="#fef08a" stroke="#422006" stroke-width="1.6"/>
          <rect x="-15" y="-31" width="30" height="14" rx="4" fill="#181207" stroke="#fde047" stroke-width="1.1"/>
          <text x="0" y="-21.2" text-anchor="middle" font-family="var(--font-mono)" font-size="9.5" font-weight="700" fill="#fef08a">n${highlight.node}</text>
        </g>
      `;
    }
  }

  // 8. Model Pick Badges directly on board (e.g., GEM, OPUS, BEST)
  for (const mk of modelMarkers) {
    let px = null;
    let py = null;
    if (mk.target.kind === "node" && nodes[String(mk.target.node)]) {
      [px, py] = nodes[String(mk.target.node)];
    } else if (mk.target.kind === "edge") {
      const a = nodes[String(mk.target.edge[0])];
      const b = nodes[String(mk.target.edge[1])];
      if (a && b) {
        px = 0.5 * (a[0] + b[0]);
        py = 0.5 * (a[1] + b[1]);
      }
    } else if (mk.target.kind === "hex") {
      const t = geom.tiles.find(
        (x) =>
          x.coord[0] === mk.target.coord[0] &&
          x.coord[1] === mk.target.coord[1] &&
          x.coord[2] === mk.target.coord[2]
      );
      if (t) {
        px = t.cx;
        py = t.cy - 22;
      }
    }
    if (px === null) continue;
    const oy = (mk.offsetIdx || 0) * -17;
    svg += `
      <g transform="translate(${px.toFixed(1)}, ${(py - 18 + oy).toFixed(1)})" filter="url(#${ids.shadow})">
        <rect x="-21" y="-9.5" width="42" height="16.5" rx="4.5" fill="${mk.color}" stroke="#090c11" stroke-width="1.4"/>
        <text x="0" y="2.2" text-anchor="middle" font-family="var(--font-mono)" font-size="9.5" font-weight="700" fill="#090c11">${mk.tag}</text>
      </g>
    `;
  }

  if (opts.table) svg += drawTable(opts.table, animEv, animFwd);

  svgEl.querySelector(".layer-play").innerHTML = svg;
}
