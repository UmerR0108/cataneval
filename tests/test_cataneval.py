"""Comprehensive unit and integration tests for CatanEval v1."""

from __future__ import annotations

import json
import os
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from catanatron.game import Game
from catanatron.models.enums import DEVELOPMENT_CARDS, RESOURCES
from catanatron.players import ValueFunctionPlayer
from catanatron.state_functions import player_key, player_num_dev_cards, player_num_resource_cards

from cataneval.agents import (
    AgentDecision,
    AnthropicAgent,
    BaseAgent,
    FirstLegalAgent,
    GeminiAgent,
    OpenAICompatibleAgent,
    RandomAgent,
    ValueFunctionAgent,
    create_agent,
)
from cataneval.dataset import build_exam, classify_phase, compute_phase_quotas, export_prompts_only, load_exam
from cataneval.evaluate import compare_reports, evaluate_exam
from cataneval.fast_catan import install_fast_rollouts, uninstall_fast_rollouts
from cataneval.prompts import build_messages, parse_move_response
from cataneval.render import render_position
from cataneval.replay import (
    GameSnapshot,
    canonical_sort_actions,
    check_hash_seed,
    make_default_players,
    replay_snapshot,
    shuffled_actions_for_position,
)
from cataneval.scorer import (
    crossfit_move_losses,
    make_paired_rollout_specs,
    paired_spread_pvalue,
    redeal_hidden_information,
    run_single_playout,
    score_position,
)


class TestReplayAndFastRollouts(unittest.TestCase):
    def test_hash_seed_check(self) -> None:
        self.assertTrue(check_hash_seed(), "Run tests with PYTHONHASHSEED=0")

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

    def test_fast_rollouts_bit_exact_equivalence(self) -> None:
        game = Game(make_default_players(), seed=13)
        while game.state.num_turns < 30 and game.winning_color() is None:
            game.play_tick()
        snap = GameSnapshot.from_game(game)
        g_base = replay_snapshot(snap)
        move = shuffled_actions_for_position(g_base.playable_actions, snap.seed, len(snap.action_records))[0]
        active = g_base.state.current_color()
        specs = make_paired_rollout_specs(base_seed=999, num_playouts=6)

        uninstall_fast_rollouts()
        slow_out = [
            run_single_playout(g_base, move, s, active, use_fast_patch=False)
            for s in specs
        ]
        install_fast_rollouts()
        fast_out = [
            run_single_playout(g_base, move, s, active, use_fast_patch=True)
            for s in specs
        ]
        self.assertEqual(slow_out, fast_out)


