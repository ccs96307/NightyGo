"""Exercise the shared JS rules through Qt's engine, as used by the desktop UI."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from nightygo.model import GoGame
from nightygo.scoring import RuleEstimator, board_markers


class DesktopRuleScoringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.estimator = RuleEstimator()

    def test_influence_and_komi(self):
        game = GoGame(19)
        game.play(3, 3)
        game.play(15, 15)
        estimate = self.estimator.estimate(game, 7.5)
        self.assertEqual(estimate["ownership"][3*19+4], 2)
        self.assertEqual(estimate["ownership"][15*19+14], -2)
        self.assertEqual(estimate["ownership"][9*19+9], 0)
        self.assertEqual(estimate["white"] - estimate["black"], 7.5)
        self.assertTrue(board_markers(estimate, True, False))
        self.assertFalse(board_markers(estimate, False, True))

    def test_clearly_trapped_stone_has_separate_dead_marker(self):
        excluded = {(0, 0), (8, 0), (4, 4), (5, 4)}
        black = tuple((x, y) for x in range(9) for y in range(9) if (x, y) not in excluded)
        game = GoGame(9)
        game.set_setup_stones(black=black, white=((4, 4),))
        estimate = self.estimator.estimate(game, 0)
        self.assertEqual(estimate["deadGroupCount"], 1)
        self.assertEqual(estimate["black"], 81)
        self.assertEqual(board_markers(estimate, False, True)[0][:2], [40, "×"])
        self.assertEqual(game.board[4][4], 2)

    def test_shared_liberties_are_marked_possible_seki_and_remain_neutral(self):
        game = GoGame(3)
        game.set_setup_stones(black=((0, 0), (0, 1), (1, 1), (0, 2)),
                              white=((2, 0), (2, 1), (2, 2)))
        result = self.estimator.estimate(game, 0)
        self.assertEqual(result["sekiGroups"], 2)
        self.assertEqual(sorted(result["fightMarks"]), [[1, "seki"], [7, "seki"]])
        self.assertFalse(result["ownership"][1] or result["ownership"][7])

    def test_ko_uses_preceding_board_and_clears_after_a_pass(self):
        game = GoGame(9)
        game.set_setup_stones(black=((0, 1), (2, 1), (1, 0)),
                              white=((1, 1), (0, 2), (2, 2), (1, 3)))
        game.play(1, 2)
        result = self.estimator.estimate(game, 6.5)
        self.assertIn([10, "ko"], result["fightMarks"])
        self.assertEqual(result["ownership"][10], 0)
        game.pass_turn()
        self.assertEqual(self.estimator.estimate(game, 6.5)["koCount"], 0)
