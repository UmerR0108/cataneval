"""Deterministic serialization, canonical/shuffled move ordering, and exact replay for Catanatron."""

from __future__ import annotations

import hashlib
import random
import sys
from dataclasses import dataclass
from typing import Callable, Any, Dict, List, Optional, Sequence, Tuple

from catanatron.game import Game
from catanatron.models.enums import Action, ActionRecord, ActionType
from catanatron.models.player import Color
from catanatron.players import ValueFunctionPlayer
from catanatron.state_functions import player_resource_freqdeck_contains

COLOR_BY_VALUE: Dict[str, Color] = {c.value: c for c in Color}
ACTION_TYPE_BY_VALUE: Dict[str, ActionType] = {t.value: t for t in ActionType}

ACTION_TYPE_ORDER: Dict[ActionType, int] = {
    ActionType.BUILD_CITY: 0,
    ActionType.BUILD_SETTLEMENT: 1,
    ActionType.BUILD_ROAD: 2,
    ActionType.BUY_DEVELOPMENT_CARD: 3,
    ActionType.PLAY_KNIGHT_CARD: 4,
    ActionType.PLAY_YEAR_OF_PLENTY: 5,
    ActionType.PLAY_MONOPOLY: 6,
    ActionType.PLAY_ROAD_BUILDING: 7,
    ActionType.MOVE_ROBBER: 8,
    ActionType.DISCARD_RESOURCE: 9,
    ActionType.MARITIME_TRADE: 10,
    ActionType.OFFER_TRADE: 11,
    ActionType.ACCEPT_TRADE: 12,
    ActionType.REJECT_TRADE: 13,
    ActionType.CONFIRM_TRADE: 14,
    ActionType.CANCEL_TRADE: 15,
    ActionType.ROLL: 16,
    ActionType.END_TURN: 17,
}


def check_hash_seed() -> bool:
    """Return True if the Python interpreter is running with hash randomization disabled (PYTHONHASHSEED=0)."""
    return sys.flags.hash_randomization == 0


def derive_seed(*parts: Any) -> int:
    """Deterministic 64-bit seed independent of PYTHONHASHSEED and process."""
    h = hashlib.blake2b(digest_size=8)
    for part in parts:
        h.update(str(part).encode("utf-8"))
        h.update(b"|")
    return int.from_bytes(h.digest(), "big")


