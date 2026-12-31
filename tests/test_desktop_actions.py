"""Exercise desktop actions without launching windows, audio or GPU workers."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, PropertyMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6 import QtCore, QtWidgets

from nightygo.ai_profile import AiProfile
from nightygo.engine import AnalysisMove, AnalysisRoot, GtpEngine
from nightygo.model import BLACK, WHITE
from nightygo.ui.main_window import MainWindow


class DesktopActions(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        settings = QtCore.QSettings(str(self.folder / "test.ini"), QtCore.QSettings.Format.IniFormat)
        AiProfile(32, 5000).save(settings)
        with (patch.object(QtCore, "QSettings", return_value=settings),
              patch.object(MainWindow, "_offer_recovery"),
              patch("nightygo.audio.QSoundEffect")):
            self.window = w = MainWindow()
        w._recovery_path = self.folder / "recovery.sgf"
        self.addCleanup(w.deleteLater)
        self.addCleanup(w._recovery_timer.stop)
        w._play_move_sounds = Mock()
        self.engine = e = w._engine
        e.sync_position = Mock(return_value=3)
        e.start_analysis = Mock(side_effect=lambda *a, **kw: e._set_status(GtpEngine.ANALYZING) or 4)
        e.stop_analysis = Mock()
        e.request_search = Mock(return_value=5)
        e._set_status(GtpEngine.READY)

    def test_one_move_pauses_stream_and_resumes_on_the_next_player(self):
        w, e = self.window, self.engine
        w._start_analysis_button.click()
        w._ai_move_button.click()
        self.assertFalse(w._analysis_requested)
        e.stop_analysis.assert_called_once()
        e.request_search.assert_not_called()
        e._set_status(GtpEngine.READY)
        e.request_search.assert_called_once_with("B", max_visits=32, max_time=5)
        e.responseReceived.emit(99, "kata-search B", "D4")
        self.assertEqual(w._controller.moveCount, 0)
        e.responseReceived.emit(5, "kata-search B", "Q16")
        self.assertEqual(w.game.board[3][15], BLACK)
        self.assertEqual(w.game.to_play, WHITE)
        self.assertTrue(w._analysis_requested)
        e.start_analysis.assert_called_with("W", interval_ms=150)
        self.assertTrue(w._engine_progress.isHidden())

    def test_pass_and_failed_search_do_not_lock_buttons(self):
        w, e = self.window, self.engine
        w._play_ai_move()
        e.responseReceived.emit(5, "kata-search B", "pass")
        self.assertEqual(w._controller.moveCount, 1)
        self.assertEqual(w.game.to_play, WHITE)
        w._play_ai_move()
        e.positionFailed.emit("rejected")
        self.assertTrue(w._ai_move_button.isEnabled())
        self.assertTrue(w._review_button.isEnabled())
        self.assertEqual(w._controller.moveCount, 1)

    def test_old_answer_discarded_on_komi_change_navigation_or_stop(self):
        w, e = self.window, self.engine
        for action in (lambda: w._controller.set_game_info({"KM": "7.5"}),
                       w._controller.new_game, w._stop_engine_analysis):
            w._play_ai_move()
            w._play_ai_move()
            action()
            e.responseReceived.emit(5, "kata-search B", "Q4")
            self.assertEqual(w._controller.moveCount, 0)
            self.assertTrue(w._ai_move_button.isEnabled())
            self.assertFalse(w._analysis_requested)
        self.assertEqual(e.request_search.call_count, 3)

    def test_preload_never_auto_plays_or_analyzes(self):
        w, e = self.window, self.engine
        e._set_status(GtpEngine.STOPPED)
        e.start = Mock(side_effect=lambda config: e._set_status(GtpEngine.STARTING))
        w.preload_saved_engine()
        e.start.assert_not_called()
        for key in ("engine_program", "engine_model", "engine_config"):
            w._settings.setValue(key, __file__)
        w._settings.setValue("ai/preload", False)
        w.preload_saved_engine()
        e.start.assert_not_called()
        w._settings.setValue("ai/preload", True)
        with patch("nightygo.ui.main_window.prepare_gtp_engine", return_value=Path(__file__)):
            w.preload_saved_engine()
        e.start.assert_called_once()
        e._set_status(GtpEngine.READY)
        e.ready.emit("KataGo", "test")
        e.start_analysis.assert_not_called()
        e.request_search.assert_not_called()
        self.assertTrue(w._engine_progress.isHidden())

    def test_reuse_preloaded_engine_until_settings_or_file_changes(self):
        w, e = self.window, self.engine
        model = self.folder / "model.bin.gz"
        model.write_bytes(b"model")
        w._settings.setValue("engine_model", str(model))
        for key in ("engine_program", "engine_config"):
            w._settings.setValue(key, __file__)
        e._set_status(GtpEngine.STOPPED)
        e.start = Mock(side_effect=lambda config: e._set_status(GtpEngine.STARTING))
        e.stop = Mock()
        with (patch("nightygo.ui.main_window.prepare_gtp_engine", return_value=Path(__file__)),
              patch.object(GtpEngine, "is_running", new_callable=PropertyMock, return_value=True)):
            w.preload_saved_engine()
            w._model_selected(str(model))  # Startup still in progress.
            e.start_analysis.assert_not_called()
            e._set_status(GtpEngine.READY)
            w._model_selected(str(model))
            w._model_selected(str(model))  # Already analyzing.
            e.stop.assert_not_called()
            e.start.assert_called_once()
            e.start_analysis.assert_called_once()
            w._settings.setValue("engine_arguments", "gtp -quiet")
            w._model_selected(str(model))
            e.stop.assert_called_once()
            w._settings.setValue("engine_arguments", "gtp")
            model.write_bytes(b"replacement model")
            w._model_selected(str(model))
            self.assertEqual(e.stop.call_count, 2)

    def test_language_switch_keeps_entered_search_and_translates_layout_actions(self):
        w = self.window
        w._library_search.setText("Black")
        for code in ("ja", "zh_CN", "ko", "zh_TW", "en"):
            w._set_language(code)
            self.assertEqual(w._library_search.text(), "Black")
            if code != "en":
                for name in ("Play layout", "Review layout", "Study layout",
                             "Visual preset", "High contrast", "Performance"):
                    self.assertNotEqual(w._t(name), name)

    def test_area_lead_and_game_tree_counts(self):
        w = self.window
        w._set_language("en")
        w._territory_toggle.setChecked(True)
        self.assertIn("White leads by 6.5 pts", w._score_summary.text())
        w._controller.set_game_info({"KM": "0"})
        self.assertIn("Even score", w._score_summary.text())
        w._controller.play_at(1, 1)
        w._controller.first()
        w._controller.play_at(3, 3)
        self.assertEqual(w._tree_counts.text(), "Nodes: 3 · Variations: 1")
        w._territory_toggle.setChecked(False)
        self.assertTrue(w._score_summary.isHidden())

    def test_persistent_marker_toggles_and_cancels_on_navigation(self):
        w = self.window
        w._select_markup_tool("circle")
        for expected in (["dd"], []):
            w._board._activate_point((3, 3))
            self.assertEqual(w._controller.current_node.values("CR"), expected)
            self.assertEqual(w._controller.moveCount, 0)
        w._select_markup_tool("arrow")
        w._board._activate_point((3, 4))
        w._board._activate_point((4, 5))
        self.assertEqual(w._controller.current_node.values("AR"), ["de:ef"])
        w._controller.pass_turn()
        self.assertFalse(w._board._markup_mode)
        w._board._activate_point((2, 3))
        self.assertEqual(w._controller.moveCount, 2)

    def test_preferences_preview_cancel_commit_and_safe_size_change(self):
        w = self.window
        original = w._ui_theme
        result = QtWidgets.QDialog.DialogCode

        def choose(dialog):
            combos = dialog.findChildren(QtWidgets.QComboBox)
            themes = next(c for c in combos if c.findData("High contrast") >= 0)
            themes.setCurrentIndex(themes.findData("Mimi Mode"))
            self.assertEqual(w._ui_theme, "Mimi Mode")
            self.assertFalse(w._settings.contains("ui_theme"))
            dialog.findChild(QtWidgets.QComboBox, "boardSize").setCurrentText("9")
            self.assertEqual(w.game.size, 19)
            return response

        with patch.object(QtWidgets.QDialog, "exec", choose):
            response = result.Rejected
            w._open_settings()
            self.assertEqual(w._ui_theme, original)
            self.assertFalse(w._settings.contains("board_size"))
            w._controller.play_at(4, 4)
            response = result.Accepted
            with patch.object(w, "_confirm_discard_changes", return_value=False):
                w._open_settings()
            self.assertEqual(w._controller.moveCount, 1)
            self.assertEqual(w._ui_theme, original)
            with patch.object(w, "_confirm_discard_changes", return_value=True):
                w._open_settings()
            self.assertEqual(w._settings.value("ui_theme"), "Mimi Mode")
            self.assertEqual(w.game.size, 9)

    def test_top_eight_metrics_white_perspective_preview_and_language_changes(self):
        w = self.window
        w._controller.pass_turn()
        w._start_analysis_button.click()
        moves = tuple(AnalysisMove(
            f"{x}4", 42+i, .634, 1.2-i, (f"{x}4", "C6"), i
        ) for i, x in enumerate("ABCDEFGHJ"))
        w._analysis_updated(tuple(reversed(moves)))
        w._root_info_updated(AnalysisRoot(500, .712, 1.6))
        self.assertIn("71.2%", w._analysis_summary.text())
        self.assertIn("+1.6", w._analysis_summary.text())
        self.assertEqual(w._candidate_list.count(), 8)
        self.assertEqual(w._callout.text(), "A4 · 63.4%")
        self.assertIn("0.4", w._candidate_list.item(0).text())
        self.assertEqual(w._board._analysis_points[0].fill, "#1e9600")
        self.assertEqual(w._board._analysis_points[1].fill, "#abe62e")
        w._controller.set_current_comment("still here")
        self.assertEqual(w._candidate_list.count(), 8)
        w._preview_candidate("B4")
        w._step_preview(1)
        self.assertEqual(w._pv.step, 2)
        w._analysis_updated(moves[2:])
        self.assertEqual(w._callout.text(), "B4 · 63.4%")
        w._set_language("zh_TW")
        self.assertIn("白方勝率", w._analysis_summary.text())
        self.assertIn("損失", w._candidate_list.item(0).text())
        self.assertEqual(w._controller.moveCount, 1)
        w._play_selected_candidate()
        self.assertEqual(w.game.board[15][1], WHITE)
        self.assertEqual(w._controller.moveCount, 2)
        self.assertIsNone(w._pv)
        self.assertTrue(w._callout.isHidden())

    def test_ownership_same_absolute_color_on_either_turn(self):
        w = self.window
        w._analysis_requested = True
        w._show_ownership.setChecked(True)
        w._ownership_updated((.8,)*361)
        self.assertAlmostEqual(w._board._ownership[0], -.8)
        w._controller.pass_turn()
        w._ownership_updated((-.8,)*361)
        self.assertAlmostEqual(w._board._ownership[0], -.8)
        w._show_ownership.setChecked(False)
        self.assertEqual(w._board._ownership, ())
