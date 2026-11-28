"""Ruleset-specific move validation across SGF, play, and variation previews."""

import tempfile
import unittest
from pathlib import Path

from nightygo.game_controller import GameController
from nightygo.model import BLACK, WHITE, GoGame, IllegalMove, canonical_rules
from nightygo.sgf import SgfError, parse_sgf
from nightygo.sgf_session import SgfGameSession
from nightygo.variation import VariationPreview


class RulePresetTests(unittest.TestCase):
    corner = "SZ[3]AB[aa]AW[ba][bb][ac]PL[B]"

    def test_self_capture_round_trip_and_preview(self):
        for name in ("NZ", "New Zealand", "Tromp-Taylor"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "self-capture.sgf"
                path.write_text(f"(;{self.corner}RU[{name}])")
                controller = GameController()
                self.assertTrue(controller.load_sgf(path))
                original = controller.game.board
                pv = VariationPreview(controller.game, ("A2", "C1"))
                self.assertEqual(pv.vertices, ["A2", "C1"])
                self.assertFalse(pv.markers())
                self.assertEqual(controller.game.board, original)
                self.assertTrue(controller.play_at(0, 1))
                self.assertEqual(controller.whiteCaptures, 2)
                self.assertEqual(controller.game.last_move.self_captured, ((0, 0), (0, 1)))
                self.assertTrue(controller.save_sgf())
                self.assertTrue(controller.undo())
                self.assertEqual(controller.game.board, original)
                self.assertTrue(controller.redo())
                loaded = GameController()
                self.assertTrue(loaded.load_sgf(path))
                self.assertEqual(loaded.game.board, controller.game.board)
                self.assertEqual(loaded.whiteCaptures, 2)
                self.assertEqual(loaded.game.board[0][0], 0)
                self.assertEqual(loaded.game.board[1][0], 0)

    def test_unsupported_self_captures_remain_illegal(self):
        for name in ("Japanese", "Chinese", "Chinese-OGS", "AGA", "", "Custom"):
            with self.subTest(name=name), self.assertRaises(SgfError):
                tree = parse_sgf(f"(;{self.corner}RU[{name}];B[ab])").games[0]
                SgfGameSession(tree, start_at_end=True)
        for name in ("NZ", "Tromp-Taylor"):
            game = GoGame(3, name)
            game.set_setup_stones(white=((0, 1), (1, 0)))
            with self.assertRaisesRegex(IllegalMove, "Suicide"):
                game.play(0, 0)

    def test_superko_turn_distinction_and_explicit_player_after_setup(self):
        # Black fills a 2×2 board while White passes. Self-capture returns to the
        # empty opening diagram, but this time White would be the next player.
        for name, legal in (("Tromp-Taylor", False), ("NZ", True)):
            game = GoGame(2, name)
            for point in ((0, 0), (1, 1), (1, 0)):
                game.play(*point)
                game.pass_turn()
            if legal:
                self.assertEqual(len(game.play(0, 1).self_captured), 4)
                self.assertEqual(game.to_play, WHITE)
                self.assertEqual(game.undo().color, BLACK)
                self.assertEqual(len(game.redo().self_captured), 4)
            else:
                with self.assertRaisesRegex(IllegalMove, "positional superko"):
                    game.play(0, 1)

    def test_named_ko_presets_and_legacy_default(self):
        # An SGF can explicitly change the player. White passes once before
        # retaking the ko as White. Simple ko has expired; superko has not.
        setup = "SZ[9]AB[ab][cb][ba]AW[bb][ac][cc][bd]"
        for rule in ("Chinese", "Japanese", "", "Unknown"):
            root = parse_sgf(f"(;{setup}RU[{rule}];B[bc];W[];W[bb])").games[0]
            self.assertEqual(SgfGameSession(root, start_at_end=True).game.board[1][1], WHITE)
        for rule in ("Chinese-OGS", "Chinese-KGS", "AGA", "NZ", "Tromp-Taylor"):
            with self.subTest(rule=rule), self.assertRaises(SgfError):
                root = parse_sgf(f"(;{setup}RU[{rule}];B[bc];W[];W[bb])").games[0]
                SgfGameSession(root, start_at_end=True)
        self.assertEqual(canonical_rules("Chinese KGS"), "chinese-ogs")
        self.assertEqual(canonical_rules("NZ"), "new-zealand")

    def test_edit_rules_validates_active_line_before_saving_any_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rules.sgf"
            path.write_text(f"(;{self.corner})")
            controller = GameController()
            self.assertTrue(controller.load_sgf(path))
            self.assertFalse(controller.play_at(0, 1))
            controller.set_root_property("RU", "NZ")
            self.assertTrue(controller.play_at(0, 1))
            controller.set_game_info({"RU": "Japanese", "PB": "should not be saved"})
            self.assertEqual(controller.root.values("RU"), ["NZ"])
            self.assertFalse(controller.root.values("PB"))
            self.assertEqual(controller.whiteCaptures, 2)
