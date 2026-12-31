"""Check long-game data and soak gates without launching Qt or a browser."""

import unittest

from nightygo.sgf import read_sgf
from nightygo.sgf_session import SgfGameSession
from scripts import stress_analysis as stress


def cycles(count):
    return [
        dict(ply=320 - i % 2, elapsed_s=(i + 1) * 15, first_ms=100 + i, stop_ms=10,
             start_visits=5, end_visits=19, rss_mib=64 + i)
        for i in range(count)
    ]


class AnalysisStressTest(unittest.TestCase):
    def test_fixture_has_real_placements_captures_and_replay(self):
        root = read_sgf(stress.FIXTURE).games[0]
        session = SgfGameSession(root, start_at_end=True)
        self.assertEqual(len(session.game.moves), 320)
        self.assertTrue(all(move.point is not None for move in session.game.moves))
        self.assertEqual(sum(session.game.captures.values()), 15)
        position = session.game.board
        self.assertEqual(len(session.previous().moves), 319)
        self.assertEqual(session.next().board, position)

    def test_short_run_has_no_extrapolated_trend(self):
        summary = stress.summarize(cycles(9))
        self.assertEqual(summary["cycles"], 9)
        self.assertNotIn("rss_mib", summary)
        self.assertNotIn("rss_mib_per_min", summary)

    def test_pair_matched_medians_ignore_cold_and_incomplete_pairs(self):
        samples = cycles(11)
        samples[0]["rss_mib"] = 1024
        samples[-1]["rss_mib"] = 512
        summary = stress.summarize(samples)
        self.assertEqual(summary["sampled_peak_mib"], 1024)
        self.assertEqual(summary["rss_mib"], {"early": 67.5, "late": 71.5, "delta": 4})
        self.assertEqual(summary["rss_mib_per_min"], 4)
        self.assertEqual(summary["first_ms"]["delta"], 4)
        self.assertEqual(summary["stop_ms"]["delta"], 0)

    def test_stop_budget_always_checked_and_regressions_require_enough_cycles(self):
        limits = dict(max_stop_ms=9, max_growth_mib=3, max_first_growth_ms=3)
        self.assertEqual(len(stress.budget_failures(stress.summarize(cycles(2)), limits)), 1)
        self.assertEqual(len(stress.budget_failures(stress.summarize(cycles(10)), limits)), 3)
        limits.update(max_stop_ms=10, max_growth_mib=4, max_first_growth_ms=4)
        self.assertFalse(stress.budget_failures(stress.summarize(cycles(10)), limits))

    def test_stale_or_invalid_samples_fail(self):
        for key, value in (("ply", 320), ("end_visits", 5), ("rss_mib", float("nan")),
                           ("first_ms", -1), ("elapsed_s", 15)):
            with self.subTest(key=key):
                samples = cycles(2)
                samples[1][key] = value
                with self.assertRaises(ValueError):
                    stress.summarize(samples)
        with self.assertRaises(ValueError):
            stress.summarize([])


if __name__ == "__main__":
    unittest.main()
