"""Budget the built-in engine config without rewriting user presets."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nightygo import model_center


class SearchLimitTest(unittest.TestCase):
    def test_cpu_and_ram_bounds(self):
        self.assertEqual(model_center.search_limits(1, 16), (1, 2))
        self.assertEqual(model_center.search_limits(32, 2), (2, 2))
        self.assertEqual(model_center.search_limits(32, 7), (4, 4))
        self.assertEqual(model_center.search_limits(32, 16), (8, 8))
        self.assertEqual(model_center.search_limits(6, 0), (3, 3))

    def test_tunes_only_unmodified_managed_config_without_spawning(self):
        with tempfile.TemporaryDirectory() as work:
            config = Path(work) / "gtp_example.cfg"
            with patch.object(model_center, "managed_gtp_config", return_value=config), \
                    patch("subprocess.run", side_effect=AssertionError):
                self.assertEqual(model_center.ensure_gtp_config(), config)
                self.assertIn("nnMaxBatchSize=", model_center.automatic_search_options(config))
                other = config.with_suffix(".custom")
                other.write_bytes(config.read_bytes())
                self.assertEqual(model_center.automatic_search_options(other), "")
                config.write_text("numSearchThreads = 3")
                self.assertEqual(model_center.automatic_search_options(config), "")