class TestRenderAndHiddenInfo(unittest.TestCase):
    def test_hidden_info_invariance_fuzz(self) -> None:
        """Shuffling opponent resources, opponent dev cards, and dev deck must NEVER alter rendered prompt."""
        checked = 0
        for seed in (3, 7, 11, 19):
            game = Game(make_default_players(), seed=seed)
            step = 0
            while game.winning_color() is None and game.state.num_turns < 50:
                if len(game.playable_actions) >= 2 and step % 7 == 0:
                    before, _ = render_position(game, shuffle_moves=True, order_variant=0)
                    cloned = game.copy()
                    redeal_hidden_information(
                        cloned,
                        active_color=cloned.state.current_color(),
                        redeal_seed=seed * 1000 + step,
                    )
                    after, _ = render_position(cloned, shuffle_moves=True, order_variant=0)
                    self.assertEqual(before, after, f"Hidden-info leak at seed={seed}, step={step}")
                    checked += 1
                game.play_tick()
                step += 1
        self.assertGreaterEqual(checked, 40)

    def test_redeal_preserves_public_invariants_and_no_early_win(self) -> None:
        game = Game(make_default_players(), seed=5)
        while game.state.num_turns < 35 and game.winning_color() is None:
            game.play_tick()
        active = game.state.current_color()
        akey = player_key(game.state, active)

        before_active_hand = {r: game.state.player_state[f"{akey}_{r}_IN_HAND"] for r in RESOURCES}
        before_res_counts = {c: player_num_resource_cards(game.state, c) for c in game.state.colors}
        before_dev_counts = {c: player_num_dev_cards(game.state, c) for c in game.state.colors}
        before_deck_len = len(game.state.development_listdeck)

        redeal_hidden_information(game, active_color=active, redeal_seed=12345)

        after_active_hand = {r: game.state.player_state[f"{akey}_{r}_IN_HAND"] for r in RESOURCES}
        self.assertEqual(before_active_hand, after_active_hand)
        for c in game.state.colors:
            self.assertEqual(before_res_counts[c], player_num_resource_cards(game.state, c))
            self.assertEqual(before_dev_counts[c], player_num_dev_cards(game.state, c))
            if c != active:
                k = player_key(game.state, c)
                self.assertLess(game.state.player_state[f"{k}_ACTUAL_VICTORY_POINTS"], game.vps_to_win)
        self.assertEqual(before_deck_len, len(game.state.development_listdeck))

    def test_render_geometry_and_initial_draft_context(self) -> None:
        game = Game(make_default_players(), seed=11)
        self.assertEqual(classify_phase(game), "initial_settlement")
        text0, _ = render_position(game)
        self.assertIn("Initial Draft: Settlement 1 of 2", text0)
        self.assertIn("ring=", text0)
        self.assertIn("Costs: Road(W+B)", text0)

        game.play_tick()
        self.assertEqual(classify_phase(game), "initial_road")
        text1, _ = render_position(game)
        self.assertIn("toward ", text1)


class TestStrictPrompts(unittest.TestCase):
    def test_strict_parser_rejects_invented_moves(self) -> None:
        # Exact & markdown/bracketed forms
        self.assertEqual(parse_move_response("Reasoning...\nMOVE: 3", 5).move_number, 3)
        self.assertEqual(parse_move_response("Reasoning...\n**MOVE: 3**", 5).move_number, 3)
        self.assertEqual(parse_move_response("MOVE: [4]", 5).move_number, 4)
        # Opus 5.6 regression cases: must NOT parse node IDs or pip counts!
        p1 = parse_move_response("**MOVE:** 3 (Build settlement at node 14, total 10p)", 15)
        self.assertEqual(p1.move_number, 3)
        p2 = parse_move_response("The road gives access to node 12", 15)
        self.assertIsNone(p2.move_number)
        self.assertEqual(p2.status, "invalid")
        p3 = parse_move_response("...option 3 is best because the hex pays 8 pips", 15)
        self.assertIsNone(p3.move_number)
        self.assertEqual(p3.status, "invalid")
        # Out of range
        p4 = parse_move_response("MOVE: 99", 5)
        self.assertIsNone(p4.move_number)
        self.assertEqual(p4.status, "out_of_range")

    def test_build_messages(self) -> None:
        sys_p, user_p = build_messages("BOARD", 4)
        self.assertIn("MOVE: <number>", sys_p)
        self.assertIn("1 to 4", user_p)


class TestStatsAndScorer(unittest.TestCase):
    def test_paired_permutation_and_crossfit_metrics(self) -> None:
        # Null case: identical outcomes across moves -> p=1.0, crossfit loss=0.0
        same = [[1, 0, 1, 0, 1, 0, 1, 0] for _ in range(4)]
        self.assertEqual(paired_spread_pvalue(same, n_permutations=200, seed=0), 1.0)
        self.assertEqual(crossfit_move_losses(same), [0.0, 0.0, 0.0, 0.0])

        # Strong signal case: move 0 wins all 20, move 1 loses all 20 -> tiny p-value, cf loss = 1.0
        strong = [[1] * 20, [0] * 20]
        self.assertLess(paired_spread_pvalue(strong, n_permutations=500, seed=0), 0.01)
        cf = crossfit_move_losses(strong)
        self.assertAlmostEqual(cf[0], 0.0, places=6)
        self.assertAlmostEqual(cf[1], 1.0, places=6)

    def test_deterministic_scoring_single_vs_multiworker(self) -> None:
        game = Game(make_default_players(), seed=3)
        while game.state.num_turns < 35 or len(game.playable_actions) < 3:
            game.play_tick()
            if game.winning_color() is not None:
                break
        snap = GameSnapshot.from_game(game)

        s1 = score_position(snap, num_playouts=8, max_workers=1)
        s2 = score_position(snap, num_playouts=8, max_workers=2)
        self.assertEqual(s1, s2)
        self.assertEqual(len(s1["moves"][0]["outcomes_bits"]), 8)


