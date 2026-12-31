"""Test portable root metadata and off-line variations."""

import unittest

from nightygo.game_controller import GameController, handicap_points
from nightygo.model import BLACK, WHITE
from nightygo.sgf import parse_sgf
from nightygo.sgf_session import SgfGameSession


class SetupTests(unittest.TestCase):
    def test_handicap_order_reset_and_no_midgame_overwrite(self):
        self.assertEqual(handicap_points(9, 5), ["gc", "cg", "gg", "cc", "ee"])
        self.assertEqual(handicap_points(19, 2), ["pd", "dp"])
        for size in (9, 13, 19):
            c = GameController()
            c.new_game(size)
            for count in range(2, 10):
                self.assertTrue(c.set_game_info({"HA": str(count), "KM": "0.5"}))
                self.assertEqual(len(set(c.root.values("AB"))), count)
                self.assertEqual(sum(row.count(BLACK) for row in c.game.board), count)
                self.assertEqual(c.game.to_play, WHITE)
            self.assertTrue(c.set_game_info({"HA": "0"}))
            self.assertEqual(c.game.to_play, BLACK)
            self.assertFalse(c.root.values("AB"))
            self.assertTrue(c.play_at(0, 0))
            self.assertFalse(c.set_game_info({"HA": "2", "PB": "ignored"}))
            self.assertFalse(c.root.values("PB"))

    def test_custom_setup_invalid_komi_and_hidden_suicide(self):
        c = GameController()
        for value in ("nan", "inf", "invalid"):
            self.assertFalse(c.set_game_info({"PB": "ignored", "KM": value}))
        self.assertFalse(c.root.values("PB"))
        c.session = SgfGameSession(parse_sgf("(;SZ[9]AB[aa])").games[0])
        self.assertFalse(c.can_change_handicap)
        self.assertFalse(c.set_game_info({"HA": "3"}))
        self.assertEqual(c.root.values("AB"), ["aa"])
        c.session = SgfGameSession(parse_sgf(
            "(;SZ[3]AB[aa]AW[ba][bb][ac]PL[B]RU[NZ](;B[cc])(;B[ab]))"
        ).games[0])
        self.assertTrue(c.next())
        self.assertFalse(c.set_game_info({"RU": "Japanese", "PB": "ignored"}))
        self.assertEqual(c.root.values("RU"), ["NZ"])
        self.assertFalse(c.root.values("PB"))
