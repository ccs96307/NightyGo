"""Check both runnable clients against the locked release and tag contract."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import nightygo
from nightygo.sgf import SgfCollection, parse_sgf, serialize_sgf
from nightygo.sgf_session import SgfGameSession
from scripts import release_version as versions


class VersionTest(unittest.TestCase):
    def test_source_and_cli_match_without_a_display(self):
        version = versions.check(versions.ROOT)
        self.assertEqual(nightygo.__version__, version)
        result = subprocess.run(
            [sys.executable, "-m", "nightygo", "--version"],
            cwd=versions.ROOT, text=True, capture_output=True, check=True, timeout=15,
        )
        self.assertEqual(result.stdout.strip(), f"NightyGo {version}")

    def test_stamp_only_new_games(self):
        session = SgfGameSession.new_game()
        self.assertIn(f"AP[NightyGo:{nightygo.__version__}]", serialize_sgf(SgfCollection([session.root])))
        collection = parse_sgf("(;GM[1]FF[4]AP[Other:1.2]SZ[9];B[aa])")
        SgfGameSession(collection.games[0], start_at_end=True)
        self.assertIn("AP[Other:1.2]", serialize_sgf(collection))

    def test_tag_validation_precedes_writes(self):
        self.assertEqual(versions.version_from_tag("v12.34.56"), "12.34.56")
        with tempfile.TemporaryDirectory() as directory:
            for wrong in ("", "main", "1.0.0", "v01.2.3", "v1.2", "v1.2.3-rc1",
                          "v1.2.65536", "v2.3.4\n", "v1.2.3;exit 0"):
                with self.subTest(tag=wrong), self.assertRaises(ValueError):
                    versions.sync(Path(directory), wrong)
            self.assertFalse(list(Path(directory).iterdir()))

    def test_prepare_next_release_detect_drift_and_repeat(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for client in ("web", "nightygo"):
                (root / client).mkdir()
            for filename in ("pyproject.toml", "uv.lock"):
                shutil.copy(versions.ROOT / filename, root)
            old = versions.project_version(root)
            tag = "v1.23.45" if old != "1.23.45" else "v1.23.46"

            # No network or external tools in the unit suite.
            def change_version(command, cwd, check):
                self.assertEqual(command, ["uv", "version", "--no-sync", tag[1:]])
                self.assertEqual(cwd, root)
                self.assertTrue(check)
                for name in ("pyproject.toml", "uv.lock"):
                    path = root / name
                    data = path.read_text(encoding="utf-8")
                    path.write_text(data.replace(f'version = "{old}"', f'version = "{tag[1:]}"', 1), encoding="utf-8")

            with patch.object(versions.subprocess, "run", side_effect=change_version) as run:
                self.assertEqual(versions.sync(root, tag), tag[1:])
                self.assertEqual(versions.sync(root, tag), tag[1:])
                run.assert_called_once()
            with self.assertRaisesRegex(ValueError, "Tag"):
                versions.check(root, "v" + old)
            for file in ("nightygo/_version.py", "web/version.js", "uv.lock"):
                path = root / file
                saved = path.read_bytes()
                path.write_bytes(saved.replace(tag[1:].encode(), b"42.0.0"))
                with self.subTest(file=file), self.assertRaisesRegex(ValueError, file):
                    versions.check(root)
                path.write_bytes(saved)