class TestAdapters(unittest.TestCase):
    def test_unpriced_model_rejected_unless_allowed(self) -> None:
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-test"}):
            with self.assertRaises(ValueError):
                create_agent("anthropic:unknown-future-model")
            agent = create_agent("anthropic:unknown-future-model", allow_unpriced=True)
            self.assertEqual(agent.name, "anthropic:unknown-future-model")

    def test_anthropic_omits_temperature_by_default(self) -> None:
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-test"}):
            agent = AnthropicAgent("claude-sonnet-4-5")
            payload = agent.build_payload("sys", "user")
            self.assertNotIn("temperature", payload)
            self.assertEqual(payload["max_tokens"], 2048)

    def test_openai_reasoning_uses_max_completion_tokens(self) -> None:
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}):
            agent = OpenAICompatibleAgent("o3", effort="high")
            payload = agent.build_payload("sys", "user")
            self.assertIn("max_completion_tokens", payload)
            self.assertNotIn("max_tokens", payload)
            self.assertNotIn("temperature", payload)
            self.assertEqual(payload["reasoning_effort"], "high")

    def test_gemini_uses_header_key_and_bills_thinking_tokens(self) -> None:
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "secret-key-123"}):
            agent = GeminiAgent("gemini-2.5-pro")
            url, headers, _ = agent.build_request("sys", "user")
            self.assertNotIn("secret-key-123", url)
            self.assertEqual(headers["x-goog-api-key"], "secret-key-123")

            fake_resp = {
                "candidates": [{"content": {"parts": [{"text": "MOVE: 2"}]}, "finishReason": "STOP"}],
                "usageMetadata": {
                    "promptTokenCount": 1000,
                    "candidatesTokenCount": 100,
                    "thoughtsTokenCount": 900,
                },
                "modelVersion": "gemini-2.5-pro-001",
            }
            pos = {"prompt": "board", "scoring": {"num_moves": 3}}
            with mock.patch("cataneval.agents._http_post_json", return_value=fake_resp):
                dec = agent.decide_position(pos)
            self.assertEqual(dec.move_number, 2)
            self.assertEqual(dec.thinking_tokens, 900)
            # 1000 * $1.25/M + (100+900) * $10.0/M = $0.00125 + $0.01 = $0.01125
            self.assertAlmostEqual(dec.estimated_cost_usd, 0.01125, places=6)


class MockAgent(BaseAgent):
    def __init__(self, name: str, responses: list[str], cost_per_call: float = 0.01) -> None:
        self.name = name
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
            stop_reason="end_turn",
            resolved_model=self.name,
            input_tokens=500,
            output_tokens=50,
            latency_s=0.05,
            estimated_cost_usd=self._cost,
        )


