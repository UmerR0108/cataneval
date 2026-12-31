"""Export compact, verified JSON bundles for the CatanEval static web showcase (docs/).

Run with ``PYTHONHASHSEED=0 .venv/bin/python scripts/export_web_data.py``.

Reads:
- docs/leaderboard_v1.json, results/v1_*.json (per-position rows; used to verify + compare)
- data/exam_v1.json (answer key, not in git)
- results/v2_bots_100_{trade,notrade}/summary.json (v2.0 validation, recomputed here)
- results/<arena run>/{games.jsonl,decisions/*.jsonl,summary.json}

Writes into docs/data/:
- leaderboard.json   v1 leaderboard + paired comparisons + recomputed v2.0 statistics
- positions.json     36 curated positions. Opponents' hidden hands / hidden VP are NOT exported,
                     and the bundle carries the dataset canary because it contains move scores.
- arena_games.json   one step per visible event, *including failed negotiations*. Every chat line,
                     private note and trade is pinned to the step at which it happened by walking the
                     decision log and the action records in lockstep (any drift raises).

Step ``state`` is delta-encoded: a key is present only when it changed since the previous step.
"""

from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from catanatron.game import Game  # noqa: E402
from catanatron.models.enums import Action, ActionType, NodeRef  # noqa: E402
from catanatron.state_functions import (  # noqa: E402
    get_actual_victory_points,
    get_largest_army,
    get_longest_road_color,
    get_played_dev_cards,
    get_player_freqdeck,
    get_visible_victory_points,
    player_num_dev_cards,
)
from cataneval.evaluate import compare_reports  # noqa: E402
from cataneval.replay import (  # noqa: E402
    GameSnapshot,
    deserialize_action,
    replay_snapshot,
    shuffled_actions_for_position,
)

R_HEX = 52.0
ANGLES = {
    NodeRef.NORTH: -90,
    NodeRef.NORTHEAST: -30,
    NodeRef.SOUTHEAST: 30,
    NodeRef.SOUTH: 90,
    NodeRef.SOUTHWEST: 150,
    NodeRef.NORTHWEST: -150,
}
PIPS = {2: 1, 3: 2, 4: 3, 5: 4, 6: 5, 8: 5, 9: 4, 10: 3, 11: 2, 12: 1}
RES_NAMES = ["WOOD", "BRICK", "SHEEP", "WHEAT", "ORE"]


def _dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def hex_center(coord: tuple[int, int, int]) -> tuple[float, float]:
    x, _y, z = coord
    px = R_HEX * math.sqrt(3) * (x + z / 2.0)
    py = R_HEX * 1.5 * z
    return round(px, 2), round(py, 2)


def extract_board_geometry(game: Game) -> dict[str, Any]:
    cmap = game.state.board.map
    tiles = []
    node_coords: dict[int, tuple[float, float]] = {}

    for coord, tile in sorted(cmap.land_tiles.items(), key=lambda kv: kv[1].id):
        cx, cy = hex_center(coord)
        tile_nodes = []
        for ref in [
            NodeRef.NORTH,
            NodeRef.NORTHEAST,
            NodeRef.SOUTHEAST,
            NodeRef.SOUTH,
            NodeRef.SOUTHWEST,
            NodeRef.NORTHWEST,
        ]:
            nid = int(tile.nodes[ref])
            ang = math.radians(ANGLES[ref])
            nx = round(cx + R_HEX * math.cos(ang), 2)
            ny = round(cy + R_HEX * math.sin(ang), 2)
            node_coords.setdefault(nid, (nx, ny))
            tile_nodes.append(nid)
        tiles.append(
            {
                "id": int(tile.id),
                "coord": list(coord),
                "cx": cx,
                "cy": cy,
                "resource": tile.resource or "DESERT",
                "number": int(tile.number) if tile.number is not None else None,
                "pips": PIPS.get(int(tile.number), 0) if tile.number is not None else 0,
                "nodes": tile_nodes,
            }
        )

    ports = []
    for coord, tile in cmap.tiles.items():
        if coord in cmap.land_tiles:
            continue
        if hasattr(tile, "resource") and hasattr(tile, "direction"):
            cx, cy = hex_center(coord)
            # Get exact 2 dock nodes facing the board via tile.edges[tile.direction]
            dock_nodes = []
            if hasattr(tile, "edges") and tile.direction in tile.edges:
                dock_nodes = [int(n) for n in tile.edges[tile.direction] if int(n) in node_coords]
            if len(dock_nodes) != 2:
                # Fallback: 2 closest land nodes to port center
                cand = [int(n) for n in tile.nodes.values() if int(n) in node_coords]
                cand.sort(key=lambda n: math.hypot(node_coords[n][0] - cx, node_coords[n][1] - cy))
                dock_nodes = cand[:2]
            # Pull port badge slightly closer to coast for tighter SVG framing
            if len(dock_nodes) == 2:
                mx = 0.5 * (node_coords[dock_nodes[0]][0] + node_coords[dock_nodes[1]][0])
                my = 0.5 * (node_coords[dock_nodes[0]][1] + node_coords[dock_nodes[1]][1])
                px = round(mx + 0.52 * (cx - mx), 2)
                py = round(my + 0.52 * (cy - my), 2)
            else:
                px, py = cx, cy
            ports.append(
                {
                    "resource": tile.resource or "ANY",
                    "ratio": "2:1" if tile.resource else "3:1",
                    "x": px,
                    "y": py,
                    "nodes": dock_nodes,
                }
            )

    return {
        "hex_radius": R_HEX,
        "tiles": tiles,
        "nodes": {str(k): [v[0], v[1]] for k, v in sorted(node_coords.items())},
        "ports": ports,
    }


