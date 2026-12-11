import http.server
import json
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import robot_audio


def make_wav(path: Path, seconds: float = 0.5, rate: int = 44100) -> Path:
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"\x00\x00" * int(rate * seconds))
    return path


class UploadHandler(http.server.BaseHTTPRequestHandler):
    seen = {}
    reply = {"code": 0, "msg": "success."}

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        type(self).seen = {
            "path": self.path,
            "ctype": self.headers.get("Content-Type", ""),
            "body": body,
        }
        payload = json.dumps(type(self).reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args):
        pass


class RobotAudioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.wav = make_wav(self.dir / "voice.wav")

        UploadHandler.seen = {}
        UploadHandler.reply = {"code": 0, "msg": "success."}
        self.server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), UploadHandler
        )
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.thread.start()
        self.patches = [
            patch.object(robot_audio, "HTTP_PORT", self.port),
            patch.object(robot_audio, "AUDIO_ROUTE", "/ucode/audio"),
        ]
        for patcher in self.patches:
            patcher.start()

    def tearDown(self):
        for patcher in self.patches:
            patcher.stop()
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def test_wav_is_converted_to_128kbps_mp3(self):
        mp3 = robot_audio.prepare_mp3_128(self.wav, self.dir)
        self.assertEqual(mp3.suffix, ".mp3")
        self.assertEqual(robot_audio.mp3_bitrate_kbps(mp3), 128)
        self.assertAlmostEqual(robot_audio.mp3_duration(mp3), 0.5, delta=0.2)

    def test_remote_name_is_safe_and_drops_conversion_suffix(self):
        self.assertEqual(
            robot_audio._safe_remote_name("Jingle Bells.mp3"), "Jingle_Bells.mp3"
        )
        self.assertEqual(
            robot_audio._safe_remote_name("voice 1.128k.mp3"), "voice_1.mp3"
        )
        self.assertEqual(
            robot_audio._safe_remote_name("../../../etc/passwd"), "passwd.mp3"
        )

    def test_upload_posts_file_field_and_returns_name(self):
        name = robot_audio.upload_audio("127.0.0.1", self.wav, "hello.mp3")
        self.assertEqual(name, "hello.mp3")
        seen = UploadHandler.seen
        self.assertEqual(seen["path"], "/ucode/audio")
        self.assertIn("multipart/form-data", seen["ctype"])
        self.assertIn(b'name="file"', seen["body"])
        self.assertIn(b'filename="hello.mp3"', seen["body"])
        self.assertIn(b"\xff\xfb", seen["body"])

    def test_upload_error_is_reported(self):
        UploadHandler.reply = {
            "code": 500,
            "msg": "Default user log in error.",
        }
        with self.assertRaises(RuntimeError):
            robot_audio.upload_audio("127.0.0.1", self.wav, "hello.mp3")


class FakeAudioClient:
    def __init__(self):
        self.played = []

    def playAudioFile(self, name, audio_type):  # noqa: N802
        self.played.append((name, audio_type))
        return type("Reply", (), {"code": 0, "msg": ""})()


class FakeGot:
    def __init__(self):
        self.AUDIO = FakeAudioClient()
        self.stopped = 0

    def stop_audio(self):
        self.stopped += 1


class RobotAudioPlaybackTests(unittest.TestCase):
    def test_play_file_uploads_then_plays_and_times_out(self):
        got = FakeGot()
        backend = robot_audio.RobotAudio(got, "127.0.0.1")
        with patch.object(
            robot_audio, "prepare_mp3_128", return_value=Path("x.mp3")
        ), patch.object(
            robot_audio, "ensure_uploaded", return_value="x.mp3"
        ), patch.object(
            robot_audio, "mp3_duration", return_value=0.25
        ):
            self.assertTrue(backend.play_file(Path("x.wav")))
        self.assertEqual(got.AUDIO.played, [("x.mp3", 0)])
        self.assertTrue(backend.is_playing())
        backend.stop()
        self.assertFalse(backend.is_playing())
        self.assertEqual(got.stopped, 1)


if __name__ == "__main__":
    unittest.main()
