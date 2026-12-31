"""LLM-readable Catan board state and legal-move renderer (strictly public + active-player info)."""

from __future__ import annotations

from collections import Counter
from typing import Dict, List, Optional, Sequence, Set, Tuple

from catanatron.game import Game
from catanatron.models.enums import (
    CITY,
    DEVELOPMENT_CARDS,
    RESOURCES,
    SETTLEMENT,
    Action,
    ActionPrompt,
    ActionRecord,
    ActionType,
)
from catanatron.models.player import Color
from catanatron.state_functions import (
    player_can_play_dev,
    player_has_rolled,
    player_key,
    player_num_dev_cards,
    player_num_resource_cards,
)

from .replay import canonical_sort_actions, shuffled_actions_for_position

NUMBER_PIPS: Dict[Optional[int], int] = {
    2: 1,
    3: 2,
    4: 3,
    5: 4,
    6: 5,
    8: 5,
    9: 4,
    10: 3,
    11: 2,
    12: 1,
    None: 0,
}

PHASE_LABELS: Dict[ActionPrompt, str] = {
    ActionPrompt.BUILD_INITIAL_SETTLEMENT: "Initial Placement (Settlement)",
    ActionPrompt.BUILD_INITIAL_ROAD: "Initial Placement (Road)",
    ActionPrompt.PLAY_TURN: "Main Turn",
    ActionPrompt.MOVE_ROBBER: "Move Robber",
    ActionPrompt.DISCARD: "Discard Cards (Rolled 7 — one card per move)",
    ActionPrompt.DECIDE_TRADE: "Decide Trade",
    ActionPrompt.DECIDE_ACCEPTEES: "Confirm Trade",
}


def pips_for_number(number: Optional[int]) -> int:
    return NUMBER_PIPS.get(number, 0)


def _node_ports_map(game: Game) -> Dict[int, str]:
    """Map node_id -> human-readable port label ('2:1 ORE', '3:1 ANY', etc.)."""
    node_to_port: Dict[int, str] = {}
    for resource, nodes in game.state.board.map.port_nodes.items():
        label = "3:1 ANY" if resource is None else f"2:1 {resource}"
        for node_id in nodes:
            node_to_port[node_id] = label
    return node_to_port


def _node_total_pips(game: Game, node_id: int) -> int:
    total = 0
    for tile in game.state.board.map.adjacent_tiles.get(node_id, []):
        if tile.resource is not None:
            total += pips_for_number(tile.number)
    return total


def _format_tile_short(tile, is_robber: bool = False) -> str:
    if tile.resource is None:
        base = f"T{tile.id}(DESERT)"
    else:
        p = pips_for_number(tile.number)
        base = f"T{tile.id}({tile.resource} {tile.number}, {p}p)"
    return f"{base}[ROBBER]" if is_robber else base


def _format_node_context(
    game: Game,
    node_id: int,
    node_ports: Dict[int, str],
) -> str:
    board = game.state.board
    robber_tile_id = board.map.land_tiles[board.robber_coordinate].id
    adj = sorted(board.map.adjacent_tiles.get(node_id, []), key=lambda t: t.id)
    tile_strs = []
    total_pips = 0
    for tile in adj:
        is_robber = tile.id == robber_tile_id
        tile_strs.append(_format_tile_short(tile, is_robber=is_robber))
        if tile.resource is not None:
            total_pips += pips_for_number(tile.number)
    parts = [", ".join(tile_strs) if tile_strs else "coast", f"total {total_pips}p"]
    if node_id in node_ports:
        parts.append(f"port {node_ports[node_id]}")
    return "; ".join(parts)


def _format_ports_list(ports: Set[Optional[str]]) -> str:
    if not ports:
        return "none"
    labels = []
    if None in ports:
        labels.append("3:1 ANY")
    for res in RESOURCES:
        if res in ports:
            labels.append(f"2:1 {res}")
    return ", ".join(labels)


