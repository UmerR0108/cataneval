"""Integrity checks for the static web showcase bundles in docs/data/.

These recompute game facts from the published JSON alone, so they need neither results/ nor the answer key.
"""

from __future__ import annotations

import json
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs" / "data"
RES = ["WOOD", "BRICK", "SHEEP", "WHEAT", "ORE"]


def _load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def _vec(counts):
    return [counts.get(r, 0) for r in RES]


class ArenaBundleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.games = _load("arena_games.json")["games"]
        for g in cls.games:  # undo delta encoding
            full = {}
            for step in g["steps"]:
                full = {**full, **step["state"]}
                step["full"] = full

    def each_step(self):
        for g in self.games:
            prev = None
            for step in g["steps"]:
                hands = {p["color"]: p["hand"] for p in step["full"]["players"]}
                yield g, prev, step, hands
                prev = hands

    def test_steps_are_ordered_and_turns_never_go_back(self):
        for g in self.games:
            self.assertEqual([s["idx"] for s in g["steps"]], list(range(len(g["steps"]))))
            turns = [s["turn"] for s in g["steps"]]
            self.assertEqual(turns, sorted(turns))
            setup = [s["setup"] for s in g["steps"]]
            self.assertEqual(setup, sorted(setup, reverse=True))
            self.assertEqual(sum(setup), 17)  # START + 8 settlements + 8 roads

    def test_victory_points_match_the_board(self):
        for g, _prev, step, _hands in self.each_step():
            pieces = Counter()
            for b in step["full"]["buildings"]:
                pieces[b["color"]] += 2 if b["kind"] == "CITY" else 1
            for p in step["full"]["players"]:
                visible = pieces[p["color"]] + 2 * p["longest_road"] + 2 * p["largest_army"]
                self.assertEqual(p["vp"], visible, (g["game_id"], step["idx"]))
                self.assertLessEqual(p["actual_vp"] - p["vp"], p["dev_cards"])
                self.assertEqual(p["hand_total"], sum(p["hand"]))

    def test_every_event_explains_the_hand_changes(self):
        for g, prev, step, hands in self.each_step():
            ev = step["event"]
            if prev is None:
                continue
            delta = {c: [a - b for a, b in zip(hands[c], prev[c])] for c in hands}
            want = {c: [0] * 5 for c in hands}
            kind = ev["type"]
            if kind in ("ROLL", "PLAY_YEAR_OF_PLENTY", "BUILD_SETTLEMENT", "PLAY_MONOPOLY"):
                for c, m in ev.get("gains", {}).items():
                    want[c] = [x + y for x, y in zip(want[c], _vec(m))]
                for c, m in ev.get("losses", {}).items():
                    want[c] = [x - y for x, y in zip(want[c], _vec(m))]
            if kind == "BUILD_SETTLEMENT" and not step["setup"]:
                want[ev["color"]] = [-1, -1, -1, -1, 0]
            elif kind == "BUILD_CITY":
                want[ev["color"]] = [0, 0, 0, -2, -3]
            elif kind == "BUY_DEVELOPMENT_CARD":
                want[ev["color"]] = [0, 0, -1, -1, -1]
            elif kind == "BUILD_ROAD" and not step["setup"] and "free road" not in ev["label"]:
                want[ev["color"]] = [-1, -1, 0, 0, 0]
            elif kind == "DISCARD":
                want[ev["color"]] = [-x for x in _vec(ev["cards"])]
                self.assertEqual(ev["count"], sum(ev["cards"].values()))
            elif kind == "MOVE_ROBBER" and ev.get("stolen"):
                want[ev["color"]] = _vec({ev["stolen"]: 1})
                want[ev["victim"]] = _vec({ev["stolen"]: -1})
            elif kind in ("CONFIRM_TRADE", "MARITIME_TRADE"):
                net = [a - b for a, b in zip(_vec(ev["ask"]), _vec(ev["give"]))]
                want[ev["color"]] = net
                if kind == "CONFIRM_TRADE":
                    want[ev["partner"]] = [-x for x in net]
            self.assertEqual(delta, want, (g["game_id"], step["idx"], ev["label"]))

    def test_harvest_matches_the_producing_hexes(self):
        for g, _prev, step, _hands in self.each_step():
            ev = step["event"]
            if ev["type"] != "ROLL":
                continue
            at = {b["node"]: b for b in step["full"]["buildings"]}
            owed = Counter()
            for t in g["geometry"]["tiles"]:
                if t["number"] == ev["dice"][2] and t["coord"] != step["full"]["robber"]:
                    for n in t["nodes"]:
                        if n in at:
                            owed[at[n]["color"], t["resource"]] += 2 if at[n]["kind"] == "CITY" else 1
            paid = {(c, r): n for c, m in ev["gains"].items() for r, n in m.items()}
            self.assertEqual(paid, dict(owed), (g["game_id"], step["idx"]))

    def test_every_negotiation_is_on_the_timeline(self):
        for g in self.games:
            kinds = Counter(s["event"]["type"] for s in g["steps"])
            self.assertEqual(kinds["TRADE_OFFER"], g["total_trades_offered"])
            self.assertEqual(kinds["TRADE_RESPONSES"], g["total_trades_offered"])
            self.assertEqual(kinds["CONFIRM_TRADE"], g["total_trades_completed"])
            countered = 0
            for t in g["trades"]:
                self.assertEqual(g["steps"][t["step"]]["event"]["trade"], t["id"])
                if t["resolution"] == "counter":
                    # A counter-offer deal closes on the responder's terms, not the original ones.
                    countered += 1
                    r = next(r for r in t["responses"] if r["responder"] == t["partner"])
                    self.assertEqual((t["executed_give"], t["executed_ask"]), (r["counter_ask"], r["counter_give"]))
                elif t["partner"]:
                    self.assertEqual((t["executed_give"], t["executed_ask"]), (t["give"], t["ask"]))
            self.assertEqual(countered, g["total_counters_completed"])

    def test_final_state_matches_the_result(self):
        for g in self.games:
            final = {p["color"]: p["actual_vp"] for p in g["steps"][-1]["full"]["players"]}
            self.assertEqual(final, {s["color"]: s["final_vp"] for s in g["seats"]})
            self.assertGreaterEqual(final[g["winner_color"]], 10)


class PositionBundleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = _load("positions.json")

    def test_carries_canary_and_hides_what_models_could_not_see(self):
        prompts = json.loads((ROOT / "data/exam_v1_prompts.json").read_text(encoding="utf-8"))
        self.assertEqual(self.bundle["canary"], prompts["canary"])
        for p in self.bundle["positions"]:
            for pl in p["state"]["players"]:
                self.assertEqual("hand" in pl, pl["color"] == p["active_color"])
                self.assertEqual("actual_vp" in pl, pl["color"] == p["active_color"])

    def test_model_picks_agree_with_the_move_table(self):
        for p in self.bundle["positions"]:
            moves = {m["move_number"]: m for m in p["moves"]}
            probs = [m["win_prob"] for m in p["moves"]]
            self.assertEqual(probs, sorted(probs, reverse=True))
            self.assertEqual(max(probs), p["best_win_prob"])
            for m in p["models"]:
                if not m["valid"]:
                    self.assertIsNone(m["chosen_move"])
                    self.assertAlmostEqual(m["win_prob"], p["mean_win_prob"], places=3)
                    continue
                row = moves[m["chosen_move"]]
                for key in ("win_prob", "rank", "tied_best"):
                    self.assertEqual(m[key], row[key], (p["id"], m["key"], key))
                self.assertEqual(m["chosen_label"], row["label"])


class LeaderboardBundleTest(unittest.TestCase):
    def test_matches_the_published_leaderboard(self):
        web = _load("leaderboard.json")
        src = json.loads((ROOT / "docs/leaderboard_v1.json").read_text(encoding="utf-8"))
        self.assertEqual(web["leaderboard"], src["leaderboard"])
        self.assertEqual(web["exam_metadata"], src["exam_metadata"])

    def test_v2_statistics_match_the_readme(self):
        v2 = _load("leaderboard.json")["v2_validation"]
        self.assertEqual((v2["trading_on"]["wins"], v2["trading_on"]["pp_per_seat"], v2["trading_on"]["p_value"]), (60, 10.0, 0.0049))
        self.assertEqual((v2["trading_off"]["wins"], v2["trading_off"]["pp_per_seat"], v2["trading_off"]["p_value"]), (48, -2.0, 0.425))
        self.assertEqual((v2["did"]["pp_per_seat"], v2["did"]["p_value"]), (12.0, 0.0047))


if __name__ == "__main__":
    unittest.main()
