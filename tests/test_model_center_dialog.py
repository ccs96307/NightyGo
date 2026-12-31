"""Offscreen model center tests; never access real settings, hardware or networks."""

import gzip
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtTest, QtWidgets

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