def encode_value(value: Any) -> Any:
    """Encode an Action.value or ActionRecord.result into JSON-safe primitives."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Color):
        return {"__color__": value.value}
    if isinstance(value, tuple):
        return {"__tuple__": [encode_value(v) for v in value]}
    if isinstance(value, list):
        return [encode_value(v) for v in value]
    raise TypeError(f"Unsupported value type for JSON encoding: {type(value)!r} ({value!r})")


def decode_value(data: Any) -> Any:
    """Decode a JSON-encoded Action.value or ActionRecord.result back to Python objects."""
    if data is None or isinstance(data, (bool, int, float, str)):
        return data
    if isinstance(data, dict):
        if "__color__" in data:
            return COLOR_BY_VALUE[data["__color__"]]
        if "__tuple__" in data:
            return tuple(decode_value(v) for v in data["__tuple__"])
        raise ValueError(f"Unknown tagged dict in decoded value: {data!r}")
    if isinstance(data, list):
        return [decode_value(v) for v in data]
    raise TypeError(f"Unsupported JSON value type: {type(data)!r}")


def serialize_action(action: Action) -> Dict[str, Any]:
    return {
        "color": action.color.value,
        "type": action.action_type.value,
        "value": encode_value(action.value),
    }


def deserialize_action(data: Dict[str, Any]) -> Action:
    return Action(
        color=COLOR_BY_VALUE[data["color"]],
        action_type=ACTION_TYPE_BY_VALUE[data["type"]],
        value=decode_value(data["value"]),
    )


def serialize_action_record(record: ActionRecord) -> Dict[str, Any]:
    return {
        "action": serialize_action(record.action),
        "result": encode_value(record.result),
    }


def deserialize_action_record(data: Dict[str, Any]) -> ActionRecord:
    return ActionRecord(
        action=deserialize_action(data["action"]),
        result=decode_value(data["result"]),
    )


def canonical_action_key(action: Action) -> Tuple[int, str, str]:
    """Deterministic sort key for any Catanatron Action."""
    order = ACTION_TYPE_ORDER.get(action.action_type, 99)
    val = action.value
    if val is None:
        val_key = ""
    elif isinstance(val, tuple):
        parts = []
        for item in val:
            if item is None:
                parts.append("")
            elif isinstance(item, Color):
                parts.append(item.value)
            elif isinstance(item, int):
                parts.append(f"{item:06d}")
            elif isinstance(item, tuple):
                parts.append(",".join(f"{x:+04d}" if isinstance(x, int) else str(x) for x in item))
            else:
                parts.append(str(item))
        val_key = "|".join(parts)
    elif isinstance(val, int):
        val_key = f"{val:06d}"
    else:
        val_key = str(val)
    return (order, action.action_type.value, val_key)


def canonical_sort_actions(actions: Sequence[Action]) -> List[Action]:
    """Return actions sorted into a deterministic canonical order."""
    return sorted(actions, key=canonical_action_key)


def shuffled_actions_for_position(
    actions: Sequence[Action],
    game_seed: int,
    action_index: int,
    order_variant: int = 0,
) -> List[Action]:
    """Return actions in a fixed deterministic shuffle so move index is not confounded with move type."""
    ordered = canonical_sort_actions(actions)
    rng = random.Random(derive_seed("move_order", game_seed, action_index, order_variant))
    rng.shuffle(ordered)
    return ordered


@dataclass(frozen=True)
class GameSnapshot:
    """Lossless, JSON-serializable snapshot of a Catanatron game state."""

    seed: int
    action_records: Tuple[ActionRecord, ...]
    vps_to_win: int = 10
    discard_limit: int = 7
    friendly_robber: bool = False
    number_placement: str = "official_spiral"
    fixed_seating: bool = False

    @classmethod
    def from_game(cls, game: Game) -> "GameSnapshot":
        fixed_colors = (Color.RED, Color.BLUE, Color.ORANGE, Color.WHITE)
        # Detect if game used v2 fixed seating (doesn't match default State.__init__ shuffle).
        probe = random.Random(int(game.seed)).sample(list(fixed_colors), 4)
        is_fixed = (tuple(game.state.colors) == fixed_colors) and (tuple(probe) != fixed_colors)
        return cls(
            seed=int(game.seed),
            action_records=tuple(game.state.action_records),
            vps_to_win=int(game.vps_to_win),
            discard_limit=int(game.state.discard_limit),
            friendly_robber=bool(game.friendly_robber),
            number_placement="official_spiral",
            fixed_seating=is_fixed,
        )

    def to_dict(self) -> Dict[str, Any]:
        d = {
            "seed": self.seed,
            "vps_to_win": self.vps_to_win,
            "discard_limit": self.discard_limit,
            "friendly_robber": self.friendly_robber,
            "number_placement": self.number_placement,
            "action_records": [serialize_action_record(r) for r in self.action_records],
        }
        if self.fixed_seating:
            d["fixed_seating"] = True
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "GameSnapshot":
        return cls(
            seed=int(data["seed"]),
            vps_to_win=int(data.get("vps_to_win", 10)),
            discard_limit=int(data.get("discard_limit", 7)),
            friendly_robber=bool(data.get("friendly_robber", False)),
            number_placement=str(data.get("number_placement", "official_spiral")),
            fixed_seating=bool(data.get("fixed_seating", False)),
            action_records=tuple(
                deserialize_action_record(r) for r in data["action_records"]
            ),
        )


def make_default_players(value_fn: str = "base") -> List[ValueFunctionPlayer]:
    """Create the standard 4-player Catanatron seating pool."""
    params = ValueFunctionPlayer.Params(value_fn=value_fn)
    return [
        ValueFunctionPlayer(Color.RED, params=params),
        ValueFunctionPlayer(Color.BLUE, params=params),
        ValueFunctionPlayer(Color.ORANGE, params=params),
        ValueFunctionPlayer(Color.WHITE, params=params),
    ]


def replay_snapshot(
    snapshot: GameSnapshot,
    players: Optional[Sequence[Any]] = None,
    validate: bool = True,
    step_cb: Optional[Callable[[Game, ActionRecord], None]] = None,
) -> Game:
    """Deterministically reconstruct the exact Game state from a GameSnapshot."""
    seated = list(players) if players is not None else make_default_players()
    if snapshot.fixed_seating:
        # Invert State.__init__'s internal shuffle so state.colors == (RED, BLUE, ORANGE, WHITE).
        fixed_colors = (Color.RED, Color.BLUE, Color.ORANGE, Color.WHITE)
        by_color = {p.color: p for p in seated}
        perm = random.Random(snapshot.seed).sample([0, 1, 2, 3], 4)
        pre = [None, None, None, None]
        for out_i, in_i in enumerate(perm):
            pre[in_i] = by_color[fixed_colors[out_i]]
        seated = pre  # type: ignore[assignment]
    game = Game(
        players=seated,
        seed=snapshot.seed,
        discard_limit=snapshot.discard_limit,
        friendly_robber=snapshot.friendly_robber,
        vps_to_win=snapshot.vps_to_win,
        number_placement=snapshot.number_placement,
    )
    for rec in snapshot.action_records:
        act = rec.action
        if act.action_type in (ActionType.ROLL, ActionType.BUY_DEVELOPMENT_CARD):
            act = Action(act.color, act.action_type, None)
        # External v2 TradeSession commits CONFIRM_TRADE directly from PLAY_TURN.
        if act.action_type == ActionType.CONFIRM_TRADE:
            if validate:
                val = act.value
                if not isinstance(val, tuple) or len(val) != 11:
                    raise ValueError(f"Invalid CONFIRM_TRADE payload in replay: {val!r}")
                give, ask, partner = val[:5], val[5:10], val[10]
                if partner == act.color or partner not in game.state.colors:
                    raise ValueError(f"Invalid CONFIRM_TRADE partner in replay: {partner!r}")
                if not player_resource_freqdeck_contains(game.state, act.color, list(give)):
                    raise ValueError(f"Replay CONFIRM_TRADE offerer {act.color} lacks {give}")
                if not player_resource_freqdeck_contains(game.state, partner, list(ask)):
                    raise ValueError(f"Replay CONFIRM_TRADE partner {partner} lacks {ask}")
            game.execute(act, validate_action=False, action_record=rec)
        else:
            game.execute(act, validate_action=validate, action_record=rec)
        if step_cb is not None:
            step_cb(game, rec)
    return game