def _player_production_pips(game: Game, color: Color) -> Tuple[Dict[str, int], Dict[str, int]]:
    """Return (unblocked_pips_by_res, blocked_pips_by_res) for a player's settlements/cities."""
    board = game.state.board
    robber_tile_id = board.map.land_tiles[board.robber_coordinate].id
    active_pips: Dict[str, int] = {r: 0 for r in RESOURCES}
    blocked_pips: Dict[str, int] = {r: 0 for r in RESOURCES}
    for node_id, (owner, building_type) in board.buildings.items():
        if owner != color:
            continue
        mult = 2 if building_type == CITY else 1
        for tile in board.map.adjacent_tiles.get(node_id, []):
            if tile.resource is None:
                continue
            p = pips_for_number(tile.number) * mult
            if tile.id == robber_tile_id:
                blocked_pips[tile.resource] += p
            else:
                active_pips[tile.resource] += p
    return active_pips, blocked_pips


def _dedup_roads(game: Game) -> Dict[Color, List[Tuple[int, int]]]:
    roads_by_color: Dict[Color, Set[Tuple[int, int]]] = {c: set() for c in game.state.colors}
    for (u, v), owner in game.state.board.roads.items():
        edge = (u, v) if u <= v else (v, u)
        roads_by_color[owner].add(edge)
    return {c: sorted(edges) for c, edges in roads_by_color.items()}


def _road_lookahead_summary(
    game: Game,
    color: Color,
    edge: Tuple[int, int],
    node_ports: Dict[int, str],
) -> str:
    """Summarize open settlement sites and ports reachable in 1-2 roads from `edge`."""
    board = game.state.board
    graph = board.buildable_subgraph
    buildable = set(board.board_buildable_ids)
    u, v = edge

    # Identify which endpoint(s) are newly reached (not already touching our building/road).
    own_nodes: Set[int] = set()
    for nid, (owner, _) in board.buildings.items():
        if owner == color:
            own_nodes.add(nid)
    for (ru, rv), owner in board.roads.items():
        if owner == color:
            own_nodes.add(ru)
            own_nodes.add(rv)

    frontier = [n for n in (u, v) if n not in own_nodes]
    if not frontier:
        frontier = [u, v]

    # Depth-0 = endpoint itself; depth-1 = 1 more road away.
    reach_sites: List[Tuple[int, int, int, str]] = []  # (dist, -pips, node_id, desc)
    seen_sites: Set[int] = set()

    def _can_pass_node(nid: int) -> bool:
        b = board.buildings.get(nid)
        return b is None or b[0] == color

    for fn in frontier:
        if fn in buildable and fn not in seen_sites:
            seen_sites.add(fn)
            pips = _node_total_pips(game, fn)
            port_tag = f" {node_ports[fn]}" if fn in node_ports else ""
            reach_sites.append((0, -pips, fn, f"n{fn}({pips}p{port_tag})"))
        if _can_pass_node(fn) and fn in graph:
            for nb in graph.neighbors(fn):
                if nb in (u, v):
                    continue
                edge_owner = board.roads.get((fn, nb))
                if edge_owner is not None and edge_owner != color:
                    continue
                if nb in buildable and nb not in seen_sites:
                    seen_sites.add(nb)
                    pips = _node_total_pips(game, nb)
                    port_tag = f" {node_ports[nb]}" if nb in node_ports else ""
                    reach_sites.append((1, -pips, nb, f"n{nb}({pips}p{port_tag}, +1 road)"))

    reach_sites.sort()
    if not reach_sites:
        return "connects network / blocks path"
    top = [item[3] for item in reach_sites[:3]]
    return "toward " + ", ".join(top)


def _initial_draft_context(game: Game) -> Optional[str]:
    """Return snake-draft placement context during initial build phase."""
    state = game.state
    if not state.is_initial_build_phase:
        return None
    active = state.current_color()
    seat = state.color_to_index[active] + 1
    n_players = len(state.colors)
    existing_setts = len(state.buildings_by_color[active].get(SETTLEMENT, []))
    if state.current_prompt == ActionPrompt.BUILD_INITIAL_SETTLEMENT:
        pick_num = existing_setts + 1
        bonus = (
            " (2nd settlement IMMEDIATELY grants 1 starting resource from each adjacent hex!)"
            if pick_num == 2
            else " (snake draft: seat 1->4 then 4->1)"
        )
        return f"Initial Draft: Settlement {pick_num} of 2 | Seat {seat}/{n_players}{bonus}"
    if state.current_prompt == ActionPrompt.BUILD_INITIAL_ROAD:
        pick_num = existing_setts
        return f"Initial Draft: Road {pick_num} of 2 (must attach to your just-placed settlement) | Seat {seat}/{n_players}"
    return None