def extract_board_state(game: Game) -> dict[str, Any]:
    b = game.state.board
    buildings = [
        {"node": int(nid), "color": col.value, "kind": kind}
        for nid, (col, kind) in sorted(b.buildings.items())
    ]
    seen_edges = set()
    roads = []
    for edge, col in b.roads.items():
        e = (min(int(edge[0]), int(edge[1])), max(int(edge[0]), int(edge[1])))
        if e not in seen_edges:
            seen_edges.add(e)
            roads.append({"edge": [e[0], e[1]], "color": col.value})

    la_color, _ = get_largest_army(game.state)
    lr_color = get_longest_road_color(game.state)
    players = []
    for col in game.state.colors:
        freq = get_player_freqdeck(game.state, col)
        players.append(
            {
                "color": col.value,
                "vp": int(get_visible_victory_points(game.state, col)),
                "actual_vp": int(get_actual_victory_points(game.state, col)),
                "hand_total": int(sum(freq)),
                "hand": [int(x) for x in freq],
                "knights": int(get_played_dev_cards(game.state, col, "KNIGHT")),
                "dev_cards": int(player_num_dev_cards(game.state, col)),
                "longest_road": lr_color == col,
                "largest_army": la_color == col,
            }
        )
    return {
        "robber": list(b.robber_coordinate),
        "buildings": buildings,
        "roads": roads,
        "players": players,
    }


def parse_move_target(action: Action) -> dict[str, Any]:
    at = action.action_type
    val = action.value
    if at in (ActionType.BUILD_SETTLEMENT, ActionType.BUILD_CITY):
        return {"kind": "node", "node": int(val)}
    if at == ActionType.BUILD_ROAD:
        return {"kind": "edge", "edge": [int(val[0]), int(val[1])]}
    if at == ActionType.MOVE_ROBBER:
        coord = val[0] if isinstance(val, tuple) and len(val) >= 1 else val
        return {"kind": "hex", "coord": [int(coord[0]), int(coord[1]), int(coord[2])]}
    return {"kind": "other"}


V1_REPORTS = {
    "gemini:gemini-3.8-flash": "v1_gemini38flash.json",
    "claude-code:claude-opus-5": "v1_opus5.json",
    "value_fn(base)": "v1_vf_base.json",
    "value_fn(contender)": "v1_vf_contender.json",
    "ollama:gemma4:12b (effort=none)": "v1_gemma4_12b_none.json",
    "ollama:qwen3:8b (effort=none)": "v1_qwen3_none.json",
    "random(seed=0)": "v1_random.json",
    "first_legal": "v1_first_legal.json",
}

# Same six pairs as the README significance table.
V1_COMPARISONS = [
    ("gemini:gemini-3.8-flash", "claude-code:claude-opus-5"),
    ("gemini:gemini-3.8-flash", "value_fn(base)"),
    ("claude-code:claude-opus-5", "value_fn(base)"),
    ("value_fn(base)", "ollama:gemma4:12b (effort=none)"),
    ("ollama:gemma4:12b (effort=none)", "ollama:qwen3:8b (effort=none)"),
    ("ollama:qwen3:8b (effort=none)", "random(seed=0)"),
]


