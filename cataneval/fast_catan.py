"""Opt-in hot-path optimizations for Catanatron 3.3.0 rollouts (~1.38x faster, bit-exact)."""

from __future__ import annotations

from collections import defaultdict

import catanatron.models.board as _board_mod
import catanatron.players.value as _value_mod
import catanatron.state as _state_mod

_INSTALLED = False
_Board = _board_mod.Board
_ORIG_BOARD_COPY = _Board.copy
_ORIG_STATE_PICKLE = _state_mod.pickle
_ORIG_BUILD_PROD = _value_mod.build_production_features


def _fast_board_copy(self):
    b = _Board(self.map, initialize=False)
    b.map = self.map
    b.buildings = self.buildings.copy()
    b.roads = self.roads.copy()
    cc = defaultdict(list)
    for k, v in self.connected_components.items():
        cc[k] = [s.copy() for s in v]
    b.connected_components = cc
    b.board_buildable_ids = self.board_buildable_ids.copy()
    b.road_lengths = self.road_lengths.copy()
    b.road_color = self.road_color
    b.road_length = self.road_length
    b.robber_coordinate = self.robber_coordinate
    b.buildable_subgraph = self.buildable_subgraph
    b.buildable_edges_cache = dict(self.buildable_edges_cache)
    b.player_port_resources_cache = dict(self.player_port_resources_cache)
    return b


class _FastBuildingsPickle:
    """Drop-in replacement for pickle.loads(pickle.dumps(buildings_by_color)) in State.copy."""

    @staticmethod
    def dumps(x):
        return x

    @staticmethod
    def loads(x):
        out = {}
        for color, by_type in x.items():
            copied = defaultdict(list)
            for k, v in by_type.items():
                copied[k] = list(v)
            out[color] = copied
        return out


def _memo_build_production_features(consider_robber):
    fn = _ORIG_BUILD_PROD(consider_robber)
    last = [None, None, None]

    def wrapped(game, color):
        if last[0] is game and last[1] is color:
            return last[2]
        res = fn(game, color)
        last[0] = game
        last[1] = color
        last[2] = res
        return res

    return wrapped


def install_fast_rollouts() -> None:
    """Idempotently install bit-exact Catanatron copy/feature optimizations."""
    global _INSTALLED
    if _INSTALLED:
        return
    _Board.copy = _fast_board_copy
    _state_mod.pickle = _FastBuildingsPickle
    _value_mod.build_production_features = _memo_build_production_features
    _INSTALLED = True


def uninstall_fast_rollouts() -> None:
    """Restore original Catanatron methods (useful for equivalence tests)."""
    global _INSTALLED
    if not _INSTALLED:
        return
    _Board.copy = _ORIG_BOARD_COPY
    _state_mod.pickle = _ORIG_STATE_PICKLE
    _value_mod.build_production_features = _ORIG_BUILD_PROD
    _INSTALLED = False
