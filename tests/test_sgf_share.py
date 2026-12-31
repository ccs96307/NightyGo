"""Offline checks; no OS mail handler is invoked."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import PropertyMock, patch
from urllib.parse import parse_qs, urlsplit

from PySide6 import QtCore

from nightygo.library import GameLibrary
from nightygo.sgf import parse_sgf, read_sgf, serialize_sgf
from nightygo.share import draft_url


class ShareTests(TestCase):
    def test_mail_round_trip(self):
        games = parse_sgf("(;C[圍棋 & # 100%+];B[ab])(;SZ[9])")
        url = draft_url("clay+test@example.com", games, "NightyGo 棋譜")
        params = parse_qs(urlsplit(bytes(url.toEncoded()).decode()).query)
        self.assertEqual(params["body"], [serialize_sgf(games)])
        self.assertEqual(params["subject"], ["NightyGo 棋譜"])
        for addr in ("a@b?bcc=other", "a@b\r\nbcc:test", "bad", "a@b,c@d"):
            with self.assertRaises(ValueError):
                draft_url(addr, games, "")
        games.games[0].properties["C"] = ["x"*7100]
        with self.assertRaises(ValueError):
            draft_url("a@b.com", games, "")

    def test_snapshot_deduplicates_without_deleting_original(self):
        with TemporaryDirectory() as folder, patch.object(
                GameLibrary, "archive_folder", new_callable=PropertyMock, return_value=Path(folder)):
            settings = QtCore.QSettings(folder + "/games.ini", QtCore.QSettings.Format.IniFormat)
            library = GameLibrary(settings)
            games = parse_sgf("(;PB[Black];B[ab])(;SZ[9])")
            path = library.archive(games)
            library.set_tags(path, ["study"])
            self.assertEqual(path, library.archive(games))
            self.assertEqual(len(read_sgf(path).games), 2)
            self.assertEqual(library.search("study"), [str(path)])
            library.forget(path)
            self.assertFalse(library.recent_paths)
            self.assertTrue(path.exists())
