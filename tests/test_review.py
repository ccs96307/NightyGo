"""Offscreen coverage for the desktop full-game review and its GTP handshake."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6 import QtCore, QtTest, QtWidgets

from nightygo.ai_profile import AiProfile
from nightygo.engine import AnalysisRoot, GtpEngine
from nightygo.model import BLACK, WHITE
from nightygo.review import GameReview
from nightygo.review_cache import ReviewCache
from nightygo.sgf import parse_sgf
from nightygo.sgf_session import SgfGameSession
from nightygo.ui.analysis_graph import AnalysisGraph
from nightygo.ui.main_window import MainWindow


def session(sgf):
    return SgfGameSession(parse_sgf(sgf).games[0])


class ReviewLineTests(unittest.TestCase):
    def test_review_follows_selected_variation_then_first_continuation(self):
        game = session("(;SZ[9];B[aa](;W[bb])(;C[alt];W[](;B[cc])(;B[dd])))")
        game.next()
        game.next(1)
        review = GameReview(game)
        game.previous()
        frames = []
        while frame := review.advance():
            frames.append(frame)
            review.record(0.8)
        self.assertEqual([f.move for f in frames], [0, 1, 2, 3])
        self.assertEqual([f.to_play for f in frames], [BLACK, WHITE, BLACK, WHITE])
        self.assertIsNone(frames[2].replay.moves[-1].point)
        self.assertEqual(frames[3].node.values("B"), ["cc"])
        self.assertEqual([round(p.white_winrate, 2) for p in review.points], [0.2, 0.8, 0.2, 0.8])
        self.assertEqual(game.current_node.values("B"), ["aa"])
        self.assertTrue(review.is_valid(game.root))
        game.current_node.children.pop()
        self.assertFalse(review.is_valid(game.root))

    def test_setup_edits_rebase_without_extra_moves_or_fake_swings(self):
        game = session("(;SZ[9]HA[2]AB[aa][bb];PL[B];B[cc];C[x];AE[aa]PL[W];W[dd])")
        review = GameReview(game)
        for value in (0.2, 0.2, 0.78, 0.31, 0.68):
            self.assertIsNotNone(review.advance())
            review.record(value)
        self.assertIsNone(review.advance())
        self.assertEqual(review.total, 5)
        self.assertEqual([p.move for p in review.points], [0, 1, 2])
        self.assertAlmostEqual(review.points[-1].swing, 0.01)
        self.assertFalse(review.highlights)
        game.root.properties["KM"] = ["5.5"]
        self.assertFalse(review.is_valid(game.root))

    def test_threshold_and_eight_largest_changes_in_either_direction(self):
        review = GameReview(session("(;SZ[9]" + "".join(f";B[{c}a];W[{c}b]" for c in "abcdef") + ")"))
        for white in (0.50, 0.62, 0.7, 0.5, 0.8, 0.4, 0.9, 0.3, 1, 0.2, 0.01, 0.38, 0.59):
            frame = review.advance()
            review.record(white if frame.to_play == WHITE else 1 - white)
        self.assertEqual([p.move for p in review.highlights], [9, 8, 7, 6, 5, 11, 4, 12])


class ReviewCacheTests(unittest.TestCase):
    def run_line(self, cache, sgf, *, model="model-a", profile="32", rates=None):
        review = GameReview(session(sgf))
        review.use_cache(cache, (model,), profile)
        while review.advance():
            review.record(next(rates) if rates else 0.6)
        return review

    def test_persistent_checkpoints_preserve_pass_setup_and_zero_rate(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "cache.json"
            sgf = "(;SZ[9]HA[2]AB[aa][bb];PL[B];B[];AE[aa]PL[W];W[dd])"
            cache = ReviewCache(path)
            cold = self.run_line(cache, sgf, rates=iter([0.2, 0, 0.78, 0.31, 0.68]))
            cache.flush()
            self.assertNotIn("model-a", path.read_text())
            annotated = sgf.replace(";B[]", ";C[change];B[]TR[ee]")
            warm = self.run_line(ReviewCache(path), annotated)
            self.assertEqual(warm.reused, cold.total)
            self.assertEqual([(p.white_winrate, p.swing) for p in cold.points],
                             [(p.white_winrate, p.swing) for p in warm.points])
            self.assertEqual(warm.points[-1].node.values("W"), ["dd"])
            for changed in (sgf.replace("AE[aa]", "AE[bb]"), sgf.replace("PL[W]", "PL[B]")):
                self.assertEqual(self.run_line(cache, changed).reused, 3)

    def test_only_common_prefix_reused_on_branch_and_settings_invalidate_all(self):
        cache = ReviewCache()
        sgf = "(;SZ[9]RU[Japanese]KM[6.5];B[aa];W[bb];B[cc])"
        cold = self.run_line(cache, sgf)
        self.assertEqual(cold.reused, 0)
        self.assertEqual(self.run_line(cache, sgf.replace("B[cc]", "B[dd]")).reused, 3)
        self.assertEqual(self.run_line(cache, sgf.replace("W[bb]", "W[]")).reused, 2)
        self.assertEqual(self.run_line(cache, sgf).reused, 4)
        self.assertEqual(self.run_line(cache, sgf, model="model-b").reused, 0)
        self.assertEqual(self.run_line(cache, sgf, profile="128").reused, 0)
        for source, target in (("9", "13"), ("6.5", "7.5"), ("Japanese", "Chinese"),
                               ("SZ[9]", "SZ[9]HA[2]")):
            self.assertEqual(self.run_line(cache, sgf.replace(source, target)).reused, 0)

    def test_bounded_and_corrupt_cache_does_not_affect_review(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "cache.json"
            path.write_text("not JSON")
            cache = ReviewCache(path, limit=2)
            sgf = "(;SZ[9];B[aa];W[bb])"
            self.assertEqual(self.run_line(cache, sgf).reused, 0)
            cache.flush()
            self.assertLessEqual(len(ReviewCache(path)._rates), 2)
            self.assertEqual(self.run_line(ReviewCache(path), sgf).reused, 2)
            broken = ReviewCache(path / "unwritable")
            self.run_line(broken, sgf)
            broken.flush()
            self.assertEqual(self.run_line(broken, sgf).reused, 3)


class ReviewUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        settings = QtCore.QSettings(str(folder / "test.ini"), QtCore.QSettings.Format.IniFormat)
        settings.setValue("engine_program", "fake-engine")
        AiProfile(32, 5000).save(settings)
        with (patch.object(QtCore, "QSettings", return_value=settings),
              patch.object(MainWindow, "_offer_recovery"),
              patch("nightygo.ui.main_window.StoneCaptureSound"),
              patch("nightygo.ui.main_window.StonePlacementSound") as placement):
            placement.available_sounds.return_value = ("test",)
            self.window = MainWindow()
        window = self.window
        window._recovery_path = folder / "recovery.sgf"
        self.addCleanup(window.deleteLater)
        path = folder / "test.sgf"
        path.write_text("(;SZ[9];B[aa](;W[bb])(;C[alt];W[cc];B[dd]))", encoding="utf-8")
        self.assertTrue(window._controller.load_sgf(path))
        self.alt = window._controller.root.children[0].children[1].children[0]
        window._controller.navigate_to(self.alt)
        engine = self.engine = window._engine
        engine.sync_position = Mock(side_effect=iter(range(10, 30)))
        engine.start_analysis = Mock(side_effect=lambda *a, **kw: engine._set_status(GtpEngine.ANALYZING) or 99)
        engine.stop_analysis = Mock()
        engine.request_search = Mock(side_effect=iter(range(90, 110)))
        engine._set_status(GtpEngine.READY)

    def start_sample(self, command_id):
        self.engine.responseReceived.emit(command_id, "play", "")
        self.app.processEvents()
        self.assertEqual(self.window._review_search_command, 90 + command_id - 10)
        self.assertEqual(self.engine.request_search.call_args.kwargs,
                         dict(max_visits=32, max_time=5.0, include_analysis=True))

    def finish_sample(self, winrate, visits=32):
        self.engine.rootInfoUpdated.emit(AnalysisRoot(visits, winrate))
        self.engine.responseReceived.emit(500, "unrelated", "")
        self.assertIsNotNone(self.window._review.frame)
        self.engine.responseReceived.emit(self.window._review_search_command, "kata-search_analyze B", "play A1")

    def test_profile_budget_matching_reply_and_navigation(self):
        window = self.window
        window._start_game_review()
        for i, wr in enumerate((0.7, 0.32, 0.20, 0.82)):
            self.start_sample(10 + i)
            self.engine.rootInfoUpdated.emit(AnalysisRoot(31, 0.5))
            self.assertEqual(window._review.completed, i)
            self.finish_sample(wr)
            self.assertEqual(window._review.completed, i + 1)
        self.assertFalse(window._reviewing)
        self.assertFalse(window.isVisible())
        self.assertEqual(window._review_slider.maximum(), 3)
        self.assertEqual(window._review_findings.count(), 1)
        window._review_slider.setValue(0)
        self.assertIs(window._controller.current_node, window._controller.root)
        self.assertIn("30.0%", window._review_rate.text())
        window._review_findings.itemClicked.emit(window._review_findings.item(0))
        self.assertIs(window._controller.current_node, self.alt)
        self.assertIn("80.0%", window._review_rate.text())
        window._analysis_graph.move_selected.emit(3)
        self.assertIs(window._controller.current_node, self.alt.children[0])
        self.assertEqual(window._review_slider.value(), 3)

    def test_time_limited_search_then_cancel_keeps_only_completed_positions(self):
        window = self.window
        window._start_game_review()
        self.start_sample(10)
        self.finish_sample(0.73, visits=8)
        self.start_sample(11)
        self.finish_sample(0.93)
        self.start_sample(12)
        self.engine.rootInfoUpdated.emit(AnalysisRoot(7, 0.3))
        window._review_stop_button.click()
        self.assertFalse(window._review_button.isEnabled())
        window._start_game_review()
        self.assertEqual(self.engine.sync_position.call_count, 3)
        self.finish_sample(0.8)
        self.assertTrue(window._review_button.isEnabled())
        self.assertEqual(window._review.completed, 2)
        self.assertEqual(window._review_slider.maximum(), 1)
        window._review_slider.setValue(1)
        self.assertEqual(window._controller.current_node.values("B"), ["aa"])
        window._controller.new_game(9)
        self.assertIsNone(window._review)
        self.assertTrue(window._review_slider.isHidden())

    def test_cancel_then_resume_skips_only_committed_samples(self):
        window = self.window
        window._loaded_engine_key = (("engine", "model-a", 1234, 5678), "gtp")
        window._start_game_review()
        self.start_sample(10)
        self.finish_sample(0.7)
        self.start_sample(11)
        self.finish_sample(0.32)
        self.start_sample(12)
        window._stop_game_review()
        self.finish_sample(0.99)  # late reply must never enter the checkpoint
        window._review_cache = None  # simulate a fresh process
        window._start_game_review()
        self.assertEqual(window._review.reused, 2)
        self.assertEqual(window._review.frame.move, 2)
        self.assertEqual(window._review_slider.maximum(), 1)
        self.start_sample(13)
        self.finish_sample(0.20)
        self.start_sample(14)
        self.finish_sample(0.82)
        self.assertEqual(window._review.points[2].white_winrate, 0.8)
        window._start_game_review()
        self.assertFalse(window._reviewing)
        self.assertEqual(window._review.reused, 4)
        self.assertEqual(self.engine.sync_position.call_count, 5)
        self.assertEqual(self.engine.request_search.call_count, 5)
        window._loaded_engine_key = (("engine", "model-b", 1234, 5678), "gtp")
        window._start_game_review()
        self.assertEqual(window._review.frame.move, 0)
        window._stop_game_review()

    def test_new_search_budget_hides_old_graph_and_skips_no_positions(self):
        window = self.window
        window._start_game_review()
        self.start_sample(10)
        self.finish_sample(0.8)
        window._stop_game_review()
        self.assertFalse(window._review_slider.isHidden())
        AiProfile(128, 5000).save(window._settings)
        window._refresh_profile_summary()
        self.assertTrue(window._review_slider.isHidden())
        window._start_game_review()
        self.assertEqual(window._review.frame.move, 0)
        window._stop_game_review()

    def test_cancel_ignores_stale_sync_callback_and_analysis_resumes(self):
        window = self.window
        self.engine._set_status(GtpEngine.ANALYZING)
        window._analysis_requested = True
        window._start_game_review()
        self.assertTrue(window._review_requested)
        self.engine._set_status(GtpEngine.READY)
        self.engine.responseReceived.emit(10, "play", "")
        window._stop_game_review()
        self.app.processEvents()
        self.assertTrue(window._analysis_requested)
        self.engine.request_search.assert_not_called()
        self.assertEqual(self.engine.start_analysis.call_count, 1)

    def test_empty_sample_does_not_fabricate_results(self):
        self.window._start_game_review()
        self.start_sample(10)
        self.engine.responseReceived.emit(90, "kata-search_analyze B", "play pass")
        self.assertFalse(self.window._reviewing)
        self.assertFalse(self.window._review.points)
        self.assertTrue(self.window._review_button.isEnabled())

    def test_native_search_failure_releases_pending_review(self):
        window = self.window
        window._start_game_review()
        self.start_sample(10)
        window._stop_game_review()
        self.engine.positionFailed.emit("test rejection")
        self.assertFalse(window._reviewing)
        self.assertIsNone(window._review_search_command)
        self.assertTrue(window._review_button.isEnabled())

    def test_switch_game_during_pending_sample_discards_old_result(self):
        window = self.window
        window._start_game_review()
        self.start_sample(10)
        window._controller.new_game(9)
        self.engine.rootInfoUpdated.emit(AnalysisRoot(32, 0.99))
        self.engine.responseReceived.emit(90, "kata-search_analyze B", "play pass")
        self.assertIsNone(window._review)
        self.assertFalse(window._reviewing)
        self.assertTrue(window._review_slider.isHidden())

    def test_single_point_graph_never_requests_an_unreviewed_move(self):
        graph = AnalysisGraph()
        graph.resize(400, 160)
        graph.set_points([(0, 0.7)])
        selected = []
        graph.move_selected.connect(selected.append)
        QtTest.QTest.mouseClick(graph, QtCore.Qt.MouseButton.LeftButton, pos=QtCore.QPoint(380, 75))
        self.assertEqual(selected, [0])
