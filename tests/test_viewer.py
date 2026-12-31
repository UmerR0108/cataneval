"""Tests for the CatanEval v2.0/v2.1 self-contained HTML replay & negotiation transcript viewer."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from cataneval.arena import run_williams_arena
from cataneval.viewer import (
    _build_timeline_events,
    _read_jsonl_readonly,
    _safe_inline_json,
    build_replay_payload,
    export_replay_html,
)


class TestReplayViewer(unittest.TestCase):
    def test_safe_inline_json_escapes_script_tags(self) -> None:
        raw = {"msg": "</script><script>alert(1)</script>&\u2028\u2029"}
        encoded = _safe_inline_json(raw)
        self.assertNotIn("</script>", encoded)
        self.assertNotIn("<script>", encoded)
        self.assertIn("\\u003c/script\\u003e", encoded)

    def test_build_timeline_events_decodes_moves_counters_notes_and_v20_confirms(self) -> None:
        game_row = {
            "seats": [
                {"color": "RED", "agent": "gemini"},
                {"color": "BLUE", "agent": "opus"},
                {"color": "ORANGE", "agent": "gemma"},
                {"color": "WHITE", "agent": "bot"},
            ]
        }
        entries = [
            {
                "step": 0,
                "event": "move",
                "turn": 1,
                "color": "RED",
                "action": {"color": "RED", "type": "BUILD_SETTLEMENT", "value": 14},
            },
            {
                "step": 1,
                "event": "move",
                "turn": 2,
                "color": "RED",
                "action": {"color": "RED", "type": "BUY_DEVELOPMENT_CARD", "value": None},
            },
            {
                "step": 2,
                "event": "move",
                "turn": 3,
                "color": "RED",
                "action": {
                    "color": "RED",
                    "type": "MARITIME_TRADE",
                    "value": {"__tuple__": ["WOOD", "WOOD", "WOOD", "WOOD", "ORE"]},
                },
            },
            {
                "step": 3,
                "event": "move",
                "turn": 4,  # END_TURN logged after num_turns increments -> should display as T3!
                "color": "RED",
                "action": {"color": "RED", "type": "END_TURN", "value": None},
                "message": "Passing turn",
                "note": "Secret RED plan",
            },
            # v2.1 counter-offer + cancel
            {
                "step": 4,
                "event": "trade_offer",
                "turn": 5,
                "color": "BLUE",
                "give": [1, 0, 0, 0, 0],
                "ask": [0, 0, 0, 0, 1],
                "message": "Wood for ore?",
                "note": "Blue secret",
            },
            {
                "step": 4,
                "event": "trade_response",
                "turn": 5,
                "color": "BLUE",
                "responder": "RED",
                "decision": "counter",
                "counter_give": [0, 0, 1, 0, 0],
                "counter_ask": [1, 0, 0, 0, 0],
                "message": "How about sheep?",
                "note": "Red counter note",
            },
            {
                "step": 4,
                "event": "trade_confirm",
                "turn": 5,
                "color": "BLUE",
                "resolution": "cancel",
                "partner": None,
                "status": "cancelled",
                "message": "No thanks",
            },
            # Legacy v2.0 confirm without `resolution` field
            {
                "step": 5,
                "event": "trade_offer",
                "turn": 6,
                "color": "ORANGE",
                "give": [0, 1, 0, 0, 0],
                "ask": [0, 0, 0, 1, 0],
            },
            {
                "step": 5,
                "event": "trade_response",
                "turn": 6,
                "color": "ORANGE",
                "responder": "WHITE",
                "decision": "accept",
            },
            {
                "step": 5,
                "event": "trade_confirm",
                "turn": 6,
                "color": "ORANGE",
                "partner": "WHITE",
                "status": "completed",
            },
        ]

        items = _build_timeline_events(game_row, entries, include_notes=True)
        moves = [x for x in items if x["kind"] == "move"]
        self.assertEqual([m["action_type"] for m in moves], ["BUILD_SETTLEMENT", "BUY_DEVELOPMENT_CARD", "MARITIME_TRADE", "END_TURN"])
        self.assertEqual(moves[0]["action_value"], "at node 14")
        self.assertEqual(moves[1]["action_value"], "")
        self.assertEqual(moves[2]["action_value"], "4 WOOD -> 1 ORE")
        self.assertEqual(moves[3]["turn"], 3)
        self.assertEqual(moves[3]["note"], "Secret RED plan")

        trades = [x for x in items if x["kind"] == "trade"]
        self.assertEqual(len(trades), 2)
        self.assertEqual(trades[0]["responses"][0]["decision"], "counter")
        self.assertEqual(trades[0]["confirm"]["resolution"], "cancel")
        self.assertEqual(trades[1]["confirm"]["resolution"], "original")

        # `--no-notes` strips private notes completely!
        stripped = _build_timeline_events(game_row, entries, include_notes=False)
        for item in stripped:
            self.assertIsNone(item.get("note"))
            self.assertFalse(item["has_note"])
            for r in item.get("responses", []):
                self.assertIsNone(r.get("note"))

    def test_readonly_jsonl_skips_torn_tail_without_modifying_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "torn.jsonl"
            raw = '{"a": 1}\n{"broken": '
            p.write_text(raw, encoding="utf-8")
            rows = _read_jsonl_readonly(p)
            self.assertEqual(rows, [{"a": 1}])
            self.assertEqual(p.read_text(encoding="utf-8"), raw)

    def test_export_replay_html_from_arena_run_and_empty_guard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # Empty games.jsonl raises ValueError cleanly
            empty_dir = Path(td) / "empty"
            empty_dir.mkdir()
            (empty_dir / "games.jsonl").write_text("", encoding="utf-8")
            with self.assertRaises(ValueError):
                build_replay_payload(empty_dir)

            arena_dir = Path(td) / "run"
            run_williams_arena(
                agent_specs=["trade_value_fn", "trade_value_fn", "value_fn", "random"],
                num_blocks=1,
                start_seed=710,
                enable_trading=True,
                enable_counter_offers=True,
                max_turns=80,
                out_dir=arena_dir,
            )
            payload = build_replay_payload(arena_dir)
            self.assertEqual(len(payload["games"]), 4)
            for g in payload["games"]:
                self.assertGreater(len(g["vp_timeline"]), 1)
                moves = [e for e in g["timeline"] if e["kind"] == "move"]
                self.assertTrue(
                    any(m["action_type"] == "BUILD_SETTLEMENT" for m in moves),
                    f"Expected BUILD_SETTLEMENT in timeline for {g['game_id']}",
                )
                for m in moves:
                    self.assertNotIn("__tuple__", m["action_value"])
                    self.assertNotEqual(m["action_value"], "None")

            html_path = Path(td) / "replay.html"
            export_replay_html(arena_dir, html_path, include_notes=False)
            content = html_path.read_text(encoding="utf-8")
            self.assertIn("<!DOCTYPE html>", content)
            self.assertIn("CatanEval Replay", content)
            self.assertNotIn("__PAYLOAD_JSON__", content)

            first_id = payload["games"][0]["game_id"]
            single = build_replay_payload(arena_dir, game_id=first_id)
            self.assertEqual(len(single["games"]), 1)
            self.assertEqual(single["games"][0]["game_id"], first_id)


if __name__ == "__main__":
    unittest.main()
