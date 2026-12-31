"""Portable NightyGo AI profiles: strict web-compatible JSON and local settings."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PySide6 import QtCore

from nightygo.ai_profile import AiProfile, PROFILE_KEY


class AiProfileTests(unittest.TestCase):
    def test_web_defaults_and_all_preset_round_trips(self):
        self.assertEqual(json.loads(AiProfile().to_json()), {
            "format": "nightygo-ai-profile", "version": 1,
            "searchVisits": 128, "maxSearchTimeMs": 15000,
        })
        for visits in (32, 128, 512):
            for time in (5000, 15000, 30000):
                profile = AiProfile(visits, time)
                self.assertEqual(AiProfile.from_json(profile.to_json()), profile)

    def test_no_injection_of_executable_paths_and_no_coercion(self):
        data = json.loads(AiProfile().to_json())
        data["engine_program"] = "/tmp/other"
        self.assertNotIn("engine_program", AiProfile.from_json(json.dumps(data)).to_json())
        for overrides in (
            {"format": "invalid"}, {"version": 2}, {"version": True},
            {"searchVisits": "32"}, {"searchVisits": 64}, {"searchVisits": [32]},
            {"maxSearchTimeMs": 5}, {"maxSearchTimeMs": None},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                AiProfile.from_json(json.dumps(data | overrides))
        for text in ("", "[]", "null", "32", "{}", '{"x":NaN}'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                AiProfile.from_json(text)

    def test_settings_persist_valid_profile_fallback_on_corruption(self):
        with TemporaryDirectory() as folder:
            ini = str(Path(folder) / "settings.ini")
            settings = QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat)
            self.assertEqual(AiProfile.from_settings(settings), AiProfile())
            profile = AiProfile(512, 30000)
            profile.save(settings)
            reopened = QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat)
            self.assertEqual(AiProfile.from_settings(reopened), profile)
            reopened.setValue(PROFILE_KEY, "invalid")
            self.assertEqual(AiProfile.from_settings(reopened), AiProfile())

    def test_file_round_trip_and_invalid_file(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "nightygo-ai-profile.json"
            profile = AiProfile(32, 5000)
            profile.write(path)
            self.assertEqual(AiProfile.read(path), profile)
            with self.assertRaises(OSError):
                profile.write(Path(folder))
            for raw in (b"\xff", b"[" * 1000, b"a" * 65537):
                path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    AiProfile.read(path)
