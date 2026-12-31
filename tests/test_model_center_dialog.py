"""Offscreen model center tests; never access real settings, hardware or networks."""

import gzip
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtNetwork, QtTest, QtWidgets

from nightygo.ai_profile import AiProfile
from nightygo.model_center import HardwareProfile, ModelCenterDialog, ModelRecord


class ModelCenterDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.settings = QtCore.QSettings(
            str(self.directory / "settings.ini"), QtCore.QSettings.Format.IniFormat,
        )
        self.settings.setValue("model-center/download-dir", str(self.directory / "models"))
        for mock in (
            patch.object(ModelCenterDialog, "_fetch_catalog"),
            patch.object(ModelCenterDialog, "_refresh_engine_status"),
            patch.object(HardwareProfile, "detect", return_value=HardwareProfile()),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def dialog(self):
        dialog = ModelCenterDialog(self.settings)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_profile_editor_changes_only_when_applied(self):
        dialog = self.dialog()
        changes = QtTest.QSignalSpy(dialog.profileChanged)
        dialog._search_visits.setCurrentIndex(2)
        dialog._search_time.setCurrentIndex(0)
        self.assertEqual(AiProfile.from_settings(self.settings), AiProfile())
        self.assertTrue(dialog._apply_profile())
        self.assertTrue(dialog._apply_profile())
        self.assertEqual(changes.count(), 1)
        self.assertEqual(self.dialog()._current_profile(), AiProfile(512, 5000))

    def test_profile_import_export_and_rejection_are_atomic(self):
        dialog = self.dialog()
        target = self.directory / "profile.json"
        AiProfile(32, 30000).write(target)
        changes = QtTest.QSignalSpy(dialog.profileChanged)
        with patch.object(QtWidgets.QFileDialog, "getOpenFileName", return_value=(str(target), "")):
            dialog._import_profile()
            self.assertEqual(dialog._current_profile(), AiProfile(32, 30000))
            target.write_text("{}", encoding="utf-8")
            dialog._import_profile()
            self.assertEqual(changes.count(), 1)
            self.assertEqual(AiProfile.from_settings(self.settings), AiProfile(32, 30000))
            self.assertEqual(dialog._current_profile(), AiProfile(32, 30000))
            self.assertIn("Unsupported", dialog._profile_status.text())
        with patch.object(QtWidgets.QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            dialog._search_time.setCurrentIndex(1)
            dialog._export_profile()
        self.assertEqual(AiProfile.read(target), AiProfile(32, 15000))
        self.assertEqual(AiProfile.from_settings(self.settings), AiProfile.read(target))
        self.assertEqual(changes.count(), 2)

    def test_activating_a_model_applies_search_settings_before_notify(self):
        dialog = self.dialog()
        activated = []
        dialog.modelSelected.connect(
            lambda path: activated.append((path, AiProfile.from_settings(self.settings)))
        )
        dialog._search_visits.setCurrentIndex(2)
        model = self.directory / "model.bin.gz"
        dialog._use_model(model)
        self.assertEqual(activated, [(str(model), AiProfile(512, 15000))])

    def test_offline_library_discovers_and_deduplicates_models_by_path(self):
        models = self.directory / "models"
        models.mkdir()
        active = models / "kata1-b18c384.bin.gz"
        active.write_bytes(gzip.compress(b"example"))
        (models / "another.bin.gz").write_bytes(gzip.compress(b"another"))
        (models / "invalid.bin.gz").write_bytes(b"html")
        self.settings.setValue("engine_model", str(active))
        dialog = self.dialog()
        self.assertEqual(dialog._models.topLevelItemCount(), 2)
        self.assertEqual(dialog._selected.local_path, active)
        self.assertFalse(dialog._download_only_button.isEnabled())
        dialog._catalog = [ModelRecord("kata1-b18c384", "https://media.katagotraining.org/x.bin.gz")]
        dialog._populate_catalog()
        self.assertEqual(dialog._models.topLevelItemCount(), 2)
        self.assertEqual(dialog._selected.path(models), active)
        self.assertTrue(dialog._download_only_button.isEnabled())
        dialog._search.setText("not found")
        self.assertIsNone(dialog._selected)
        self.assertFalse(dialog._download_button.isEnabled())

    def test_local_model_preserves_external_path_across_reopens(self):
        model = self.directory / "my-model.bin.gz"
        dialog = self.dialog()
        with patch.object(QtWidgets.QFileDialog, "getOpenFileName", return_value=(str(model), "")):
            model.write_bytes(b"invalid")
            dialog._import_model()
            self.assertIsNone(dialog._selected)
            model.write_bytes(gzip.compress(b"example"))
            dialog._import_model()
            self.assertEqual(dialog._selected.local_path, model)
            self.assertFalse(self.settings.contains("engine_model"))
        self.assertEqual(self.dialog()._selected.local_path, model)
        self.settings.setValue("engine_program", str(self.directory / "settings.ini"))
        dialog._download_button.click()
        self.assertEqual(self.settings.value("engine_model"), str(model))

    def start_download(self, dialog, content_length):
        dialog._manager = MagicMock()
        head = dialog._manager.head.return_value
        head.rawHeader.return_value = content_length
        head.error.return_value = QtNetwork.QNetworkReply.NetworkError.NoError
        reply = dialog._manager.get.return_value
        reply.isOpen.return_value = True
        reply.error.return_value = QtNetwork.QNetworkReply.NetworkError.NoError
        reply.readAll.return_value = b""
        dialog._catalog = [ModelRecord("kata1-test", "https://media.katagotraining.org/test.bin.gz")]
        dialog._populate_catalog()
        dialog._begin_download(False)
        return reply

    def test_download_animation_size_fallback_and_atomic_install(self):
        dialog = self.dialog()
        content = gzip.compress(b"test")
        target = self.directory / "models" / "kata1-test.bin.gz"
        reply = self.start_download(dialog, str(len(content)).encode())
        self.assertTrue(dialog._stage_timer.isActive())
        self.assertEqual(dialog._progress.maximum(), 0)
        marker = dialog._stage_labels[0].text()
        dialog._animate_stage()
        self.assertNotEqual(marker, dialog._stage_labels[0].text())
        self.assertFalse(dialog._import_model_button.isEnabled())
        self.assertFalse(dialog._models.isEnabled())
        # A background catalogue refresh cannot change the in-flight target.
        dialog._catalog = [ModelRecord("kata1-other", "https://media.katagotraining.org/other.bin.gz")]
        dialog._populate_catalog()
        self.assertEqual(dialog._selected.name, "kata1-test")
        dialog._probe_finished()
        self.assertTrue(dialog._stage_labels[0].property("complete"))
        reply.readAll.side_effect = [content[:1], content[1:]]
        dialog._write_download_chunk()
        dialog._download_progress(1, -1)
        self.assertEqual(dialog._progress.value(), 100 // len(content))
        self.assertFalse(target.exists())
        dialog._download_finished()
        self.assertEqual(target.read_bytes(), content)
        self.assertEqual(dialog._progress.value(), 100)
        self.assertTrue(all(label.property("complete") for label in dialog._stage_labels))
        self.assertFalse(dialog._stage_timer.isActive())
        self.assertTrue(dialog._models.isEnabled())
        self.assertFalse(dialog._download_only_button.isEnabled())
        self.assertEqual(dialog._selected.local_path, target)

    def test_bad_download_leaves_existing_network_intact(self):
        target = self.directory / "models" / "kata1-test.bin.gz"
        target.parent.mkdir()
        original = gzip.compress(b"good")
        target.write_bytes(original)
        for length, payload in ((b"", b"html"), (b"10000", original)):
            dialog = self.dialog()
            reply = self.start_download(dialog, length)
            dialog._probe_finished()
            reply.readAll.return_value = payload
            dialog._download_finished()
            self.assertEqual(target.read_bytes(), original)
            self.assertFalse(dialog._stage_timer.isActive())
            self.assertFalse(dialog._busy)
            self.assertIsNone(dialog._save_file)

    def test_reject_aborts_download_and_removes_temporary_file(self):
        dialog = self.dialog()
        reply = self.start_download(dialog, b"")
        dialog._probe_finished()
        def abort():
            reply.error.return_value = QtNetwork.QNetworkReply.NetworkError.OperationCanceledError
            dialog._download_finished()
        reply.abort.side_effect = abort
        dialog.reject()
        reply.abort.assert_called_once()
        self.assertFalse(dialog._stage_timer.isActive())
        self.assertFalse(dialog._busy)
        self.assertIsNone(dialog._save_file)
        self.assertFalse(list((self.directory / "models").iterdir()))