def _t_test_1samp(xs: list[float]) -> tuple[float, float, float]:
    """Return (mean, t, two-sided p) by integrating the Student-t density (no scipy dependency)."""
    n = len(xs)
    mean = sum(xs) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in xs) / (n - 1))
    t = mean / (sd / math.sqrt(n))
    df = n - 1
    c = math.gamma((df + 1) / 2) / (math.sqrt(df * math.pi) * math.gamma(df / 2))
    pdf = lambda x: c * (1 + x * x / df) ** (-(df + 1) / 2)  # noqa: E731
    steps = 4000
    h = abs(t) / steps
    area = pdf(0.0) + pdf(abs(t)) + sum((4 if i % 2 else 2) * pdf(i * h) for i in range(1, steps))
    return mean, t, max(0.0, 1.0 - 2.0 * area * h / 3.0)


def _v2_block_diffs(games: list[dict[str, Any]]) -> tuple[int, dict[int, float]]:
    """Trading-bot wins, and per-block (trading seat - non-trading seat) win-rate difference."""
    wins = 0
    acc: dict[int, list[int]] = defaultdict(lambda: [0, 0, 0, 0])  # wins_t, seats_t, wins_o, seats_o
    for g in games:
        for seat in g["seats"]:
            off = 0 if seat["agent"].startswith("trade_value_fn") else 2
            acc[int(g["block_index"])][off] += int(seat["won"])
            acc[int(g["block_index"])][off + 1] += 1
            wins += int(seat["won"]) if off == 0 else 0
    return wins, {b: v[0] / v[1] - v[2] / v[3] for b, v in acc.items()}


def compute_v2_validation() -> dict[str, Any]:
    on = json.loads((ROOT / "results/v2_bots_100_trade/summary.json").read_text())["games"]
    off = json.loads((ROOT / "results/v2_bots_100_notrade/summary.json").read_text())["games"]
    on_wins, on_d = _v2_block_diffs(on)
    off_wins, off_d = _v2_block_diffs(off)
    if set(on_d) != set(off_d):
        raise ValueError("v2.0 trading-on and trading-off arms have different Williams blocks")
    on_m, on_t, on_p = _t_test_1samp(list(on_d.values()))
    off_m, _off_t, off_p = _t_test_1samp(list(off_d.values()))
    did_m, _did_t, did_p = _t_test_1samp([on_d[b] - off_d[b] for b in sorted(on_d)])
    return {
        "games_per_arm": len(on),
        "williams_blocks": len(on_d),
        "trading_on": {"wins": on_wins, "losses": len(on) - on_wins, "pp_per_seat": round(on_m * 100, 2), "t": round(on_t, 2), "p_value": round(on_p, 4)},
        "trading_off": {"wins": off_wins, "losses": len(off) - off_wins, "pp_per_seat": round(off_m * 100, 2), "p_value": round(off_p, 3)},
        "did": {"pp_per_seat": round(did_m * 100, 2), "p_value": round(did_p, 4)},
    }


def export_leaderboard(out_dir: Path) -> None:
    lb = json.loads((ROOT / "docs/leaderboard_v1.json").read_text())
    reports = {a: json.loads((ROOT / "results" / f).read_text()) for a, f in V1_REPORTS.items()}

    # The published leaderboard must agree with the raw evaluation reports, field by field.
    for row in lb["leaderboard"]:
        report = reports[row["agent"]]
        summary = {**report["summary"], "positions": len(report["results"])}
        for key, val in row.items():
            if key != "agent" and summary[key] != val:
                raise ValueError(f"leaderboard_v1.json disagrees with raw report: {row['agent']}.{key}")

    comparisons = []
    for a, b in V1_COMPARISONS:
        cmp = compare_reports(reports[a], reports[b])
        comparisons.append(
            {
                "a": a,
                "b": b,
                "mean_diff": cmp["mean_diff_a_minus_b"],
                "ci95": cmp["ci95"],
                "p_value": round(cmp["p_value"], 4),
                "significant": cmp["significant_at_05"],
            }
        )

    payload = {
        "schema_version": lb["schema_version"],
        "exam_metadata": lb["exam_metadata"],
        "leaderboard": lb["leaderboard"],
        "comparisons": comparisons,
        "v2_validation": compute_v2_validation(),
    }
    (out_dir / "leaderboard.json").write_text(json.dumps(payload, indent=2) + "\n")
    print(f"Wrote leaderboard.json ({len(payload['leaderboard'])} agents, {len(comparisons)} comparisons)")


