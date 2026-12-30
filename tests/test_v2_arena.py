"""Unit, hidden-info, stress, parser, manifest, and mid-game resume tests for CatanEval v2."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from catanatron.models.enums import ActionType
from catanatron.models.player import Color
from catanatron.state_functions import player_key

from cataneval.agents import QuotaExhaustedError
from cataneval.arena import (
    SEAT_COLORS,
    WILLIAMS_SQUARE,
    WILLIAMS_SQUARES,
    ArenaAPIError,
    BotSeatPlayer,
    BudgetCapExceededError,
    LLMCallResult,
    LLMSeatPlayer,
    _load_jsonl,
    create_fixed_seat_game,
    play_arena_game,
    run_williams_arena,
)
from cataneval.render import render_position
from cataneval.replay import GameSnapshot, replay_snapshot
from cataneval.scorer import redeal_hidden_information
from cataneval.trading import (
    TradeOffer,
    TradeValueFunctionBot,
    commit_domestic_trade,
    validate_trade_offer,
    verify_game_invariants,
)
from cataneval.v2_prompts import (
    build_v2_system_prompt,
    parse_batched_discard_action,
    parse_trade_confirm_action,
    parse_trade_response_action,
    parse_turn_action,
)


class _StubAgent:
    """Minimal fake agent for deterministic LLMSeatPlayer tests without network calls."""

    def __init__(self, cost_per_call: float = 0.01) -> None:
        self.model = "stub-model"
        self.max_tokens = 2048
        self.input_cost_per_m = 1.0
        self.output_cost_per_m = 1.0
        self.cost_per_call = cost_per_call


class TestV2TradingAndFixedSeats(unittest.TestCase):
    def test_fixed_seat_order_across_many_seeds(self) -> None:
        for seed in range(50):
            g = create_fixed_seat_game(seed=seed)
            self.assertEqual(tuple(g.state.colors), SEAT_COLORS)

    def test_williams_squares_single_and_cyclic_balance(self) -> None:
        wrap_pairs = set()
        for sq in WILLIAMS_SQUARES:
            # Every agent (0..3) plays every seat (0..3) exactly once.
            for seat_idx in range(4):
                self.assertEqual(sorted(row[seat_idx] for row in sq), [0, 1, 2, 3])
            # All 12 directed internal pairs appear once per block.
            adj_pairs = set()
            for row in sq:
                for i in range(3):
                    adj_pairs.add((row[i], row[i + 1]))
                wrap_pairs.add((row[3], row[0]))
            self.assertEqual(len(adj_pairs), 12)
        # Across 3 blocks, cyclic WHITE->RED wraparound covers all 12 directed pairs!
        self.assertEqual(len(wrap_pairs), 12)
        self.assertEqual(WILLIAMS_SQUARE, WILLIAMS_SQUARES[0])

    def test_trade_validation_rejects_all_catanatron_bugs(self) -> None:
        g = create_fixed_seat_game(seed=10)
        while g.state.is_initial_build_phase or g.playable_actions[0].action_type == ActionType.ROLL:
            g.play_tick()
        active = g.state.current_color()
        opp = next(c for c in SEAT_COLORS if c != active)
        ak = player_key(g.state, active)
        ok_key = player_key(g.state, opp)
        g.state.player_state[f"{ak}_WOOD_IN_HAND"] = 2
        g.state.player_state[f"{ak}_ORE_IN_HAND"] = 0
        g.state.player_state[f"{ok_key}_ORE_IN_HAND"] = 2

        self.assertFalse(validate_trade_offer(g, active, (-1, 2, 0, 0, 0), (0, 0, 0, 0, 1))[0])
        self.assertFalse(validate_trade_offer(g, active, (0, 0, 0, 0, 0), (0, 0, 0, 0, 1))[0])
        self.assertFalse(validate_trade_offer(g, active, (1, 0, 0, 0, 0), (1, 0, 0, 0, 0))[0])
        self.assertFalse(validate_trade_offer(g, active, (0, 0, 0, 0, 1), (1, 0, 0, 0, 0))[0])
        self.assertFalse(validate_trade_offer(g, active, (5, 0, 0, 0, 0), (0, 0, 0, 0, 1))[0])
        ok, reason = validate_trade_offer(g, active, (1, 0, 0, 0, 0), (0, 0, 0, 0, 1))
        self.assertTrue(ok, reason)

    def test_commit_domestic_trade_all_four_seats_and_replay(self) -> None:
        g = create_fixed_seat_game(seed=22)
        while g.state.is_initial_build_phase:
            g.play_tick()

        tested_seats = set()
        safety = 0
        while len(tested_seats) < 4 and safety < 200:
            safety += 1
            active = g.state.current_color()
            if (
                active not in tested_seats
                and g.state.current_prompt.value == "PLAY_TURN"
                and g.playable_actions[0].action_type != ActionType.ROLL
                and not g.state.is_road_building
            ):
                partner = next(c for c in SEAT_COLORS if c != active)
                ak = player_key(g.state, active)
                pk = player_key(g.state, partner)
                if g.state.player_state[f"{ak}_WOOD_IN_HAND"] == 0 and g.state.resource_freqdeck[0] > 0:
                    g.state.player_state[f"{ak}_WOOD_IN_HAND"] += 1
                    g.state.resource_freqdeck[0] -= 1
                if g.state.player_state[f"{pk}_ORE_IN_HAND"] == 0 and g.state.resource_freqdeck[4] > 0:
                    g.state.player_state[f"{pk}_ORE_IN_HAND"] += 1
                    g.state.resource_freqdeck[4] -= 1

                if (
                    g.state.player_state[f"{ak}_WOOD_IN_HAND"] > 0
                    and g.state.player_state[f"{pk}_ORE_IN_HAND"] > 0
                ):
                    before_a_wood = g.state.player_state[f"{ak}_WOOD_IN_HAND"]
                    before_p_ore = g.state.player_state[f"{pk}_ORE_IN_HAND"]
                    offer = TradeOffer(offerer=active, give=(1, 0, 0, 0, 0), ask=(0, 0, 0, 0, 1))
                    commit_domestic_trade(g, offer, partner)
                    verify_game_invariants(g)
                    self.assertEqual(g.state.player_state[f"{ak}_WOOD_IN_HAND"], before_a_wood - 1)
                    self.assertEqual(g.state.player_state[f"{pk}_ORE_IN_HAND"], before_p_ore - 1)
                    self.assertEqual(g.state.current_color(), active)
                    tested_seats.add(active)
            g.play_tick()
        self.assertEqual(len(tested_seats), 4, f"Only tested seats {tested_seats}")

    def test_viewer_scoped_render_hides_offerer_hand_from_responder(self) -> None:
        g = create_fixed_seat_game(seed=31)
        while g.state.num_turns < 25 and g.winning_color() is None:
            g.play_tick()

        offerer = g.state.current_color()
        responder = next(c for c in SEAT_COLORS if c != offerer)

        before, _ = render_position(g, playable_actions=[], viewer=responder, include_legal_moves=False)
        cloned = g.copy()
        redeal_hidden_information(cloned, active_color=responder, redeal_seed=777)
        after, _ = render_position(cloned, playable_actions=[], viewer=responder, include_legal_moves=False)
        self.assertEqual(before, after)
        self.assertIn(f"=== YOUR STATUS ({responder.value}) ===", before)
        self.assertNotIn(f"=== YOUR STATUS ({offerer.value}) ===", before)

    def test_trade_bot_guards_ratio_leader_vp_and_max_cards(self) -> None:
        g = create_fixed_seat_game(seed=15)
        while g.state.num_turns < 20 and g.winning_color() is None:
            g.play_tick()
        active = g.state.current_color()
        opp = next(c for c in SEAT_COLORS if c != active)
        bot = TradeValueFunctionBot(leader_vp_block=8, max_give_ratio=2.0, propose_margin=0.0)

        ok = player_key(g.state, opp)
        g.state.player_state[f"{ok}_ORE_IN_HAND"] = 4
        bad_ratio = TradeOffer(offerer=active, give=(1, 0, 0, 0, 0), ask=(0, 0, 0, 0, 4))
        self.assertEqual(bot.decide_trade_response(g, opp, bad_ratio), "reject")

        # Respect max_cards_per_side=1 on proposal
        ak = player_key(g.state, active)
        g.state.player_state[f"{ak}_WOOD_IN_HAND"] = 6
        offer = bot.maybe_propose_trade(g, active, 0, set(), max_cards_per_side=1)
        if offer is not None:
            self.assertLessEqual(sum(offer.give), 1)
            self.assertLessEqual(sum(offer.ask), 1)

        # Offerer at 8+ visible VP stops proposing AND responders refuse them
        g.state.player_state[f"{ak}_VICTORY_POINTS"] = 8
        self.assertIsNone(bot.maybe_propose_trade(g, active, 0, set()))
        fair_offer = TradeOffer(offerer=active, give=(0, 0, 0, 1, 0), ask=(0, 0, 0, 0, 1))
        self.assertEqual(bot.decide_trade_response(g, opp, fair_offer), "reject")


class TestV2ParsersAndPrompts(unittest.TestCase):
    def test_system_prompt_reflects_trading_settings(self) -> None:
        p_on = build_v2_system_prompt(enable_trading=True, max_offers=1, max_cards=2)
        self.assertIn("up to 1 trade offer(s)", p_on)
        self.assertIn("up to 2 card(s)", p_on)

        p_off = build_v2_system_prompt(enable_trading=False, max_offers=2, max_cards=4)
        self.assertIn("DISABLED", p_off)
        self.assertNotIn("trade offer(s)", p_off)

    def test_fenced_then_raw_json_takes_final_position(self) -> None:
        # Opus 5.6 P0 #4 regression: abandoned fenced answer followed by raw JSON must pick the raw JSON!
        resp = '```json\n{"action": "accept"}\n```\nActually no, they are at 9 VP. {"action": "reject"}'
        self.assertEqual(parse_trade_response_action(resp).kind, "reject")

        turn_resp = '```json\n{"action": "trade", "give": {"WOOD": 1}, "ask": {"ORE": 1}}\n```\nChanged my mind: {"action": "move", "move": 2}'
        parsed = parse_turn_action(turn_resp, num_moves=4, allow_trade=True)
        self.assertEqual((parsed.kind, parsed.move_number), ("move", 2))

    def test_json_action_parsers(self) -> None:
        p1 = parse_turn_action('Reasoning here.\n```json\n{"action": "move", "move": 3}\n```', 5, True)
        self.assertEqual((p1.kind, p1.move_number), ("move", 3))

        p2 = parse_turn_action('Let us deal.\n{"action": "trade", "give": {"WOOD": 1}, "ask": {"ORE": 1}}', 5, True)
        self.assertEqual(p2.kind, "trade")
        self.assertEqual(p2.give, (1, 0, 0, 0, 0))
        self.assertEqual(p2.ask, (0, 0, 0, 0, 1))

        self.assertEqual(parse_turn_action('{"action": "trade", "give": {"WOOD": 1}, "ask": {"ORE": 1}}', 5, False).kind, "invalid")
        self.assertEqual(parse_trade_response_action('{"action": "accept"}').kind, "accept")
        self.assertEqual(parse_trade_response_action('{"action": "reject"}').kind, "reject")
        self.assertEqual(parse_trade_response_action("MOVE: 1").kind, "invalid")
        self.assertEqual(parse_trade_confirm_action('{"action": "confirm", "partner": "BLUE"}', [Color.BLUE]).partner, "BLUE")
        self.assertEqual(parse_trade_confirm_action('{"action": "confirm", "partner": "RED"}', [Color.BLUE]).kind, "invalid")
        self.assertEqual(parse_trade_confirm_action('{"action": "cancel"}', [Color.BLUE]).kind, "cancel")
        pd = parse_batched_discard_action('{"action": "discard", "cards": {"WOOD": 2, "WHEAT": 1}}', 3)
        self.assertEqual(pd.kind, "discard")
        self.assertEqual(pd.discard_cards, (2, 0, 0, 1, 0))
        self.assertEqual(parse_batched_discard_action('{"action": "discard", "cards": {"WOOD": 2}}', 3).kind, "invalid")


class TestV2ArenaResumeAndManifest(unittest.TestCase):
    def test_random_trade_games_conserve_cards_and_replay_exact(self) -> None:
        players = [BotSeatPlayer("random_trade", f"rt#{i}") for i in range(4)]
        total_trades = 0
        for seed in range(500, 510):
            res = play_arena_game(
                game_id=f"stress_{seed}",
                board_seed=seed,
                seat_players=players,
                enable_trading=True,
                verify_invariants_each_step=True,
            )
            total_trades += res["total_trades_completed"]
            snap = GameSnapshot.from_dict(res["final_snapshot"])
            replayed = replay_snapshot(snap)
            verify_game_invariants(replayed)
            self.assertEqual(tuple(replayed.state.colors), SEAT_COLORS)
        self.assertGreater(total_trades, 0)

    def test_first_legal_seat_supported(self) -> None:
        players = [BotSeatPlayer("first_legal", "fl"), BotSeatPlayer("random", "r1"), BotSeatPlayer("random", "r2"), BotSeatPlayer("random", "r3")]
        res = play_arena_game(game_id="fl_test", board_seed=520, seat_players=players, enable_trading=True)
        self.assertEqual(len(res["seats"]), 4)

    def test_torn_log_resumed_twice_never_corrupts(self) -> None:
        players = [BotSeatPlayer("trade_value_fn", f"tvf#{i}") for i in range(4)]
        with tempfile.TemporaryDirectory() as td:
            log_full = Path(td) / "full.jsonl"
            full_res = play_arena_game(
                game_id="torn_test",
                board_seed=601,
                seat_players=players,
                enable_trading=True,
                decision_log_path=log_full,
            )
            lines = log_full.read_text(encoding="utf-8").splitlines()
            self.assertGreater(len(lines), 15)

            # Simulate torn crash #1 (partial JSON fragment at EOF without newline)
            log_torn = Path(td) / "torn.jsonl"
            log_torn.write_text("\n".join(lines[:6]) + '\n{"step": 6, "event": "mo', encoding="utf-8")
            loaded1 = _load_jsonl(log_torn, repair_torn_tail=True)
            self.assertEqual(len(loaded1), 6)

            # Append valid line #6 then simulate torn crash #2
            with log_torn.open("a", encoding="utf-8") as f:
                f.write(lines[6] + '\n{"step": 7, "brok')
            loaded2 = _load_jsonl(log_torn, repair_torn_tail=True)
            self.assertEqual(len(loaded2), 7)

            # Now resume to completion and verify exact equivalence with uninterrupted run!
            resumed = play_arena_game(
                game_id="torn_test",
                board_seed=601,
                seat_players=players,
                enable_trading=True,
                decision_log_path=log_torn,
            )
            self.assertEqual(full_res["winner_color"], resumed["winner_color"])
            self.assertEqual(full_res["turns"], resumed["turns"])
            self.assertEqual(full_res["total_trades_completed"], resumed["total_trades_completed"])
            self.assertEqual(
                [s["final_vp"] for s in full_res["seats"]],
                [s["final_vp"] for s in resumed["seats"]],
            )

    def test_mid_trade_phase_interrupt_and_resume_preserves_offer_and_responses(self) -> None:
        # Force a failure during responder and confirm phases, then resume without re-asking completed phases!
        base_players = [BotSeatPlayer("random_trade", f"rt#{i}") for i in range(4)]
        with tempfile.TemporaryDirectory() as td:
            log_full = Path(td) / "ref.jsonl"
            ref = play_arena_game(
                game_id="phase_fail",
                board_seed=503,
                seat_players=base_players,
                enable_trading=True,
                decision_log_path=log_full,
            )
            # Verify granular trade events exist in the log
            events = [e["event"] for e in _load_jsonl(log_full)]
            self.assertIn("trade_offer", events)
            self.assertIn("trade_response", events)
            self.assertIn("trade_confirm", events)

            # Cut right after the FIRST `trade_offer` (before responses) and right after FIRST `trade_confirm`
            for cut_event in ("trade_offer", "trade_response"):
                cut_idx = next(i for i, ev in enumerate(events) if ev == cut_event) + 1
                cut_log = Path(td) / f"cut_{cut_event}.jsonl"
                raw_lines = log_full.read_text(encoding="utf-8").splitlines()
                cut_log.write_text("\n".join(raw_lines[:cut_idx]) + "\n", encoding="utf-8")
                resumed = play_arena_game(
                    game_id="phase_fail",
                    board_seed=503,
                    seat_players=base_players,
                    enable_trading=True,
                    decision_log_path=cut_log,
                )
                self.assertEqual(ref["winner_color"], resumed["winner_color"])
                self.assertEqual(ref["turns"], resumed["turns"])
                self.assertEqual(ref["total_trades_completed"], resumed["total_trades_completed"])

    def test_failed_retry_still_records_first_call_cost_and_audit(self) -> None:
        calls_made = [0]

        def fake_call(_agent, _sys, _usr):
            calls_made[0] += 1
            if calls_made[0] == 1:
                return LLMCallResult(
                    text="not json at all",
                    stop_reason="MAX_TOKENS",
                    resolved_model="stub-v1",
                    input_tokens=100,
                    output_tokens=50,
                    estimated_cost_usd=0.0123,
                )
            raise QuotaExhaustedError("Simulated quota stop on attempt 2")

        with tempfile.TemporaryDirectory() as td:
            calls_log = Path(td) / "calls.jsonl"
            spent = [0.0]
            llm_seat = LLMSeatPlayer("stub", _StubAgent(), seat_label="stub_llm")  # type: ignore[arg-type]
            seats = [llm_seat] + [BotSeatPlayer("trade_value_fn", f"b{i}") for i in range(3)]
            with mock.patch("cataneval.arena._call_llm_agent", side_effect=fake_call):
                with self.assertRaises(QuotaExhaustedError):
                    play_arena_game(
                        game_id="retry_cost_test",
                        board_seed=777,
                        seat_players=seats,
                        calls_log_path=calls_log,
                        max_budget_usd=5.0,
                        spent_usd_ref=spent,
                    )
            self.assertAlmostEqual(spent[0], 0.0123, places=6)
            audit_rows = _load_jsonl(calls_log)
            self.assertEqual(len(audit_rows), 1)
            self.assertEqual(audit_rows[0]["raw_response"], "not json at all")
            self.assertEqual(audit_rows[0]["stop_reason"], "MAX_TOKENS")
            self.assertTrue(audit_rows[0]["truncated"])
            self.assertFalse(audit_rows[0]["parse_ok"])

    def test_manifest_refuses_config_mismatch_in_same_out_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            rep1 = run_williams_arena(
                agent_specs=["random", "random", "random", "random"],
                num_blocks=1,
                start_seed=700,
                enable_trading=True,
                out_dir=out,
            )
            self.assertTrue(rep1["summary"]["complete"])
            # Different seats in same dir -> MUST raise ValueError!
            with self.assertRaises(ValueError):
                run_williams_arena(
                    agent_specs=["value_fn", "value_fn", "value_fn", "value_fn"],
                    num_blocks=1,
                    start_seed=700,
                    enable_trading=True,
                    out_dir=out,
                )
            # Different trading flag in same dir -> MUST raise ValueError!
            with self.assertRaises(ValueError):
                run_williams_arena(
                    agent_specs=["random", "random", "random", "random"],
                    num_blocks=1,
                    start_seed=700,
                    enable_trading=False,
                    out_dir=out,
                )

    def test_williams_arena_block_runs_cleanly_and_1block_se_is_none(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rep = run_williams_arena(
                agent_specs=["trade_value_fn", "trade_value_fn", "value_fn", "random"],
                num_blocks=1,
                start_seed=700,
                enable_trading=True,
                out_dir=Path(td),
            )
            self.assertTrue(rep["summary"]["complete"])
            self.assertEqual(rep["summary"]["complete_blocks"], 1)
            self.assertEqual(rep["summary"]["complete_games"], 4)
            for row in rep["summary"]["standings"]:
                self.assertIsNone(row["block_se_win_rate"])
                self.assertIsNone(row["block_se_vp"])
                self.assertIsNone(row["block_se_placement"])

    def test_budget_cap_pauses_before_call_without_fallback(self) -> None:
        class ExpensiveStubSeat(BotSeatPlayer):
            def choose_turn(self, *args, **kwargs):
                kwargs["tracker"].reserve(1.50)
                return super().choose_turn(*args, **kwargs)

        seats = [ExpensiveStubSeat("trade_value_fn", "stub")] + [
            BotSeatPlayer("trade_value_fn", f"b{i}") for i in range(3)
        ]
        with self.assertRaises(BudgetCapExceededError):
            play_arena_game(
                game_id="budget_test",
                board_seed=777,
                seat_players=seats,
                max_budget_usd=1.00,
                spent_usd_ref=[0.0],
            )


if __name__ == "__main__":
    unittest.main()
