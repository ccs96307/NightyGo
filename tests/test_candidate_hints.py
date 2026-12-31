import unittest

from nightygo.engine import AnalysisMove
from nightygo.ui.candidate_hint import CandidateHint


class CandidateHintTests(unittest.TestCase):
    def hint(self, score, *, visits=32, winrate=.8, order=1, root=0., children=()):
        move = AnalysisMove(vertex="Q16", visits=visits, winrate=winrate, score_lead=score, order=order)
        return CandidateHint.for_move(move, 19, root, set(children))

    def test_expected_point_loss_drives_all_six_classes(self):
        for loss, color in [(12, "#72216b"), (6, "#cc0000"), (3, "#e6661a"), (1.5, "#f2f200"),
                            (0.5, "#abe62e"), (0.49, "#1e9600"), (-2, "#1e9600")]:
            with self.subTest(loss=loss):
                self.assertEqual(self.hint(-loss, winrate=.01).fill, color)
                self.assertEqual(self.hint(-loss, winrate=.99).fill, color)
        self.assertEqual(self.hint(3, root=None).fill, "#667381")
        self.assertEqual(self.hint(None).fill, "#667381")

    def test_compact_and_precise_rates_and_threshold_rounding(self):
        from nightygo.ui.candidate_hint import loss_label
        hint = self.hint(-1, winrate=.638, order=4)
        self.assertEqual(hint.label_for_step(24), "5")
        self.assertEqual(hint.label_for_step(32), "63.8")
        self.assertEqual(hint.label_for_step(44), "63.8%")
        self.assertEqual(loss_label(0, -.49), "<0.5")
        self.assertEqual(loss_label(0, -.5), "0.5")
        self.assertEqual(loss_label(0, .1), "0.0")

    def test_best_and_recorded_moves_remain_visible_with_few_visits(self):
        hint = self.hint(-1, visits=24)
        self.assertTrue(hint.uncertain)
        self.assertEqual(hint.label, "")
        for hint in [self.hint(-1, visits=1, order=0), self.hint(-1, visits=3, children=["pd"]),
                     self.hint(-1, visits=25)]:
            self.assertFalse(hint.uncertain)
            self.assertEqual(hint.label, "80%")
        self.assertTrue(self.hint(-8, visits=1, order=0).best)
        self.assertFalse(self.hint(0, order=1).best)