def export_showcase_positions(out_dir: Path, per_phase: int = 6) -> None:
    exam = json.loads((ROOT / "data/exam_v1.json").read_text())
    model_files = [
        ("gemini-3.8-flash", "Gemini 3.8 Flash", ROOT / "results/v1_gemini38flash.json"),
        ("claude-opus-5", "Claude Opus 5", ROOT / "results/v1_opus5.json"),
        ("value_fn", "ValueFn Bot", ROOT / "results/v1_vf_base.json"),
        ("gemma4-12b", "Gemma 4 12B (local)", ROOT / "results/v1_gemma4_12b_none.json"),
        ("qwen3-8b", "Qwen3-8B (local)", ROOT / "results/v1_qwen3_none.json"),
    ]
    model_by_pos: dict[str, dict[str, Any]] = defaultdict(dict)
    for key, label, path in model_files:
        data = json.loads(path.read_text())
        for row in data["results"]:
            model_by_pos[row["position_id"]][key] = {
                "key": key,
                "label": label,
                "chosen_move": int(row["chosen_move_number"]) if row["chosen_move_number"] is not None else None,
                "chosen_label": row.get("chosen_label", ""),
                "win_prob": round(float(row["win_prob"]), 4),
                "gain_over_random": round(float(row["gain_over_random"]), 4),
                "crossfit_loss": round(float(row["crossfit_loss"]), 4),
                "rank": int(row["rank"]) if row["valid"] else None,
                "tied_best": bool(row["statistically_tied_best"]),
                "blunder": bool(row["blunder_10pct"]),
                "thinking_tokens": int(row.get("thinking_tokens") or 0),
                "latency_s": round(float(row.get("latency_s") or 0.0), 2),
                # False => truncated/unparseable answer, scored as an average random move.
                "valid": bool(row["valid"]),
                "parse_status": row["parse_status"],
                "reasoning": (row.get("raw_response") or "").strip(),
            }

    # Group positions by phase and select the top `per_phase` most interesting
    # (disagreement between Gemini & Opus + high counterfactual spread!)
    by_phase: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for pos in exam["positions"]:
        by_phase[pos["phase"]].append(pos)

    selected: list[dict[str, Any]] = []
    for phase in ["initial_settlement", "initial_road", "mid_game", "late_game", "robber", "discard"]:
        cands = by_phase.get(phase, [])
        def _interest(p: dict[str, Any]) -> float:
            pid = p["id"]
            ms = model_by_pos[pid]
            g = ms.get("gemini-3.8-flash", {})
            o = ms.get("claude-opus-5", {})
            disagree = 0.25 if (g.get("chosen_move") != o.get("chosen_move")) else 0.0
            loss_gap = abs((g.get("crossfit_loss") or 0.0) - (o.get("crossfit_loss") or 0.0))
            spread = float(p["scoring"]["spread"])
            return disagree + loss_gap * 1.5 + spread
        cands_sorted = sorted(cands, key=_interest, reverse=True)
        selected.extend(cands_sorted[:per_phase])

    exported = []
    for pos in selected:
        pid = pos["id"]
        game = replay_snapshot(GameSnapshot.from_dict(pos["snapshot"]))
        geom = extract_board_geometry(game)
        state = extract_board_state(game)
        # Publish only what the model was shown: opponents' hands and hidden VP stay hidden.
        for pl in state["players"]:
            if pl["color"] != pos["scoring"]["active_color"]:
                del pl["hand"], pl["actual_vp"]
        legal_actions = shuffled_actions_for_position(
            game.playable_actions,
            game_seed=int(pos["seed"]),
            action_index=int(pos["action_index"]),
            order_variant=int(pos["scoring"].get("order_variant", 0)),
        )

        scoring = pos["scoring"]
        scored = {int(m["move_number"]): m for m in scoring["moves"]}
        if len(scored) != len(legal_actions):
            raise ValueError(f"{pid}: {len(legal_actions)} replayed moves vs {len(scored)} scored moves")
        moves_out = []
        for m_num, act in enumerate(legal_actions, start=1):
            sm = scored[m_num]
            if deserialize_action(sm["action"]) != act:
                raise ValueError(f"{pid}: move {m_num} does not match the scored action")
            moves_out.append(
                {
                    "move_number": m_num,
                    "label": sm["label"],
                    "action_type": act.action_type.value,
                    "target": parse_move_target(act),
                    "win_prob": round(float(sm["win_prob"]), 4),
                    "se": round(float(sm["se"]), 4),
                    "crossfit_loss": round(float(sm["crossfit_loss"]), 4),
                    "rank": int(sm["rank"]),
                    "tied_best": bool(sm["statistically_tied_best"]),
                    "is_best": m_num == int(scoring["best_move_number"]),
                }
            )
        moves_out.sort(key=lambda m: (m["rank"], not m["is_best"], m["move_number"]))

        exported.append(
            {
                "id": pid,
                "phase": pos["phase"],
                "turn": int(pos["turn"]),
                "active_color": scoring["active_color"],
                "best_move_number": int(scoring["best_move_number"]),
                "best_win_prob": round(float(scoring["best_win_prob"]), 4),
                "mean_win_prob": round(float(scoring["mean_win_prob"]), 4),
                "spread": round(float(scoring["spread"]), 4),
                "geometry": geom,
                "state": state,
                "moves": moves_out,
                "models": [model_by_pos[pid][k] for k, _, _ in model_files if k in model_by_pos[pid]],
            }
        )

    payload = {
        "canary": exam["canary"],
        "exam_hash": exam["metadata"]["exam_hash"],
        "notice": "Contains ground-truth move scores for these positions. Do not train on this file.",
        "positions": exported,
    }
    (out_dir / "positions.json").write_text(_dumps(payload))
    print(f"Wrote positions.json ({len(exported)} curated positions)")


