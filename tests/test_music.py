import threading
import unittest
from unittest.mock import patch

import music


class FakeGot:
    def __init__(self):
        self.notes = []

    def play_tone(self, tone, beat, wait=True):
        self.notes.append((tone, beat))

    def stop_audio(self):
        pass


class MusicTests(unittest.TestCase):
    def test_jingle_bells_fits_robot_tone_range(self):
        low = music._note_index(music.TONE_LOW)
        high = music._note_index(music.TONE_HIGH)
        for note, _beat in music.JINGLE_BELLS:
            index = music._note_index(note)
            self.assertGreaterEqual(index, low, note)
            self.assertLessEqual(index, high, note)

    def test_fit_raises_low_notes_and_drops_high_notes(self):
        fitted = music.fit_to_tone_range([("E4", 1), ("C7", 1)])
        self.assertEqual(fitted, [("E5", 1), ("C6", 1)])

    @patch("music.time.sleep", return_value=None)
    def test_melody_plays_every_note(self, _sleep):
        got = FakeGot()
        self.assertTrue(music.play_melody(got))
        self.assertEqual(got.notes, music.JINGLE_BELLS)

    def test_melody_stops_before_first_note(self):
        got = FakeGot()
        stop = threading.Event()
        stop.set()
        self.assertFalse(music.play_melody(got, stop_event=stop))
        self.assertEqual(got.notes, [])

    def test_upload_without_name_is_skipped(self):
        self.assertFalse(music.play_uploaded_file(FakeGot(), ""))


if __name__ == "__main__":
    unittest.main()
