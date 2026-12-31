"""Self-contained interactive HTML transcript & VP-race viewer for CatanEval v2.0/v2.1 arena runs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from catanatron.game import Game
from catanatron.models.enums import ActionRecord
from catanatron.state_functions import player_key

from .arena import SEAT_COLORS
from .replay import GameSnapshot, decode_value, replay_snapshot
from .trading import format_resource_counts


def _read_jsonl_readonly(path: Path) -> List[Dict[str, Any]]:
    """Read JSONL strictly read-only, tolerating a torn final line without mutating the file."""
    if not path.exists():
        return []
    lines = path.read_bytes().splitlines()
    entries: List[Dict[str, Any]] = []
    for idx, raw in enumerate(lines):
        stripped = raw.strip()
        if not stripped:
            continue
        try:
            entries.append(json.loads(stripped.decode("utf-8")))
        except (UnicodeDecodeError, json.JSONDecodeError):
            if idx == len(lines) - 1:
                break
            raise
    return entries


def _extract_vp_timeline(snapshot_dict: Dict[str, Any]) -> tuple[List[Dict[str, Any]], int]:
    """Replay a game snapshot via `replay_snapshot(..., step_cb=...)` to record actual VP per turn."""
    snap = GameSnapshot.from_dict(snapshot_dict)
    timeline: List[Dict[str, Any]] = []
    last_turn = [-1]

    def _snap_vp(game: Game) -> Dict[str, Any]:
        act_vp = {}
        for c in SEAT_COLORS:
            k = player_key(game.state, c)
            act_vp[c.value] = int(game.state.player_state[f"{k}_ACTUAL_VICTORY_POINTS"])
        return {"turn": int(game.state.num_turns), "actual_vp": act_vp}

    def _on_step(game: Game, _rec: ActionRecord) -> None:
        cur_t = int(game.state.num_turns)
        if cur_t != last_turn[0]:
            timeline.append(_snap_vp(game))
            last_turn[0] = cur_t

    final_game = replay_snapshot(snap, validate=True, step_cb=_on_step)
    final_point = _snap_vp(final_game)
    if not timeline or timeline[-1] != final_point:
        timeline.append(final_point)
    return timeline, int(snap.vps_to_win)


def _format_counts_or_dict(val: Any) -> str:
    if isinstance(val, (list, tuple)) and len(val) == 5:
        return format_resource_counts(val)
    if isinstance(val, dict):
        parts = [f"{int(v)} {k}" for k, v in val.items() if int(v) > 0]
        return ", ".join(parts) if parts else "nothing"
    return str(val)


def _format_move_value(atype: str, raw_value: Any) -> str:
    """Decode serialized action value and format human-readably with zero raw `__tuple__` or `None`."""
    if raw_value is None:
        return ""
    val = decode_value(raw_value)
    if val is None:
        return ""
    if atype in ("BUILD_SETTLEMENT", "BUILD_CITY"):
        return f"at node {val}"
    if atype == "BUILD_ROAD" and isinstance(val, tuple) and len(val) == 2:
        return f"on edge ({val[0]}, {val[1]})"
    if atype == "MARITIME_TRADE" and isinstance(val, tuple) and len(val) == 5:
        give = [x for x in val[:4] if x is not None]
        get = val[4]
        if give:
            return f"{len(give)} {give[0]} -> 1 {get}"
        return f"-> {get}"
    if atype == "MOVE_ROBBER" and isinstance(val, tuple) and len(val) == 2:
        coord, victim = val
        v_name = getattr(victim, "value", victim)
        v_str = f", steal {v_name}" if v_name is not None else ""
        return f"to tile {coord}{v_str}"
    if atype == "PLAY_YEAR_OF_PLENTY" and isinstance(val, tuple):
        return " + ".join(str(x) for x in val if x is not None)
    if atype == "PLAY_MONOPOLY":
        return str(val)
    return str(val)


def _build_timeline_events(
    game_row: Dict[str, Any],
    decision_entries: Sequence[Dict[str, Any]],
    include_notes: bool = True,
) -> List[Dict[str, Any]]:
    """Build clean, grouped UI timeline items (key/chat moves + grouped trade sessions)."""
    items: List[Dict[str, Any]] = []
    seat_agent = {s["color"]: s["agent"] for s in game_row.get("seats", [])}

    i = 0
    n = len(decision_entries)
    while i < n:
        e = decision_entries[i]
        ev = e.get("event", "")
        step = e.get("step", i)
        turn = int(e.get("turn", 0))
        color = str(e.get("color", ""))

        if ev == "trade_offer":
            offer_give = _format_counts_or_dict(e.get("give", []))
            offer_ask = _format_counts_or_dict(e.get("ask", []))
            offer_msg = str(e.get("message") or "")
            offer_note = e.get("note") if include_notes else None
            responses: List[Dict[str, Any]] = []
            confirm_info: Optional[Dict[str, Any]] = None
            j = i + 1
            while j < n and decision_entries[j].get("step") == step:
                sub = decision_entries[j]
                sev = sub.get("event")
                if sev == "trade_response":
                    rc = str(sub.get("responder", ""))
                    r_item: Dict[str, Any] = {
                        "responder": rc,
                        "agent": seat_agent.get(rc, rc),
                        "decision": str(sub.get("decision", "reject")),
                        "message": str(sub.get("message") or ""),
                        "note": sub.get("note") if include_notes else None,
                    }
                    if r_item["decision"] == "counter":
                        r_item["counter_give"] = _format_counts_or_dict(sub.get("counter_give", []))
                        r_item["counter_ask"] = _format_counts_or_dict(sub.get("counter_ask", []))
                    responses.append(r_item)
                elif sev == "trade_confirm":
                    confirm_info = {
                        "resolution": str(
                            sub.get("resolution") or ("original" if sub.get("partner") else "cancel")
                        ),
                        "partner": sub.get("partner"),
                        "partner_agent": seat_agent.get(str(sub.get("partner") or ""), ""),
                        "status": str(sub.get("status") or ""),
                        "executed_give": _format_counts_or_dict(sub.get("executed_give", []))
                        if sub.get("executed_give")
                        else "",
                        "executed_ask": _format_counts_or_dict(sub.get("executed_ask", []))
                        if sub.get("executed_ask")
                        else "",
                        "message": str(sub.get("message") or ""),
                        "note": sub.get("note") if include_notes else None,
                    }
                j += 1

            has_chat = bool(
                offer_msg
                or any(r["message"] for r in responses)
                or (confirm_info and confirm_info["message"])
            )
            has_note = bool(
                offer_note
                or any(r.get("note") for r in responses)
                or (confirm_info and confirm_info.get("note"))
            )
            items.append(
                {
                    "kind": "trade",
                    "step": step,
                    "turn": turn,
                    "color": color,
                    "agent": seat_agent.get(color, color),
                    "give": offer_give,
                    "ask": offer_ask,
                    "message": offer_msg,
                    "note": offer_note,
                    "responses": responses,
                    "confirm": confirm_info,
                    "has_chat": has_chat,
                    "has_note": has_note,
                }
            )
            i = j
            continue

        if ev == "move":
            act = e.get("action") or {}
            atype = str(act.get("type") or act.get("action_type") or "MOVE")
            # Arena logs `state.num_turns` after executing END_TURN, which increments num_turns by 1.
            disp_turn = max(0, turn - 1) if atype == "END_TURN" else turn
            msg = str(e.get("message") or "")
            note = e.get("note") if include_notes else None
            is_key = atype in (
                "BUILD_SETTLEMENT",
                "BUILD_CITY",
                "BUY_DEVELOPMENT_CARD",
                "PLAY_KNIGHT_CARD",
                "PLAY_MONOPOLY",
                "PLAY_YEAR_OF_PLENTY",
                "PLAY_ROAD_BUILDING",
                "MOVE_ROBBER",
                "MARITIME_TRADE",
            )
            if is_key or msg or note:
                items.append(
                    {
                        "kind": "move",
                        "step": step,
                        "turn": disp_turn,
                        "color": color,
                        "agent": seat_agent.get(color, color),
                        "action_type": atype,
                        "action_value": _format_move_value(atype, act.get("value")),
                        "message": msg,
                        "note": note,
                        "has_chat": bool(msg),
                        "has_note": bool(note),
                    }
                )
            i += 1
            continue

        if ev == "discard":
            note = e.get("note") if include_notes else None
            items.append(
                {
                    "kind": "discard",
                    "step": step,
                    "turn": turn,
                    "color": color,
                    "agent": seat_agent.get(color, color),
                    "cards": _format_counts_or_dict(e.get("cards", [])),
                    "note": note,
                    "has_chat": False,
                    "has_note": bool(note),
                }
            )
            i += 1
            continue

        i += 1
    return items


def build_replay_payload(
    out_dir: Path,
    game_id: Optional[str] = None,
    include_notes: bool = True,
) -> Dict[str, Any]:
    """Load an arena output directory into a structured viewer payload (strictly read-only)."""
    out_dir = Path(out_dir)
    games_path = out_dir / "games.jsonl"
    if not games_path.exists():
        raise FileNotFoundError(f"No games.jsonl found in {out_dir}")
    all_games = _read_jsonl_readonly(games_path)
    if not all_games:
        raise ValueError(f"No completed games found in {games_path}")
    if game_id is not None:
        all_games = [g for g in all_games if g.get("game_id") == game_id]
        if not all_games:
            raise ValueError(f"Game ID {game_id!r} not found in {games_path}")

    summary_path = out_dir / "summary.json"
    summary_data = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {}
    decisions_dir = out_dir / "decisions"

    game_views: List[Dict[str, Any]] = []
    for g in all_games:
        gid = str(g["game_id"])
        dpath = decisions_dir / f"{gid}.jsonl"
        dec_entries = _read_jsonl_readonly(dpath) if dpath.exists() else []
        if g.get("final_snapshot"):
            vp_timeline, vps_to_win = _extract_vp_timeline(g["final_snapshot"])
        else:
            vp_timeline, vps_to_win = [], 10
        timeline = _build_timeline_events(g, dec_entries, include_notes=include_notes)
        game_views.append(
            {
                "game_id": gid,
                "board_seed": g.get("board_seed"),
                "turns": g.get("turns"),
                "vps_to_win": vps_to_win,
                "winner_color": g.get("winner_color"),
                "winner_agent": g.get("winner_agent"),
                "total_trades_offered": g.get("total_trades_offered", 0),
                "total_trades_completed": g.get("total_trades_completed", 0),
                "total_counters_made": g.get("total_counters_made", 0),
                "total_counters_completed": g.get("total_counters_completed", 0),
                "total_cost_usd": g.get("total_cost_usd", 0.0),
                "seats": g.get("seats", []),
                "vp_timeline": vp_timeline,
                "timeline": timeline,
            }
        )

    return {
        "title": f"CatanEval Replay — {out_dir.name}",
        "schema_version": summary_data.get("schema_version", "2.1"),
        "include_notes": include_notes,
        "games": game_views,
    }


def _safe_inline_json(obj: Any) -> str:
    """Serialize JSON safely for embedding inside an HTML <script> tag (prevents </script> injection)."""
    return (
        json.dumps(obj, ensure_ascii=True)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>CatanEval v2 Replay Viewer</title>
<style>
  :root {
    --bg: #0f131a;
    --panel: #161c26;
    --panel-alt: #1d2533;
    --border: #2a3446;
    --text: #e6ebf2;
    --muted: #93a1b7;
    --red: #ef5b5b;
    --blue: #4c9aff;
    --orange: #f59e3d;
    --white: #d8dee9;
    --green: #38c172;
    --accent: #7c6df0;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    line-height: 1.45;
  }
  header {
    padding: 18px 24px;
    border-bottom: 1px solid var(--border);
    background: var(--panel);
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }
  header h1 { margin: 0; font-size: 1.2rem; font-weight: 650; }
  .subtitle { color: var(--muted); font-size: 0.86rem; }
  .container { max-width: 1120px; margin: 0 auto; padding: 20px 24px 48px; }
  .tabs { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 18px; }
  .tab-btn {
    background: var(--panel);
    color: var(--text);
    border: 1px solid var(--border);
    padding: 8px 14px;
    border-radius: 8px;
    cursor: pointer;
    font-size: 0.86rem;
  }
  .tab-btn.active { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600; }
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-bottom: 18px; }
  @media (max-width: 820px) { .grid { grid-template-columns: 1fr; } }
  .card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 14px 16px;
  }
  .card h2 { margin: 0 0 10px; font-size: 0.96rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
  table { width: 100%; border-collapse: collapse; font-size: 0.86rem; }
  th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--border); }
  th { color: var(--muted); font-weight: 600; }
  td.num, th.num { text-align: right; }
  .pill {
    display: inline-block;
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 0.74rem;
    font-weight: 700;
    letter-spacing: 0.03em;
  }
  .c-RED { background: rgba(239,91,91,0.18); color: var(--red); border: 1px solid rgba(239,91,91,0.45); }
  .c-BLUE { background: rgba(76,154,255,0.18); color: var(--blue); border: 1px solid rgba(76,154,255,0.45); }
  .c-ORANGE { background: rgba(245,158,61,0.18); color: var(--orange); border: 1px solid rgba(245,158,61,0.45); }
  .c-WHITE { background: rgba(216,222,233,0.16); color: var(--white); border: 1px solid rgba(216,222,233,0.45); }
  .controls {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin-bottom: 14px;
    padding: 10px 14px;
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
  }
  .chip {
    background: var(--panel-alt);
    color: var(--text);
    border: 1px solid var(--border);
    padding: 5px 11px;
    border-radius: 999px;
    cursor: pointer;
    font-size: 0.8rem;
  }
  .chip.active { background: #2d3c56; border-color: var(--blue); color: #fff; font-weight: 600; }
  .toggle-label { margin-left: auto; display: flex; align-items: center; gap: 6px; font-size: 0.84rem; color: var(--muted); cursor: pointer; }
  .timeline { display: flex; flex-direction: column; gap: 10px; }
  .ev-card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 12px 14px;
  }
  .ev-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 6px; font-size: 0.88rem; }
  .turn-tag { color: var(--muted); font-family: monospace; font-size: 0.8rem; }
  .status-badge {
    margin-left: auto;
    font-size: 0.72rem;
    font-weight: 700;
    padding: 2px 8px;
    border-radius: 6px;
  }
  .st-ok { background: rgba(56,193,114,0.18); color: var(--green); }
  .st-no { background: rgba(147,161,183,0.14); color: var(--muted); }
  .chat-bubble {
    margin: 6px 0 2px;
    padding: 7px 11px;
    border-radius: 8px;
    background: var(--panel-alt);
    border-left: 3px solid var(--blue);
    font-size: 0.88rem;
  }
  .note-box {
    margin: 6px 0 2px;
    padding: 7px 11px;
    border-radius: 8px;
    background: rgba(124,109,240,0.11);
    border-left: 3px solid var(--accent);
    font-size: 0.82rem;
    color: #d3cdfa;
  }
  .resp-list { margin-top: 8px; padding-left: 12px; border-left: 2px solid var(--border); display: flex; flex-direction: column; gap: 6px; }
  .resp-row { font-size: 0.84rem; }
  svg.vp-chart { width: 100%; height: 220px; display: block; }
  .legend { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 8px; font-size: 0.8rem; color: var(--muted); }
  .legend-dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 5px; vertical-align: middle; }
</style>
</head>
<body>
<header>
  <div>
    <h1 id="page-title">CatanEval Replay</h1>
    <div class="subtitle" id="page-sub"></div>
  </div>
</header>
<div class="container">
  <div class="tabs" id="game-tabs"></div>
  <div class="grid">
    <div class="card">
      <h2>Game Standings</h2>
      <table id="seats-table"></table>
    </div>
    <div class="card">
      <h2>Victory Point Race (Actual VP)</h2>
      <div id="vp-chart-wrap"></div>
      <div class="legend" id="vp-legend"></div>
    </div>
  </div>
  <div class="controls" id="controls-bar"></div>
  <div class="timeline" id="timeline"></div>
</div>
<script>
const DATA = __PAYLOAD_JSON__;
const COLORS = { RED: "#ef5b5b", BLUE: "#4c9aff", ORANGE: "#f59e3d", WHITE: "#d8dee9" };

let activeGameIdx = 0;
let activeFilter = "all";
let activeSeat = "ALL";
let showNotes = Boolean(DATA.include_notes);

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function colorPill(color, label) {
  return el("span", "pill c-" + color, label || color);
}

function renderVpChart(game) {
  const wrap = document.getElementById("vp-chart-wrap");
  const leg = document.getElementById("vp-legend");
  wrap.textContent = "";
  leg.textContent = "";
  const pts = game.vp_timeline || [];
  if (pts.length < 2) {
    wrap.appendChild(el("div", "subtitle", "No VP timeline available."));
    return;
  }
  const W = 520, H = 210, padL = 32, padR = 14, padT = 14, padB = 24;
  const targetVp = game.vps_to_win || 10;
  const maxTurn = Math.max(1, pts[pts.length - 1].turn);
  const maxVp = Math.max(targetVp, ...pts.flatMap(p => Object.values(p.actual_vp)));

  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("class", "vp-chart");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

  const xOf = t => padL + (t / maxTurn) * (W - padL - padR);
  const yOf = v => H - padB - (v / maxVp) * (H - padT - padB);

  for (let v = 0; v <= maxVp; v += 2) {
    const y = yOf(v);
    const line = document.createElementNS(ns, "line");
    line.setAttribute("x1", padL); line.setAttribute("x2", W - padR);
    line.setAttribute("y1", y); line.setAttribute("y2", y);
    line.setAttribute("stroke", v === targetVp ? "#38c172" : "#263042");
    line.setAttribute("stroke-dasharray", v === targetVp ? "4,3" : "none");
    svg.appendChild(line);

    const lbl = document.createElementNS(ns, "text");
    lbl.setAttribute("x", 6); lbl.setAttribute("y", y + 4);
    lbl.setAttribute("fill", "#93a1b7"); lbl.setAttribute("font-size", "10");
    lbl.textContent = String(v);
    svg.appendChild(lbl);
  }

  for (const s of game.seats) {
    const c = s.color;
    const poly = document.createElementNS(ns, "polyline");
    const coords = pts.map(p => `${xOf(p.turn).toFixed(1)},${yOf(p.actual_vp[c] || 0).toFixed(1)}`).join(" ");
    poly.setAttribute("fill", "none");
    poly.setAttribute("stroke", COLORS[c] || "#fff");
    poly.setAttribute("stroke-width", c === game.winner_color ? "2.8" : "1.8");
    poly.setAttribute("points", coords);
    svg.appendChild(poly);

    const item = el("span");
    const dot = el("span", "legend-dot");
    dot.style.background = COLORS[c] || "#fff";
    item.appendChild(dot);
    item.appendChild(document.createTextNode(`${c}: ${s.agent} (${s.final_vp} VP)`));
    leg.appendChild(item);
  }
  wrap.appendChild(svg);
}

function renderSeats(game) {
  const tbl = document.getElementById("seats-table");
  tbl.textContent = "";
  const thead = el("thead");
  const hr = el("tr");
  ["#", "Seat", "VP", "O/P", "Ctrs", "Chat", "Cost"].forEach((h, i) => {
    hr.appendChild(el("th", i >= 2 ? "num" : "", h));
  });
  thead.appendChild(hr);
  tbl.appendChild(thead);

  const tbody = el("tbody");
  const sorted = [...game.seats].sort((a, b) => a.placement - b.placement || b.final_vp - a.final_vp);
  for (const s of sorted) {
    const tr = el("tr");
    tr.appendChild(el("td", "", s.placement.toFixed(1)));
    const tdSeat = el("td");
    tdSeat.appendChild(colorPill(s.color));
    tdSeat.appendChild(document.createTextNode(" " + s.agent));
    tr.appendChild(tdSeat);
    tr.appendChild(el("td", "num", s.final_vp));
    tr.appendChild(el("td", "num", `${s.trades_confirmed_as_offerer}/${s.trades_confirmed_as_partner}`));
    tr.appendChild(el("td", "num", s.counters_made || 0));
    tr.appendChild(el("td", "num", s.chat_messages_sent || 0));
    tr.appendChild(el("td", "num", s.cost_usd > 0 ? `$${s.cost_usd.toFixed(3)}` : "$0"));
    tbody.appendChild(tr);
  }
  tbl.appendChild(tbody);
}

function renderControls() {
  const bar = document.getElementById("controls-bar");
  bar.textContent = "";
  const filters = [
    ["all", "All Events"],
    ["trade", "Trades & Counters"],
    ["chat", "Table Talk"],
    ...(DATA.include_notes ? [["notes", "Private Notes"]] : []),
    ["move", "Key Moves"],
  ];
  for (const [key, label] of filters) {
    const b = el("button", "chip" + (activeFilter === key ? " active" : ""), label);
    b.onclick = () => { activeFilter = key; renderControls(); renderTimeline(DATA.games[activeGameIdx]); };
    bar.appendChild(b);
  }
  for (const seat of ["ALL", "RED", "BLUE", "ORANGE", "WHITE"]) {
    const b = el("button", "chip" + (activeSeat === seat ? " active" : ""), seat === "ALL" ? "All Seats" : seat);
    b.onclick = () => { activeSeat = seat; renderControls(); renderTimeline(DATA.games[activeGameIdx]); };
    bar.appendChild(b);
  }
  if (DATA.include_notes) {
    const lbl = el("label", "toggle-label");
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = showNotes;
    cb.onchange = () => { showNotes = cb.checked; renderTimeline(DATA.games[activeGameIdx]); };
    lbl.appendChild(cb);
    lbl.appendChild(document.createTextNode("Show Private Notes"));
    bar.appendChild(lbl);
  }
}

function matchesFilters(item) {
  if (activeFilter === "trade" && item.kind !== "trade") return false;
  if (activeFilter === "chat" && !item.has_chat) return false;
  if (activeFilter === "notes" && !item.has_note) return false;
  if (activeFilter === "move" && item.kind !== "move") return false;
  if (activeSeat !== "ALL") {
    const involved = item.color === activeSeat ||
      (item.responses && item.responses.some(r => r.responder === activeSeat));
    if (!involved) return false;
  }
  return true;
}

function renderTimeline(game) {
  const box = document.getElementById("timeline");
  box.textContent = "";
  const items = (game.timeline || []).filter(matchesFilters);
  if (!items.length) {
    box.appendChild(el("div", "ev-card subtitle", "No events match the current filter."));
    return;
  }
  for (const item of items) {
    const card = el("div", "ev-card");
    const head = el("div", "ev-head");
    head.appendChild(el("span", "turn-tag", `T${item.turn}`));
    head.appendChild(colorPill(item.color));
    head.appendChild(el("strong", "", item.agent));

    if (item.kind === "trade") {
      head.appendChild(document.createTextNode(` offered ${item.give} for ${item.ask}`));
      const cf = item.confirm;
      const done = cf && cf.status === "completed";
      let badgeText = "NO DEAL";
      if (done) {
        if (cf.resolution === "counter") {
          const terms = (cf.executed_give && cf.executed_ask)
            ? ` (gave ${cf.executed_give} for ${cf.executed_ask})`
            : "";
          badgeText = `COUNTER DEAL w/ ${cf.partner}${terms}`;
        } else {
          badgeText = `DEAL w/ ${cf.partner}`;
        }
      }
      head.appendChild(el("span", "status-badge " + (done ? "st-ok" : "st-no"), badgeText));
      card.appendChild(head);

      if (item.message) {
        const b = el("div", "chat-bubble");
        b.style.borderLeftColor = COLORS[item.color] || "#4c9aff";
        b.appendChild(el("strong", "", `${item.color}: `));
        b.appendChild(document.createTextNode(item.message));
        card.appendChild(b);
      }
      if (showNotes && item.note) {
        card.appendChild(el("div", "note-box", `[${item.color} PRIVATE NOTE] ${item.note}`));
      }
      if (item.responses && item.responses.length) {
        const rl = el("div", "resp-list");
        for (const r of item.responses) {
          const rr = el("div", "resp-row");
          rr.appendChild(colorPill(r.responder));
          const summary = r.decision === "counter"
            ? ` COUNTERED: gives ${r.counter_give} for ${r.counter_ask}`
            : ` ${r.decision.toUpperCase()}`;
          rr.appendChild(document.createTextNode(` ${r.agent}${summary}`));
          if (r.message) {
            const rb = el("div", "chat-bubble");
            rb.style.borderLeftColor = COLORS[r.responder] || "#4c9aff";
            rb.appendChild(el("strong", "", `${r.responder}: `));
            rb.appendChild(document.createTextNode(r.message));
            rr.appendChild(rb);
          }
          if (showNotes && r.note) {
            rr.appendChild(el("div", "note-box", `[${r.responder} PRIVATE NOTE] ${r.note}`));
          }
          rl.appendChild(rr);
        }
        card.appendChild(rl);
      }
      if (cf) {
        if (cf.message) {
          const cb = el("div", "chat-bubble");
          cb.style.borderLeftColor = COLORS[item.color] || "#4c9aff";
          cb.appendChild(el("strong", "", `${item.color} (${cf.resolution}): `));
          cb.appendChild(document.createTextNode(cf.message));
          card.appendChild(cb);
        }
        if (showNotes && cf.note) {
          card.appendChild(el("div", "note-box", `[${item.color} PRIVATE NOTE] ${cf.note}`));
        }
      }
    } else if (item.kind === "move") {
      const valSuffix = item.action_value ? ` ${item.action_value}` : "";
      head.appendChild(document.createTextNode(` ${item.action_type}${valSuffix}`));
      card.appendChild(head);
      if (item.message) {
        const b = el("div", "chat-bubble");
        b.style.borderLeftColor = COLORS[item.color] || "#4c9aff";
        b.appendChild(el("strong", "", `${item.color}: `));
        b.appendChild(document.createTextNode(item.message));
        card.appendChild(b);
      }
      if (showNotes && item.note) {
        card.appendChild(el("div", "note-box", `[${item.color} PRIVATE NOTE] ${item.note}`));
      }
    } else if (item.kind === "discard") {
      head.appendChild(document.createTextNode(` discarded ${item.cards}`));
      card.appendChild(head);
      if (showNotes && item.note) {
        card.appendChild(el("div", "note-box", `[${item.color} PRIVATE NOTE] ${item.note}`));
      }
    }
    box.appendChild(card);
  }
}

function renderAll() {
  document.getElementById("page-title").textContent = DATA.title;
  if (!DATA.games || !DATA.games.length) {
    document.getElementById("page-sub").textContent = "No completed games found.";
    return;
  }
  const g = DATA.games[activeGameIdx];
  document.getElementById("page-sub").textContent =
    `${DATA.games.length} game(s) | Active: ${g.game_id} (Winner: ${g.winner_agent || "None"} / ${g.winner_color || "-"}, ${g.turns} turns, ${g.total_trades_completed}/${g.total_trades_offered} trades, ${g.total_counters_completed}/${g.total_counters_made} counters)`;

  const tabs = document.getElementById("game-tabs");
  tabs.textContent = "";
  DATA.games.forEach((gm, idx) => {
    const b = el(
      "button",
      "tab-btn" + (idx === activeGameIdx ? " active" : ""),
      `Game ${idx + 1}: ${gm.winner_agent || "?"} (${gm.turns}T)`
    );
    b.onclick = () => { activeGameIdx = idx; renderAll(); };
    tabs.appendChild(b);
  });

  renderSeats(g);
  renderVpChart(g);
  renderControls();
  renderTimeline(g);
}

renderAll();
</script>
</body>
</html>
"""


def export_replay_html(
    out_dir: Path,
    html_out: Path,
    game_id: Optional[str] = None,
    include_notes: bool = True,
) -> Path:
    """Export an arena run directory as a self-contained static HTML replay viewer."""
    payload = build_replay_payload(out_dir=out_dir, game_id=game_id, include_notes=include_notes)
    html = _HTML_TEMPLATE.replace("__PAYLOAD_JSON__", _safe_inline_json(payload), 1)
    html_out = Path(html_out)
    html_out.parent.mkdir(parents=True, exist_ok=True)
    html_out.write_text(html, encoding="utf-8", newline="\n")
    return html_out