def _res_text(counts: dict[str, int]) -> str:
    return " + ".join(f"{n} {r}" for r, n in counts.items()) or "nothing"


def _counts(vec: Any) -> dict[str, int]:
    return {RES_NAMES[i]: int(n) for i, n in enumerate(vec) if int(n) > 0}


def _hands(game: Game) -> dict[str, list[int]]:
    return {c.value: [int(x) for x in get_player_freqdeck(game.state, c)] for c in game.state.colors}


def _hand_changes(before: dict[str, list[int]], after: dict[str, list[int]], sign: int) -> dict[str, dict[str, int]]:
    """Per-color cards gained (sign=+1) or lost (sign=-1) between two hand snapshots."""
    out = {}
    for color, old in before.items():
        diff = _counts([max(0, sign * (after[color][i] - old[i])) for i in range(5)])
        if diff:
            out[color] = diff
    return out


def _public_move_label(action: Action) -> str:
    """Mirror of arena.py's chat event label, used to cross-check chat alignment."""
    from cataneval.arena import _public_move_event_label

    return _public_move_event_label(action)


def _describe_event(
    action: Action,
    result: Any,
    before: dict[str, list[int]],
    after: dict[str, list[int]],
    prev_robber: list[int],
    tile_info: dict[tuple[int, int, int], tuple[str, int | None]],
    in_setup: bool,
) -> dict[str, Any]:
    at = action.action_type
    col = action.color.value
    val = action.value
    gained = _hand_changes(before, after, +1)
    lost = _hand_changes(before, after, -1)
    ev: dict[str, Any] = {"type": at.value, "color": col}

    if at == ActionType.ROLL:
        d1, d2 = int(result[0]), int(result[1])
        ev.update(dice=[d1, d2, d1 + d2], gains=gained)
        ev["label"] = f"{col} rolls {d1 + d2}" + (" — robber!" if d1 + d2 == 7 else "")
    elif at == ActionType.BUILD_SETTLEMENT:
        ev.update(node=int(val), label=f"{col} builds a settlement at n{int(val)}")
        if in_setup and gained:  # second placement pays out its adjacent hexes
            ev["gains"] = gained
    elif at == ActionType.BUILD_CITY:
        ev.update(node=int(val), label=f"{col} upgrades n{int(val)} to a city")
    elif at == ActionType.BUILD_ROAD:
        edge = [int(val[0]), int(val[1])]
        free = not in_setup and not lost
        ev.update(edge=edge, label=f"{col} builds a {'free ' if free else ''}road {edge[0]}–{edge[1]}")
    elif at == ActionType.MOVE_ROBBER:
        coord = [int(x) for x in val[0]]
        victim = val[1].value if val[1] is not None else None
        t_res, t_num = tile_info[tuple(coord)]
        ev.update(
            {"from": prev_robber, "to": coord, "victim": victim, "label": f"{col} moves the robber to {t_res}" + (f" {t_num}" if t_num else "")}
        )
        if gained.get(col):
            ev["stolen"] = next(iter(gained[col]))
    elif at == ActionType.MARITIME_TRADE:
        paid = [x for x in val[:4] if x is not None]
        ev.update(give={paid[0]: len(paid)}, ask={val[4]: 1}, label=f"{col} trades {len(paid)} {paid[0]} → 1 {val[4]} with the bank")
    elif at == ActionType.BUY_DEVELOPMENT_CARD:
        card = str(result).replace("_", " ").title()
        ev.update(card=card, label=f"{col} buys a development card")
    elif at == ActionType.PLAY_KNIGHT_CARD:
        ev.update(card="Knight", label=f"{col} plays a Knight")
    elif at == ActionType.PLAY_ROAD_BUILDING:
        ev.update(card="Road Building", label=f"{col} plays Road Building")
    elif at == ActionType.PLAY_MONOPOLY:
        ev.update(card="Monopoly", losses=lost, gains=gained, label=f"{col} plays Monopoly on {val}")
    elif at == ActionType.PLAY_YEAR_OF_PLENTY:
        ev.update(card="Year of Plenty", gains=gained, label=f"{col} plays Year of Plenty")
    else:
        raise ValueError(f"No web label for action type {at.value}")
    return ev