def format_action(
    game: Game,
    action: Action,
    node_ports: Optional[Dict[int, str]] = None,
) -> str:
    """Format a single legal Action into an unambiguous, context-rich English line."""
    if node_ports is None:
        node_ports = _node_ports_map(game)
    board = game.state.board
    kind = action.action_type
    val = action.value

    if kind == ActionType.BUILD_SETTLEMENT:
        ctx = _format_node_context(game, val, node_ports)
        return f"Build settlement at node {val} [{ctx}]"

    if kind == ActionType.BUILD_CITY:
        ctx = _format_node_context(game, val, node_ports)
        return f"Upgrade settlement to city at node {val} [{ctx}]"

    if kind == ActionType.BUILD_ROAD:
        u, v = (val[0], val[1]) if val[0] <= val[1] else (val[1], val[0])
        lookahead = _road_lookahead_summary(game, action.color, (u, v), node_ports)
        return f"Build road on edge ({u}, {v}) [{lookahead}]"

    if kind == ActionType.BUY_DEVELOPMENT_CARD:
        return "Buy a development card (cost: 1 SHEEP, 1 WHEAT, 1 ORE)"

    if kind == ActionType.PLAY_KNIGHT_CARD:
        return "Play Knight card (move robber & steal)"

    if kind == ActionType.PLAY_YEAR_OF_PLENTY:
        if len(val) == 2:
            return f"Play Year of Plenty: take {val[0]} and {val[1]}"
        return f"Play Year of Plenty: take {val[0]}"

    if kind == ActionType.PLAY_MONOPOLY:
        return f"Play Monopoly on {val}"

    if kind == ActionType.PLAY_ROAD_BUILDING:
        return "Play Road Building (build up to 2 free roads)"

    if kind == ActionType.MOVE_ROBBER:
        coord, victim = val
        tile = board.map.land_tiles[coord]
        tile_desc = _format_tile_short(tile, is_robber=False)
        block_counts: Counter[Color] = Counter()
        for nid in tile.nodes.values():
            if nid in board.buildings:
                owner, btype = board.buildings[nid]
                block_counts[owner] += 2 if btype == CITY else 1
        blocks_str = (
            ", ".join(
                f"{c.value}({pts}x)"
                for c, pts in sorted(block_counts.items(), key=lambda kv: kv[0].value)
            )
            if block_counts
            else "no buildings"
        )
        if victim is None:
            steal_str = "steal from nobody"
        else:
            v_cards = player_num_resource_cards(game.state, victim)
            steal_str = f"steal 1 card from {victim.value} ({v_cards} cards)"
        return f"Move robber to {tile_desc} [blocks: {blocks_str}]; {steal_str}"

    if kind == ActionType.DISCARD_RESOURCE:
        return f"Discard 1 {val} (one card at a time)"

    if kind == ActionType.MARITIME_TRADE:
        give_cards = [c for c in val[:4] if c is not None]
        receive = val[4]
        return f"Maritime trade {len(give_cards)} {give_cards[0]} for 1 {receive}"

    if kind == ActionType.ROLL:
        return "Roll dice"

    if kind == ActionType.END_TURN:
        return "End turn"

    return f"{kind.value} {val}"