class TestDatasetCacheAndEvaluate(unittest.TestCase):
    def test_phase_quotas_sum(self) -> None:
        self.assertEqual(sum(compute_phase_quotas(300).values()), 300)
        self.assertEqual(sum(compute_phase_quotas(7).values()), 7)

    def test_worker_invariant_build_cache_isolation_and_compare(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            e1 = build_exam(
                num_positions=2,
                screen_playouts=4,
                confirm_playouts=0,
                final_playouts=4,
                confirm_alpha=1.0,
                min_crossfit_random_loss=0.0,
                start_seed=60,
                phase_weights={"mid_game": 0.5, "discard": 0.5},
                max_workers=1,
                candidate_batch_size=4,
                out_path=td_path / "e1.json",
                prompts_only_path=td_path / "prompts.json",
            )
            e2 = build_exam(
                num_positions=2,
                screen_playouts=4,
                confirm_playouts=0,
                final_playouts=4,
                confirm_alpha=1.0,
                min_crossfit_random_loss=0.0,
                start_seed=60,
                phase_weights={"mid_game": 0.5, "discard": 0.5},
                max_workers=2,
                candidate_batch_size=4,
            )
            # Identical positions & scores regardless of worker count!
            self.assertEqual(
                [(p["id"], p["seed"], p["action_index"], p["scoring"]) for p in e1["positions"]],
                [(p["id"], p["seed"], p["action_index"], p["scoring"]) for p in e2["positions"]],
            )

            # Public prompts export must strip snapshots and scoring.
            pub = json.loads((td_path / "prompts.json").read_text(encoding="utf-8"))
            self.assertNotIn("snapshot", pub["positions"][0])
            self.assertNotIn("scoring", pub["positions"][0])

            loaded = load_exam(td_path / "e1.json")
            cache_path = td_path / "shared_cache.jsonl"

            # Cache isolation: running RandomAgent then ValueFunctionAgent on the SAME cache file
            # must NOT cross-contaminate results!
            rep_rand = evaluate_exam(loaded, RandomAgent(seed=1), cache_path=cache_path)
            rep_vf = evaluate_exam(loaded, ValueFunctionAgent("base"), cache_path=cache_path)
            self.assertEqual(rep_rand["summary"]["agent"], "random(seed=1)")
            self.assertEqual(rep_vf["summary"]["agent"], "value_fn(base)")
            self.assertTrue(rep_vf["summary"]["complete"])

            # Paired bootstrap comparison
            cmp_res = compare_reports(rep_vf, rep_rand)
            self.assertEqual(cmp_res["shared_positions"], 2)

            # Budget cap marks run incomplete
            mock_a = MockAgent("mock_budget", ["MOVE: 1", "garbage"], cost_per_call=1.0)
            rep_b = evaluate_exam(loaded, mock_a, max_budget_usd=1.0)
            self.assertEqual(rep_b["summary"]["num_positions"], 1)
            self.assertTrue(rep_b["summary"]["stopped_by_budget"])
            self.assertFalse(rep_b["summary"]["complete"])




class TestNewModelSetups(unittest.TestCase):
    def test_claude_code_strips_anthropic_api_key(self) -> None:
        from cataneval.agents import ClaudeCodeAgent

        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "should-never-be-passed", "PATH": "/usr/bin"}):
            agent = ClaudeCodeAgent(model="claude-opus-5", binary="/fake/claude")
            env = agent.build_subprocess_env()
            self.assertNotIn("ANTHROPIC_API_KEY", env)
            cmd = agent.build_command("sys")
            self.assertIn("--model", cmd)
            self.assertIn("claude-opus-5", cmd)
            self.assertIn("--strict-mcp-config", cmd)

    def test_batch_pricing_discount_for_gpt56_sol(self) -> None:
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}):
            std = create_agent("openai:gpt-5.6-sol", batch_pricing=False)
            bat = create_agent("openai:gpt-5.6-sol", batch_pricing=True)
            self.assertAlmostEqual(bat.input_cost_per_m, std.input_cost_per_m * 0.5, places=6)
            self.assertAlmostEqual(bat.output_cost_per_m, std.output_cost_per_m * 0.5, places=6)

    def test_load_keys_env_does_not_overwrite_existing(self) -> None:
        from cataneval.agents import load_keys_env

        with tempfile.TemporaryDirectory() as td:
            kp = Path(td) / "keys.env"
            kp.write_text("# comment\nexport FOO_TEST_KEY='val1'\nBAR_TEST_KEY=val2\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"FOO_TEST_KEY": "existing"}, clear=False):
                os.environ.pop("BAR_TEST_KEY", None)
                n = load_keys_env(kp)
                self.assertEqual(n, 1)
                self.assertEqual(os.environ["FOO_TEST_KEY"], "existing")
                self.assertEqual(os.environ["BAR_TEST_KEY"], "val2")
                os.environ.pop("BAR_TEST_KEY", None)

    def test_quota_exhausted_pauses_cleanly_and_preserves_cache(self) -> None:
        from cataneval.agents import QuotaExhaustedError

        class QuotaAgent(BaseAgent):
            name = "quota_mock"
            def __init__(self) -> None:
                self.calls = 0
            def decide_position(self, position):
                self.calls += 1
                if self.calls == 2:
                    raise QuotaExhaustedError("HTTP 429 daily limit")
                return AgentDecision(move_number=1, parse_status="exact", raw_response="MOVE: 1")

        fake_exam = {
            "schema_version": "2.0",
            "metadata": {"exam_hash": "abc123"},
            "positions": [
                {
                    "id": f"pos_{i:04d}",
                    "phase": "mid_game",
                    "turn": 20,
                    "prompt": f"PROMPT {i}",
                    "scoring": {
                        "num_moves": 2,
                        "best_move_number": 1,
                        "best_win_prob": 0.6,
                        "worst_win_prob": 0.4,
                        "mean_win_prob": 0.5,
                        "spread": 0.2,
                        "random_expected_loss": 0.1,
                        "crossfit_random_loss": 0.1,
                        "moves": [
                            {"move_number": 1, "label": "A", "win_prob": 0.6, "gain_over_random": 0.1, "win_prob_loss": 0.0, "crossfit_loss": 0.0, "statistically_tied_best": True, "rank": 1},
                            {"move_number": 2, "label": "B", "win_prob": 0.4, "gain_over_random": -0.1, "win_prob_loss": 0.2, "crossfit_loss": 0.2, "statistically_tied_best": False, "rank": 2},
                        ],
                    },
                }
                for i in (1, 2)
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            cp = Path(td) / "qcache.jsonl"
            rep = evaluate_exam(fake_exam, QuotaAgent(), cache_path=cp)
            self.assertEqual(rep["summary"]["num_positions"], 1)
            self.assertTrue(rep["summary"]["stopped_by_quota"])
            self.assertFalse(rep["summary"]["complete"])
            self.assertEqual(len(cp.read_text(encoding="utf-8").splitlines()), 1)



    def test_ollama_passes_reasoning_effort(self) -> None:
        agent = OpenAICompatibleAgent(
            "qwen3:8b",
            provider_label="ollama",
            base_url="http://127.0.0.1:11434/v1/chat/completions",
            api_key_env="",
            effort="none",
        )
        payload = agent.build_payload("sys", "user")
        self.assertEqual(payload.get("reasoning_effort"), "none")

    def test_spearman_rank_corr(self) -> None:
        from cataneval.scorer import spearman_rank_corr

        self.assertAlmostEqual(spearman_rank_corr([1.0, 2.0, 3.0], [10.0, 20.0, 30.0]), 1.0, places=6)
        self.assertAlmostEqual(spearman_rank_corr([1.0, 2.0, 3.0], [30.0, 20.0, 10.0]), -1.0, places=6)



    def test_order_bias_mapping_roundtrip(self) -> None:
        from cataneval.evaluate import _alt_to_orig_move_map

        game = Game(make_default_players(), seed=9)
        while game.state.num_turns < 25 or len(game.playable_actions) < 4:
            game.play_tick()
            if game.winning_color() is not None:
                break
        snap = GameSnapshot.from_game(game)
        pos = {
            "snapshot": snap.to_dict(),
            "scoring": {"order_variant": 0},
        }
        mapping = _alt_to_orig_move_map(pos)
        n = len(game.playable_actions)
        self.assertEqual(set(mapping.keys()), set(range(1, n + 1)))
        self.assertEqual(set(mapping.values()), set(range(1, n + 1)))


if __name__ == "__main__":
    unittest.main()
