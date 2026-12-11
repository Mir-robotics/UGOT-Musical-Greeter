import unittest
import wave
from pathlib import Path

import robot_audio

ASSETS = Path(__file__).resolve().parents[1] / "assets"


class BundledAudioTests(unittest.TestCase):
    def test_voice_files_are_present(self):
        for name in (
            "voice1_greeting.mp3",
            "voice1_greeting.wav",
            "voice2_show.mp3",
            "voice2_show.wav",
        ):
            with self.subTest(name=name):
                self.assertTrue((ASSETS / name).is_file(), name)

    def test_mp3_assets_are_robot_ready(self):
        for name in ("voice1_greeting.mp3", "voice2_show.mp3"):
            with self.subTest(name=name):
                path = ASSETS / name
                self.assertEqual(robot_audio.mp3_bitrate_kbps(path), 128)
                self.assertGreater(robot_audio.mp3_duration(path), 1.0)

    def test_wav_assets_are_pcm_16_bit(self):
        for name in ("voice1_greeting.wav", "voice2_show.wav"):
            with self.subTest(name=name):
                with wave.open(str(ASSETS / name), "rb") as wav:
                    self.assertEqual(wav.getsampwidth(), 2)
                    self.assertAlmostEqual(
                        wav.getnframes() / wav.getframerate(),
                        {
                            "voice1_greeting.wav": 4.08,
                            "voice2_show.wav": 25.42,
                        }[name],
                        delta=0.1,
                    )


if __name__ == "__main__":
    unittest.main()