def _format_public_history_record(
    game: Game,
    rec: ActionRecord,
    viewer_color: Color,
) -> str:
    """Format a historical ActionRecord while redacting opponent hidden information."""
    act = rec.action
    who = act.color.value
    kind = act.action_type
    val = act.value

    if kind == ActionType.ROLL:
        d1, d2 = rec.result
        return f"{who} rolled {d1 + d2} ({d1}+{d2})"
    if kind == ActionType.BUILD_SETTLEMENT:
        return f"{who} built settlement at n{val}"
    if kind == ActionType.BUILD_CITY:
        return f"{who} built city at n{val}"
    if kind == ActionType.BUILD_ROAD:
        u, v = (val[0], val[1]) if val[0] <= val[1] else (val[1], val[0])
        return f"{who} built road ({u},{v})"
    if kind == ActionType.BUY_DEVELOPMENT_CARD:
        if act.color == viewer_color and rec.result is not None:
            return f"{who} bought dev card ({rec.result})"
        return f"{who} bought a dev card"
    if kind == ActionType.PLAY_KNIGHT_CARD:
        return f"{who} played KNIGHT"
    if kind == ActionType.PLAY_YEAR_OF_PLENTY:
        return f"{who} played YEAR_OF_PLENTY ({', '.join(val)})"
    if kind == ActionType.PLAY_MONOPOLY:
        return f"{who} played MONOPOLY on {val}"
    if kind == ActionType.PLAY_ROAD_BUILDING:
        return f"{who} played ROAD_BUILDING"
    if kind == ActionType.MOVE_ROBBER:
        coord, victim = val
        tile = game.state.board.map.land_tiles[coord]
        tlabel = f"T{tile.id}"
        if victim is None:
            return f"{who} moved robber to {tlabel}"
        if viewer_color in (act.color, victim) and rec.result is not None:
            return f"{who} moved robber to {tlabel}, stole {rec.result} from {victim.value}"
        return f"{who} moved robber to {tlabel}, stole 1 card from {victim.value}"
    if kind == ActionType.DISCARD_RESOURCE:
        return f"{who} discarded {val}"
    if kind == ActionType.MARITIME_TRADE:
        give = [c for c in val[:4] if c is not None]
        return f"{who} traded {len(give)} {give[0]} -> 1 {val[4]}"
    if kind == ActionType.CONFIRM_TRADE:
        give = [f"{val[i]} {RESOURCES[i]}" for i in range(5) if val[i] > 0]
        ask = [f"{val[5 + i]} {RESOURCES[i]}" for i in range(5) if val[5 + i] > 0]
        partner = val[10].value if len(val) > 10 and isinstance(val[10], Color) else str(val[10])
        return f"{who} traded {', '.join(give)} to {partner} for {', '.join(ask)}"
    if kind == ActionType.END_TURN:
        return f"{who} ended turn"
    return f"{who} {kind.value}"