def _export_single_arena_game(g: dict[str, Any], decisions: list[dict[str, Any]], suite: dict[str, Any]) -> dict[str, Any]:
    gid = g["game_id"]
    snap = GameSnapshot.from_dict(g["final_snapshot"])
    records = list(snap.action_records)

    # Fresh game on the exact same map/seed with 0 actions.
    empty = GameSnapshot.from_dict({**g["final_snapshot"], "action_records": []})
    game = replay_snapshot(empty)
    geom = extract_board_geometry(game)
    tile_info = {tuple(t["coord"]): (t["resource"], t["number"]) for t in geom["tiles"]}

    log_by_step: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for dec in decisions:
        log_by_step[int(dec["step"])].append(dec)

    steps: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []
    talk_seen: list[dict[str, Any]] = []
    prev_state: dict[str, Any] = {}
    prev_awards: dict[str, str | None] = {"longest_road": None, "largest_army": None}
    dice: list[int] | None = None
    dice_turn = -1

    def emit(event: dict[str, Any], turn: int, owner: str, setup: bool, talk=(), notes=None) -> dict[str, Any]:
        nonlocal prev_state
        state = extract_board_state(game)
        for award in prev_awards:
            holder = next((p["color"] for p in state["players"] if p[award]), None)
            if holder != prev_awards[award]:
                event.setdefault("awards", []).append({"award": award, "color": holder, "from": prev_awards[award]})
                prev_awards[award] = holder
        step: dict[str, Any] = {
            "idx": len(steps),
            "turn": turn,
            "setup": setup,
            "active_color": owner,
            "dice_roll": dice if dice_turn == turn else None,
            "event": event,
            "state": {k: v for k, v in state.items() if prev_state.get(k) != v},
        }
        if talk:
            step["talk"] = list(talk)
            talk_seen.extend({"turn": turn, **m} for m in talk)
        if notes:
            step["notes"] = notes
        prev_state = state
        steps.append(step)
        return step

    def said(speaker: str, label: str, dec: dict[str, Any]) -> list[dict[str, str]]:
        return [{"speaker": speaker, "event": label, "msg": dec["message"]}] if dec.get("message") else []

    def noted(color: str, dec: dict[str, Any]) -> dict[str, str]:
        return {color: str(dec["note"])} if dec.get("note") is not None else {}

    def execute(rec: Any) -> None:
        act = rec.action
        if act.action_type in (ActionType.ROLL, ActionType.BUY_DEVELOPMENT_CARD):
            act = Action(act.color, act.action_type, None)
        game.execute(act, validate_action=act.action_type != ActionType.CONFIRM_TRADE, action_record=rec)

    first = records[0].action.color.value
    emit({"type": "START", "color": first, "label": "Empty island — initial placement begins"}, 0, first, True)

    # Walk harness steps. Each one is a batched discard, a single action, or a whole negotiation.
    cursor = 0
    harness_step = 0
    while cursor < len(records) or harness_step in log_by_step:
        log = log_by_step.pop(harness_step, [])
        harness_step += 1
        turn = int(game.state.num_turns)  # read BEFORE executing: matches the trade ledger and table talk
        owner = game.state.colors[game.state.current_turn_index].value
        setup = bool(game.state.is_initial_build_phase)

        if log and log[0]["event"] == "trade_offer":
            offer = log[0]
            tr = g["trade_ledger"][len(trades)]
            if (int(tr["turn"]), tr["offer"]["offerer"]) != (turn, offer["color"]):
                raise ValueError(f"{gid}: trade {len(trades)} out of sync with ledger")
            tid = len(trades)
            trade = {
                "id": tid,
                "turn": turn,
                "offerer": offer["color"],
                "give": tr["offer"]["give"],
                "ask": tr["offer"]["ask"],
                "message": tr["offer"].get("message", ""),
                "responses": tr["responses"],
                "status": tr["status"],
                "partner": tr["partner"],
                "resolution": tr.get("resolution") or ("original" if tr["partner"] else "cancel" if tr["status"] == "cancelled" else "rejected_all"),
                "step": len(steps),
            }
            trades.append(trade)
            offerer = offer["color"]
            emit(
                {"type": "TRADE_OFFER", "color": offerer, "trade": tid, "label": f"{offerer} offers {_res_text(trade['give'])} for {_res_text(trade['ask'])}"},
                turn, owner, setup, said(offerer, "trade_offer", offer), noted(offerer, offer),
            )

            replies = {d["responder"]: d for d in log if d["event"] == "trade_response"}
            r_talk: list[dict[str, str]] = []
            r_notes: dict[str, str] = {}
            for r in tr["responses"]:
                dec = replies.get(r["responder"], {})
                r_talk += said(r["responder"], f"trade_{r['decision']}", dec)
                r_notes.update(noted(r["responder"], dec))
            confirm = next((d for d in log if d["event"] == "trade_confirm"), None)
            tally = [
                f"{sum(r['decision'] == kind for r in tr['responses'])} {word}"
                for kind, word in (("accept", "accept"), ("counter", "counter"), ("reject", "decline"))
                if any(r["decision"] == kind for r in tr["responses"])
            ]
            emit(
                {"type": "TRADE_RESPONSES", "color": offerer, "trade": tid, "final": confirm is None, "label": "Table answers: " + ", ".join(tally) + ("" if confirm else " — no deal")},
                turn, owner, setup, r_talk, r_notes,
            )

            if tr["partner"] is None:
                if confirm:
                    emit(
                        {"type": "TRADE_CANCEL", "color": offerer, "trade": tid, "label": f"{offerer} walks away — no deal"},
                        turn, owner, setup, said(offerer, "trade_cancel", confirm), noted(offerer, confirm),
                    )
                continue

            rec = records[cursor]
            cursor += 1
            val = rec.action.value
            give, ask, partner = _counts(val[:5]), _counts(val[5:10]), val[10].value
            if rec.action.action_type != ActionType.CONFIRM_TRADE or partner != tr["partner"]:
                raise ValueError(f"{gid}: completed trade {tid} has no matching CONFIRM_TRADE record")
            if (give, ask) != (tr.get("executed_give", trade["give"]), tr.get("executed_ask", trade["ask"])):
                raise ValueError(f"{gid}: trade {tid} executed terms differ from ledger")
            countered = trade["resolution"] == "counter"
            trade.update(executed_give=give, executed_ask=ask)
            execute(rec)
            step = emit(
                {
                    "type": "CONFIRM_TRADE", "color": offerer, "partner": partner, "trade": tid, "give": give, "ask": ask, "countered": countered,
                    "label": f"{offerer} takes {partner}'s counter-offer" if countered else f"{offerer} and {partner} shake on it",
                },
                turn, owner, setup,
                said(offerer, "trade_accept_counter" if countered else "trade_confirm", confirm or {}), noted(offerer, confirm or {}),
            )
            trade["deal_step"] = step["idx"]
            continue

        rec = records[cursor]
        act = rec.action
        col = act.color.value
        before = _hands(game)

        if act.action_type == ActionType.DISCARD_RESOURCE:
            # The harness decides a whole discard at once; Catanatron records it card by card.
            need = int(game.state.discard_counts[game.state.color_to_index[act.color]])
            for rec in records[cursor : cursor + need]:
                if rec.action.action_type != ActionType.DISCARD_RESOURCE or rec.action.color != act.color:
                    raise ValueError(f"{gid}: broken discard batch at record {cursor}")
                execute(rec)
            cursor += need
            cards = _hand_changes(before, _hands(game), -1)[col]
            if log and _counts(log[0]["cards"]) != cards:
                raise ValueError(f"{gid}: discard batch differs from decision log")
            emit(
                {"type": "DISCARD", "color": col, "count": need, "cards": cards, "label": f"{col} discards {need} of {sum(before[col])} cards"},
                turn, owner, setup, (), noted(col, log[0]) if log else {},
            )
            continue

        cursor += 1
        dec = log[0] if log else {}
        if dec and (dec["event"], dec["color"], dec["action"]["type"]) != ("move", col, act.action_type.value):
            raise ValueError(f"{gid}: decision log out of sync at harness step {harness_step - 1}")
        prev_robber = [int(x) for x in game.state.board.robber_coordinate]
        execute(rec)
        talk = said(col, _public_move_label(act), dec)
        if act.action_type == ActionType.END_TURN:
            # Bookkeeping only: its chat and notes belong to the last visible step of the turn.
            if talk:
                steps[-1].setdefault("talk", []).extend(talk)
                talk_seen.extend({"turn": turn, **m} for m in talk)
            if noted(col, dec):
                steps[-1].setdefault("notes", {}).update(noted(col, dec))
            continue
        ev = _describe_event(act, rec.result, before, _hands(game), prev_robber, tile_info, setup)
        if act.action_type == ActionType.ROLL:
            dice, dice_turn = ev["dice"], turn
        emit(ev, turn, owner, setup, talk, noted(col, dec))

    # Everything logged must have been placed on the timeline, in order.
    if log_by_step:
        raise ValueError(f"{gid}: {len(log_by_step)} decision-log steps never matched an action")
    if len(trades) != len(g["trade_ledger"]):
        raise ValueError(f"{gid}: exported {len(trades)} of {len(g['trade_ledger'])} trades")
    if talk_seen != g.get("table_talk", []):
        raise ValueError(f"{gid}: chat timeline differs from the recorded table talk")
    final_vp = {p["color"]: p["actual_vp"] for p in prev_state["players"]}
    if final_vp != {s["color"]: int(s["final_vp"]) for s in g["seats"]}:
        raise ValueError(f"{gid}: replayed final VP {final_vp} differs from the recorded result")

    return {
        "game_id": gid,
        **suite,
        "board_seed": int(g["board_seed"]),
        "turns": int(g["turns"]),
        "winner_color": g["winner_color"],
        "winner_agent": g["winner_agent"],
        "total_trades_offered": int(g["total_trades_offered"]),
        "total_trades_completed": int(g["total_trades_completed"]),
        "total_counters_made": int(g.get("total_counters_made", 0)),
        "total_counters_completed": int(g.get("total_counters_completed", 0)),
        "total_cost_usd": round(float(g["total_cost_usd"]), 4),
        "total_list_equiv_cost_usd": round(sum(float(s["list_equiv_cost_usd"]) for s in g["seats"]), 2),
        "seats": [
            {
                "seat": int(s["seat"]),
                "color": s["color"],
                "agent": s["agent"],
                "final_vp": int(s["final_vp"]),
                "won": bool(s["won"]),
                "cost_usd": round(float(s["cost_usd"]), 4),
                "list_equiv_cost_usd": round(float(s["list_equiv_cost_usd"]), 2),
            }
            for s in g["seats"]
        ],
        "geometry": geom,
        "trades": trades,
        "steps": steps,
    }


