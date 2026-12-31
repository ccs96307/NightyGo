"""Tests for capture feedback thresholds."""

import unittest

from nightygo.audio import StoneCaptureSound


class CaptureSoundThresholdTests(unittest.TestCase):
    def test_mute_clears_pending_and_never_plays_or_reports_cat(self):
        from unittest.mock import patch
        from nightygo.audio import StonePlacementSound
        with patch("nightygo.audio.QSoundEffect") as effect:
            sound = StonePlacementSound()
            sound._pending_play.add("Mimi · Meow")
            sound.set_sound("Off")
            self.assertFalse(sound._pending_play)
            self.assertFalse(sound.uses_cat_voice)
            sound.play()
            effect.return_value.play.assert_not_called()

    def test_group_sizes_select_distinct_capture_patterns(self) -> None:
        self.assertIsNone(StoneCaptureSound.band_for_count(0))
        self.assertEqual(StoneCaptureSound.band_for_count(1), "single")
        self.assertEqual(StoneCaptureSound.band_for_count(2), "small_group")
        self.assertEqual(StoneCaptureSound.band_for_count(3), "small_group")
        self.assertEqual(StoneCaptureSound.band_for_count(4), "group")
        self.assertEqual(StoneCaptureSound.band_for_count(7), "group")
        self.assertEqual(StoneCaptureSound.band_for_count(8), "large_group")
        self.assertEqual(StoneCaptureSound.band_for_count(40), "large_group")


if __name__ == "__main__":
    unittest.main()
