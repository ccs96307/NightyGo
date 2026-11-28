import unittest

from nightygo.model import GoGame
from nightygo.variation import VariationPreview


class VariationTests(unittest.TestCase):
    def test_preview_captures_passes_and_undo_keep_original_state(self):
        game = GoGame(9)
        game.set_setup_stones(black=((0, 1), (2, 1), (1, 0)),
                              white=((1, 1), (0, 2), (2, 2), (1, 3)))
        before = game.board
        preview = VariationPreview(game, ("B7", "pass", "J1", "I4"))
        self.assertEqual(preview.vertices, ["B7", "pass", "J1"])
        self.assertEqual(preview.step, 1)
        self.assertEqual(preview.game.board[1][1], 0)
        preview.seek(3)
        self.assertEqual([m[:2] for m in preview.markers()], [[19, "1"], [80, "3"]])
        preview.seek(0)
        self.assertEqual(preview.game.board, before)
        self.assertEqual(preview.markers(), [])
        self.assertEqual(game.board, before)
        self.assertFalse(game.can_undo)
        self.assertEqual(game.moves, [])

    def test_preview_truncates_before_illegal_ko_recapture(self):
        game = GoGame(9)
        game.set_setup_stones(black=((0, 1), (2, 1), (1, 0)),
                              white=((1, 1), (0, 2), (2, 2), (1, 3)))
        preview = VariationPreview(game, ("B7", "B8"))
        self.assertEqual(preview.vertices, ["B7"])