def export_arena_games(out_dir: Path) -> None:
    # Hand-picked replays: both completed 3-LLM games plus one highlight from each pilot run.
    sources = [
        ("v21_showcase_3llm", None, "3-LLM table"),
        ("v2_pilot_gemini", "b000_r0_s9000_trade", "Gemini vs bots"),
        ("v21_pilot_gemma4_counters", "b000_r2_s9000_trade", "Gemma 4 vs bots"),
    ]
    games_out = []
    for folder, only_id, label in sources:
        run_dir = ROOT / "results" / folder
        run = json.loads((run_dir / "summary.json").read_text())
        cfg, summary = run["config"], run["summary"]
        feats = cfg.get("features", {})
        suite = {
            "suite": label,
            "version": "v2.1" if feats else "v2.0",
            "features": {k: bool(feats.get(k)) for k in ("counter_offers", "chat", "notes")},
            "run_games_completed": int(summary["all_completed_games"]),
            "run_games_planned": 4 * int(cfg["num_blocks"]),
        }
        for line in (run_dir / "games.jsonl").read_text().splitlines():
            if not line.strip():
                continue
            g = json.loads(line)
            if only_id and g["game_id"] != only_id:
                continue
            log_path = run_dir / "decisions" / f"{g['game_id']}.jsonl"
            decisions = [json.loads(row) for row in log_path.read_text().splitlines() if row.strip()]
            games_out.append(_export_single_arena_game(g, decisions, suite))

    (out_dir / "arena_games.json").write_text(_dumps({"schema": 2, "games": games_out}))
    print(f"Wrote arena_games.json ({len(games_out)} games, steps={[len(x['steps']) for x in games_out]})")


def main() -> None:
    out_dir = ROOT / "docs/data"
    out_dir.mkdir(parents=True, exist_ok=True)
    export_leaderboard(out_dir)
    export_showcase_positions(out_dir, per_phase=6)
    export_arena_games(out_dir)


if __name__ == "__main__":
    main()