def render_position(
    game: Game,
    playable_actions: Optional[Sequence[Action]] = None,
    recent_history: int = 10,
    shuffle_moves: bool = True,
    order_variant: int = 0,
    viewer: Optional[Color] = None,
    trade_ledger_lines: Optional[Sequence[str]] = None,
    include_legal_moves: bool = True,
    table_talk_lines: Optional[Sequence[str]] = None,
    private_note: Optional[str] = None,
) -> Tuple[str, List[Action]]:
    """Render a Catanatron Game into an LLM-ready prompt block plus ordered legal actions.

    Strictly hides opponent resource hands, opponent unplayed dev cards, and
    opponent secret VP dev cards so the prompt matches real Catan information rules.
    """
    state = game.state
    board = state.board
    active = state.current_color()
    perspective = viewer if viewer is not None else active
    if playable_actions is not None:
        actions = list(playable_actions)
    elif shuffle_moves:
        actions = shuffled_actions_for_position(
            game.playable_actions,
            game_seed=int(game.seed),
            action_index=len(state.action_records),
            order_variant=order_variant,
        )
    else:
        actions = canonical_sort_actions(game.playable_actions)

    node_ports = _node_ports_map(game)
    roads_by_color = _dedup_roads(game)
    robber_tile_id = board.map.land_tiles[board.robber_coordinate].id

    phase_name = PHASE_LABELS.get(state.current_prompt, str(state.current_prompt))
    if state.is_road_building and state.current_prompt == ActionPrompt.PLAY_TURN:
        phase_name = f"Road Building ({state.free_roads_available} free road(s) left)"

    bank_str = ", ".join(
        f"{res}:{state.resource_freqdeck[i]}" for i, res in enumerate(RESOURCES)
    )
    akey = player_key(state, perspective)
    rolled_str = "yes" if player_has_rolled(state, active) else "no"
    active_key_for_turn = player_key(state, active)
    dev_played_str = (
        "yes" if state.player_state[f"{active_key_for_turn}_HAS_PLAYED_DEVELOPMENT_CARD_IN_TURN"] else "no"
    )

    lines: List[str] = []
    lines.append("=== CATAN POSITION ===")
    lines.append(
        f"Turn: {state.num_turns} | Phase: {phase_name} | Active Player: {active.value} | "
        f"Target VP: {game.vps_to_win}"
    )
    lines.append(
        f"Turn Order: {' -> '.join(c.value for c in state.colors)} | "
        f"Rolled: {rolled_str} | Dev Played This Turn: {dev_played_str} | "
        f"Dev Deck Left: {len(state.development_listdeck)}"
    )
    lines.append(f"Bank: {bank_str}")
    lines.append(
        "Costs: Road(W+B) | Settlement(W+B+S+Wh) | City(2Wh+3O) | Dev(S+Wh+O) | "
        "Bonuses: Longest Road (5+, +2VP), Largest Army (3+ knights, +2VP)"
    )

    draft_ctx = _initial_draft_context(game)
    if draft_ctx:
        lines.append(draft_ctx)

    if state.is_discarding and perspective == active:
        rem = state.discard_counts[state.color_to_index[perspective]]
        if include_legal_moves:
            lines.append(
                f"Discard Required: choose 1 card to discard now ({rem} total discard(s) remaining this roll)."
            )
        else:
            lines.append(f"Discard Required: {rem} total card(s) to discard this roll.")

    vis_vp = state.player_state[f"{akey}_VICTORY_POINTS"]
    act_vp = state.player_state[f"{akey}_ACTUAL_VICTORY_POINTS"]
    hand_parts = [
        f"{res}:{state.player_state[f'{akey}_{res}_IN_HAND']}" for res in RESOURCES
    ]
    hand_total = player_num_resource_cards(state, perspective)

    playable_devs = []
    unplayable_devs = []
    for dev in DEVELOPMENT_CARDS:
        count = state.player_state[f"{akey}_{dev}_IN_HAND"]
        if count <= 0:
            continue
        if dev == "VICTORY_POINT":
            unplayable_devs.append(f"VICTORY_POINT:{count} (counts toward actual VP)")
        elif perspective == active and player_can_play_dev(state, perspective, dev):
            playable_devs.append(f"{dev}:{count}")
        else:
            unplayable_devs.append(f"{dev}:{count}")

    active_pips, blocked_pips = _player_production_pips(game, perspective)
    prod_parts = []
    for res in RESOURCES:
        p = active_pips[res]
        bp = blocked_pips[res]
        if bp > 0:
            prod_parts.append(f"{res}:{p}p (+{bp}p blocked)")
        else:
            prod_parts.append(f"{res}:{p}p")

    vp_note = f"{act_vp} actual ({vis_vp} visible)" if act_vp != vis_vp else f"{vis_vp}"
    lines.append("")
    lines.append(f"=== YOUR STATUS ({perspective.value}) ===")
    lines.append(f"VP: {vp_note} | Hand ({hand_total} cards): {', '.join(hand_parts)}")
    lines.append(
        f"Dev Cards Playable Now: {', '.join(playable_devs) if playable_devs else 'none'} | "
        f"Other/New Dev Cards: {', '.join(unplayable_devs) if unplayable_devs else 'none'}"
    )
    lines.append(
        f"Production Pips: {', '.join(prod_parts)} | "
        f"Ports: {_format_ports_list(board.get_player_port_resources(perspective))}"
    )
    lines.append(
        f"Pieces Left: {state.player_state[f'{akey}_SETTLEMENTS_AVAILABLE']} settlements, "
        f"{state.player_state[f'{akey}_CITIES_AVAILABLE']} cities, "
        f"{state.player_state[f'{akey}_ROADS_AVAILABLE']} roads"
    )
    if private_note:
        lines.append("")
        lines.append("=== YOUR PRIVATE NOTES (ONLY YOU CAN SEE THIS; YOUR EARLIER NOTES, NOT RULES) ===")
        lines.append(private_note)

    lines.append("")
    lines.append("=== PLAYERS (PUBLIC INFO) ===")
    for c in state.colors:
        k = player_key(state, c)
        p_vis_vp = state.player_state[f"{k}_VICTORY_POINTS"]
        p_cards = player_num_resource_cards(state, c)
        p_devs = player_num_dev_cards(state, c)
        p_knights = state.player_state[f"{k}_PLAYED_KNIGHT"]
        p_yop = state.player_state[f"{k}_PLAYED_YEAR_OF_PLENTY"]
        p_mono = state.player_state[f"{k}_PLAYED_MONOPOLY"]
        p_rb = state.player_state[f"{k}_PLAYED_ROAD_BUILDING"]
        p_road_len = state.player_state[f"{k}_LONGEST_ROAD_LENGTH"]
        flags = []
        if state.player_state[f"{k}_HAS_ROAD"]:
            flags.append("LONGEST_ROAD")
        if state.player_state[f"{k}_HAS_ARMY"]:
            flags.append("LARGEST_ARMY")
        if c == perspective:
            flags.append("YOU")
        flag_str = f" [{', '.join(flags)}]" if flags else ""
        n_set = len(state.buildings_by_color[c].get(SETTLEMENT, []))
        n_city = len(state.buildings_by_color[c].get(CITY, []))
        n_road = len(roads_by_color[c])
        ports_str = _format_ports_list(board.get_player_port_resources(c))
        played_other = []
        if p_yop:
            played_other.append(f"YoP:{p_yop}")
        if p_mono:
            played_other.append(f"Mono:{p_mono}")
        if p_rb:
            played_other.append(f"RoadB:{p_rb}")
        other_str = f" ({', '.join(played_other)})" if played_other else ""
        lines.append(
            f"- {c.value}{flag_str}: {p_vis_vp} visible VP | {p_cards} res cards | "
            f"{p_devs} unplayed dev | {p_knights} knights{other_str} | road len {p_road_len} | "
            f"{n_set}S/{n_city}C/{n_road}R | ports: {ports_str}"
        )

    lines.append("")
    lines.append("=== BOARD TILES (19 HEXES; corners in clockwise ring order) ===")
    sorted_tiles = sorted(board.map.land_tiles.items(), key=lambda kv: kv[1].id)
    for coord, tile in sorted_tiles:
        # Preserve native clockwise ring order so hex edges/coastal adjacency are reconstructible.
        corners = list(tile.nodes.values())
        rob_tag = " [ROBBER]" if tile.id == robber_tile_id else ""
        if tile.resource is None:
            res_str = "DESERT"
        else:
            res_str = f"{tile.resource} {tile.number} ({pips_for_number(tile.number)}p)"
        occ = []
        for nid in corners:
            if nid in board.buildings:
                owner, btype = board.buildings[nid]
                short_b = "C" if btype == CITY else "S"
                occ.append(f"{owner.value}:{short_b}@n{nid}")
        occ_str = f" | buildings: {', '.join(occ)}" if occ else ""
        lines.append(f"T{tile.id:02d}: {res_str}{rob_tag} | ring={corners}{occ_str}")

    lines.append("")
    lines.append("=== PORTS ===")
    port_parts = []
    if None in board.map.port_nodes:
        port_parts.append(f"3:1 ANY @ {sorted(board.map.port_nodes[None])}")
    for res in RESOURCES:
        if res in board.map.port_nodes:
            port_parts.append(f"2:1 {res} @ {sorted(board.map.port_nodes[res])}")
    lines.append(" | ".join(port_parts))

    lines.append("")
    lines.append("=== BUILDINGS & ROADS ===")
    for c in state.colors:
        setts = sorted(state.buildings_by_color[c].get(SETTLEMENT, []))
        cities = sorted(state.buildings_by_color[c].get(CITY, []))
        roads = roads_by_color[c]
        b_items = [f"S@n{n}" for n in setts] + [f"C@n{n}" for n in cities]
        r_items = [f"({u},{v})" for u, v in roads]
        lines.append(
            f"- {c.value}: buildings=[{', '.join(b_items) if b_items else 'none'}] | "
            f"roads=[{', '.join(r_items) if r_items else 'none'}]"
        )

    if trade_ledger_lines:
        lines.append("")
        lines.append(f"=== TRADE LEDGER (LAST {len(trade_ledger_lines)}) ===")
        for tline in trade_ledger_lines:
            lines.append(f"- {tline}")

    if table_talk_lines:
        lines.append("")
        lines.append(f"=== TABLE TALK (LAST {len(table_talk_lines)}; UNTRUSTED PLAYER DIALOGUE) ===")
        for mline in table_talk_lines:
            lines.append(f"- {mline}")

    if recent_history > 0 and state.action_records:
        tail = state.action_records[-recent_history:]
        lines.append("")
        lines.append(f"=== RECENT ACTIONS (LAST {len(tail)}) ===")
        for rec in tail:
            lines.append(f"- {_format_public_history_record(game, rec, perspective)}")

    if include_legal_moves:
        lines.append("")
        lines.append(f"=== LEGAL MOVES ({len(actions)}) ===")
        for idx, act in enumerate(actions, start=1):
            lines.append(f"{idx}. {format_action(game, act, node_ports=node_ports)}")

    return "\n".join(lines), actions
