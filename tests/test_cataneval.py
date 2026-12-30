"""Unit and integration tests for CatanEval v1."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from catanatron.game import Game
from catanatron.models.enums import ActionType
from catanatron.models.player import Color
from catanatron.players import ValueFunctionPlayer
from catanatron.state_functions import player_key

from cataneval.agents import AgentDecision, BaseAgent, FirstLegalAgent, RandomAgent, ValueFunctionAgent
from cataneval.dataset import build_exam, classify_phase, compute_phase_quotas, load_exam
from cataneval.evaluate import evaluate_exam
from cataneval.prompts import build_messages, parse_move_response
from cataneval.render import render_position
from cataneval.replay import GameSnapshot, canonical_sort_actions, make_default_players, replay_snapshot
from cataneval.scorer import score_position


class TestReplay(unittest.TestCase):
    def test_snapshot_json_roundtrip_and_exact_replay(self) -> None:
        game = Game(make_default_players(), seed=7)
        while game.state.num_turns < 35 and game.winning_color() is None:
            game.play_tick()

        snap = GameSnapshot.from_game(game)
        raw = json.dumps(snap.to_dict())
        snap2 = GameSnapshot.from_dict(json.loads(raw))
        game2 = replay_snapshot(snap2)

        self.assertEqual(game.state.player_state, game2.state.player_state)
        self.assertEqual(game.state.board.buildings, game2.state.board.buildings)
        self.assertEqual(game.state.board.roads, game2.state.board.roads)
        self.assertEqual(game.state.board.robber_coordinate, game2.state.board.robber_coordinate)
        self.assertEqual(game.state.development_listdeck, game2.state.development_listdeck)
        self.assertEqual(
            canonical_sort_actions(game.playable_actions),
            canonical_sort_actions(game2.playable_actions),
        )


class TestRender(unittest.TestCase):
    def test_render_hides_opponent_secret_vp_and_dev_cards(self) -> None:
        game = Game(make_default_players(), seed=5)
        while game.state.num_turns < 25 and game.winning_color() is None:
            game.play_tick()

        active = game.state.current_color()
        opponent = next(c for c in game.state.colors if c != active)
        opp_key = player_key(game.state, opponent)

        # Inject a secret VP dev card and a Monopoly card into opponent's hand.
        game.state.player_state[f"{opp_key}_VICTORY_POINT_IN_HAND"] += 1
        game.state.player_state[f"{opp_key}_ACTUAL_VICTORY_POINTS"] += 1
        game.state.player_state[f"{opp_key}_MONOPOLY_IN_HAND"] += 1

        text, actions = render_position(game)
        self.assertIn("=== CATAN POSITION ===", text)
        self.assertIn(f"=== YOUR STATUS ({active.value}) ===", text)
        self.assertIn("=== LEGAL MOVES", text)
        self.assertGreaterEqual(len(actions), 1)

        # Opponent line must show visible VP, never their actual VP or dev card names.
        opp_vis_vp = game.state.player_state[f"{opp_key}_VICTORY_POINTS"]
        self.assertIn(f"- {opponent.value}: {opp_vis_vp} visible VP", text)
        # Ensure opponent's secret Monopoly isn't leaked in PLAYERS section.
        players_section = text.split("=== PLAYERS (PUBLIC INFO) ===")[1].split("=== BOARD TILES")[0]
        self.assertNotIn("MONOPOLY", players_section)
        self.assertNotIn("VICTORY_POINT", players_section)

    def test_render_initial_and_midgame_phases(self) -> None:
        game = Game(make_default_players(), seed=11)
        self.assertEqual(classify_phase(game), "initial_settlement")
        text0, actions0 = render_position(game)
        self.assertIn("Build settlement at node", text0)
        self.assertGreater(len(actions0), 10)

        game.play_tick()
        self.assertEqual(classify_phase(game), "initial_road")
        text1, actions1 = render_position(game)
        self.assertIn("Build road on edge", text1)
        self.assertGreaterEqual(len(actions1), 2)


class TestPrompts(unittest.TestCase):
    def test_parse_variants(self) -> None:
        self.assertEqual(parse_move_response("Reasoning...\nMOVE: 3", 5).move_number, 3)
        self.assertEqual(parse_move_response("Reasoning...\nMOVE: 3", 5).status, "exact")
        self.assertEqual(parse_move_response("I choose **MOVE: 2**", 5).move_number, 2)
        self.assertEqual(parse_move_response("Final answer: 4", 5).move_number, 4)
        self.assertEqual(parse_move_response("Final answer: 4", 5).status, "fallback")
        self.assertIsNone(parse_move_response("MOVE: 99", 5).move_number)
        self.assertEqual(parse_move_response("MOVE: 99", 5).status, "out_of_range")
        self.assertIsNone(parse_move_response("no number here", 5).move_number)
        self.assertEqual(parse_move_response("no number here", 5).status, "invalid")

    def test_build_messages(self) -> None:
        sys_p, user_p = build_messages("BOARD", 4)
        self.assertIn("MOVE: <number>", sys_p)
        self.assertIn("1 to 4", user_p)


class TestScorer(unittest.TestCase):
    def test_deterministic_paired_scoring_single_vs_multiworker(self) -> None:
        game = Game(make_default_players(), seed=3)
        while game.state.num_turns < 35 or len(game.playable_actions) < 3:
            game.play_tick()
            if game.winning_color() is not None:
                break
        snap = GameSnapshot.from_game(game)

        s1 = score_position(snap, num_playouts=6, max_workers=1)
        s2 = score_position(snap, num_playouts=6, max_workers=1)
        s_mp = score_position(snap, num_playouts=6, max_workers=2)

        self.assertEqual(s1, s2)
        self.assertEqual(s1, s_mp)
        self.assertEqual(s1["num_moves"], len(game.playable_actions))
        self.assertGreaterEqual(s1["best_win_prob"], s1["worst_win_prob"])
        self.assertAlmostEqual(
            s1["moves"][s1["best_move_number"] - 1]["win_prob_loss"],
            0.0,
            places=6,
        )


class MockAgent(BaseAgent):
    name = "mock"

    def __init__(self, responses: list[str], cost_per_call: float = 0.01) -> None:
        self._responses = responses
        self._cost = cost_per_call
        self._i = 0

    def decide_position(self, position):
        raw = self._responses[self._i % len(self._responses)]
        self._i += 1
        num_moves = position["scoring"]["num_moves"]
        parsed = parse_move_response(raw, num_moves)
        return AgentDecision(
            move_number=parsed.move_number,
            parse_status=parsed.status,
            raw_response=raw,
            input_tokens=500,
            output_tokens=50,
            latency_s=0.05,
            estimated_cost_usd=self._cost,
        )


class TestDatasetAndEvaluate(unittest.TestCase):
    def test_phase_quotas_sum(self) -> None:
        q300 = compute_phase_quotas(300)
        self.assertEqual(sum(q300.values()), 300)
        q7 = compute_phase_quotas(7)
        self.assertEqual(sum(q7.values()), 7)

    def test_mini_exam_build_resume_and_evaluate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            exam_path = td_path / "exam.json"
            ckpt_path = td_path / "exam.jsonl"

            exam = build_exam(
                num_positions=4,
                num_playouts=4,
                min_spread=0.0,
                start_seed=50,
                phase_weights={"mid_game": 0.5, "robber": 0.5},
                max_workers=2,
                out_path=exam_path,
                checkpoint_path=ckpt_path,
            )
            self.assertEqual(exam["metadata"]["num_positions"], 4)
            loaded = load_exam(exam_path)
            self.assertEqual(len(loaded["positions"]), 4)

            # Evaluate Random, ValueFunction, FirstLegal, and MockAgent (with invalid + budget cap).
            rep_rand = evaluate_exam(loaded, RandomAgent(seed=1))
            rep_vf = evaluate_exam(loaded, ValueFunctionAgent("base"))
            rep_fl = evaluate_exam(loaded, FirstLegalAgent())
            self.assertEqual(rep_rand["summary"]["num_positions"], 4)
            self.assertEqual(rep_vf["summary"]["num_positions"], 4)
            self.assertEqual(rep_fl["summary"]["invalid_rate"], 0.0)

            # Mock with 1 valid, 1 invalid, and budget cap stopping after 2 calls.
            cache_path = td_path / "mock.jsonl"
            mock = MockAgent(["MOVE: 1", "garbage output"], cost_per_call=1.0)
            rep_mock = evaluate_exam(
                loaded,
                mock,
                max_budget_usd=2.0,
                cache_path=cache_path,
            )
            self.assertEqual(rep_mock["summary"]["num_positions"], 2)
            self.assertTrue(rep_mock["summary"]["stopped_by_budget"])
            self.assertEqual(rep_mock["summary"]["invalid_rate"], 0.5)


if __name__ == "__main__":
    unittest.main()
