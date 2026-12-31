"""Regression tests for per-game SGF edit undo and navigation."""

from pathlib import Path
import tempfile
import unittest

from nightygo.game_controller import GameController
from nightygo.sgf import serialize_sgf


class TreeParityTests(unittest.TestCase):
    def test_promote_entire_path_restore_indices_and_keep_later_moves(self):
        c = GameController()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "games.sgf"
            path.write_text("(;SZ[9](;B[aa])(;B[bb](;W[cc])(;W[cc];B[dd])))(;SZ[13])")
            self.assertTrue(c.load_sgf(path))
            original = serialize_sgf(c.collection)
            fork = c.root.children[1]
            last = fork.children[1].children[0]
            self.assertTrue(c.navigate_to(fork.children[1]))
            self.assertTrue(c.last())
            self.assertIs(c.current_node, last)
            self.assertTrue(c.can_promote)
            self.assertTrue(c.make_current_variation_mainline())
            self.assertFalse(c.can_promote)
            self.assertTrue(c.first())
            self.assertTrue(c.last())
            self.assertIs(c.current_node, last)
            self.assertTrue(c.delete_current_variation())
            self.assertTrue(c.select_game(1))
            self.assertFalse(c.can_undo_tree_edit)
            self.assertTrue(c.select_game(0))
            self.assertTrue(c.undo_tree_edit())
            self.assertIs(c.current_node, last)
            self.assertTrue(c.undo_tree_edit())
            self.assertEqual(serialize_sgf(c.collection), original)
            self.assertFalse(c.isDirty)
            self.assertTrue(c.delete_current_variation())
            self.assertTrue(c.play_at(5, 6))
            new_node = c.current_node
            self.assertTrue(c.undo_tree_edit())
            self.assertIs(c.current_node, last)
            self.assertIs(c.session.path[-2].children[1], new_node)
            self.assertTrue(c.delete_current_variation())
            c.new_game()
            self.assertFalse(c.can_undo_tree_edit)
