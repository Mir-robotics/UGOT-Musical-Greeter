#!/usr/bin/env python3
"""Play real MP3 music and voices through the UGOT's own speaker.

How it works
------------
The robot runs a small Flask web service (``ftserver``) on port 7000.  Besides
``/vision/picture`` it exposes the same audio-upload route the official UGOT
app and uCode use:

    POST http://<robot>:7000/ucode/audio      (multipart/form-data, field "file")

The server saves the file to ``/userdata/ucode/audio/<name>`` and registers it
with the robot audio service (gRPC ``insertAudioFile``, type 0 = uploaded).
After that the normal Python SDK call works:

    got.play_sound_upload("<name>")           # or got.AUDIO.playAudioFile(name, 0)

The audio service only accepts **MP3 at 128 kbps**.  A WAV is encoded with
``lameenc``; an MP3 at another bitrate is decoded with ``miniaudio`` and
re-encoded.  Both wheels are pure downloads (no ffmpeg needed).

Public helpers
--------------
- ``prepare_mp3_128(path)``      convert anything playable to 128 kbps MP3.
- ``upload_audio(ip, path)``     POST the file to the robot, return its name.
- ``ensure_uploaded(got, ip, p)`` upload once, skip when already on the robot.
- ``play(got, name)``            play an uploaded file, check the reply code.
- ``list_uploaded(got)``         names the robot currently has.
- ``RobotAudio``                 small helper used by ``musical_greeter.py``.

Command line
------------
    python robot_audio.py 192.168.88.1 --list
    python robot_audio.py 192.168.88.1 --upload assets/voice1_greeting.mp3 --play
    python robot_audio.py --upload assets/voice2_show.wav --name show.mp3 --play
"""

from __future__ import annotations

import argparse
import re
import sys
import time
import wave
from pathlib import Path

# Windows consoles often use cp1251/cp1252; keep prints from crashing.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

DEFAULT_IP = "192.168.88.1"
HTTP_PORT = 7000
AUDIO_ROUTE = "/ucode/audio"
LIST_ROUTE = "/ucode/audio/list"

# Layer III bitrate tables from the MPEG audio specification.
_BITRATES_V1_L3 = (
    0, 32, 40, 48, 56, 64, 80, 96, 112, 128,
    160, 192, 224, 256, 320,
)
_BITRATES_V2_L3 = (
    0, 8, 16, 24, 32, 40, 48, 56, 64, 80,
    96, 112, 128, 144, 160,
)
_SAMPLE_RATES = {
    3: (44100, 48000, 32000),   # MPEG 1
    2: (22050, 24000, 16000),   # MPEG 2
    0: (11025, 12000, 8000),    # MPEG 2.5
}


def _log(message: str) -> None:
    print(f"robot-audio: {message}")


# ---------------------------------------------------------------------------
# MP3 inspection
# ---------------------------------------------------------------------------
def _mp3_header(data: bytes, offset: int):
    """Return (bitrate_kbps, sample_rate, channels, frame_len, samples) or None."""
    if offset + 4 > len(data):
        return None
    b1, b2, b3 = data[offset + 1], data[offset + 2], data[offset + 3]
    if data[offset] != 0xFF or (b1 & 0xE0) != 0xE0:
        return None
    version = (b1 >> 3) & 0x03
    layer = (b1 >> 1) & 0x03
    if version == 1 or layer != 1:          # only Layer III
        return None
    bitrate_index = (b2 >> 4) & 0x0F
    sample_index = (b2 >> 2) & 0x03
    if bitrate_index in (0, 15) or sample_index == 3:
        return None
    table = _BITRATES_V1_L3 if version == 3 else _BITRATES_V2_L3
    bitrate = table[bitrate_index]
    if not bitrate:
        return None
    sample_rate = _SAMPLE_RATES[version][sample_index]
    padding = (b2 >> 1) & 0x01
    channels = 1 if ((b3 >> 6) & 0x03) == 3 else 2
    if version == 3:
        frame_len = (144000 * bitrate) // sample_rate + padding
        samples = 1152
    else:
        frame_len = (72000 * bitrate) // sample_rate + padding
        samples = 576
    return bitrate, sample_rate, channels, frame_len, samples


def _skip_id3(data: bytes) -> int:
    if data[:3] != b"ID3" or len(data) < 10:
        return 0
    size = (
        ((data[6] & 0x7F) << 21)
        | ((data[7] & 0x7F) << 14)
        | ((data[8] & 0x7F) << 7)
        | (data[9] & 0x7F)
    )
    return 10 + size


def mp3_bitrate_kbps(path: Path):
    """Bitrate of the first MPEG Layer III frame, or None."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    start = _skip_id3(data)
    for offset in range(start, min(len(data) - 4, start + 65536)):
        header = _mp3_header(data, offset)
        if header:
            return header[0]
    return None


def is_mp3_128(path: Path) -> bool:
    return Path(path).suffix.lower() == ".mp3" and mp3_bitrate_kbps(path) == 128


def mp3_duration(path: Path) -> float:
    """Approximate duration by walking the frames (CBR or VBR)."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return 0.0
    offset = _skip_id3(data)
    total = 0.0
    frames = 0
    while offset + 4 <= len(data) and frames < 200000:
        header = _mp3_header(data, offset)
        if not header:
            offset += 1
            continue
        _, sample_rate, _, frame_len, samples = header
        if frame_len <= 0:
            break
        total += samples / float(sample_rate)
        offset += frame_len
        frames += 1
    return total


# ---------------------------------------------------------------------------
# Conversion to 128 kbps MP3
# ---------------------------------------------------------------------------
def _decode_pcm(path: Path):
    """Return (raw signed-16 PCM bytes, sample_rate, channels)."""
    path = Path(path)
    if path.suffix.lower() == ".wav":
        with wave.open(str(path), "rb") as wav:
            if wav.getsampwidth() != 2:
                raise ValueError(
                    f"{path.name}: only 16-bit WAV is supported "
                    f"(got {8 * wav.getsampwidth()}-bit)"
                )
            return (
                wav.readframes(wav.getnframes()),
                wav.getframerate(),
                wav.getnchannels(),
            )
    import miniaudio

    decoded = miniaudio.decode_file(
        str(path), output_format=miniaudio.SampleFormat.SIGNED16
    )
    return decoded.samples.tobytes(), decoded.sample_rate, decoded.nchannels


def encode_mp3_128(src: Path, dst: Path) -> Path:
    """Decode ``src`` and write a 128 kbps CBR MP3 to ``dst``."""
    try:
        import lameenc
    except ImportError as exc:
        raise RuntimeError(
            "lameenc is required for audio conversion: "
            "python -m pip install lameenc"
        ) from exc

    pcm, rate, channels = _decode_pcm(src)
    encoder = lameenc.Encoder()
    encoder.set_bit_rate(128)
    encoder.set_in_sample_rate(rate)
    encoder.set_channels(channels)
    encoder.set_quality(2)
    data = encoder.encode(pcm)
    data += encoder.flush()
    Path(dst).write_bytes(data)
    return Path(dst)


def prepare_mp3_128(src: Path, cache_dir: Path | None = None) -> Path:
    """Return a local MP3 at 128 kbps for ``src`` (converting when needed)."""
    src = Path(src).resolve()
    if not src.is_file():
        raise FileNotFoundError(src)
    if is_mp3_128(src):
        return src

    cache_dir = Path(cache_dir or src.parent)
    cache_dir.mkdir(parents=True, exist_ok=True)
    dst = cache_dir / f"{src.stem}.128k.mp3"
    if (
        dst.is_file()
        and dst.stat().st_mtime >= src.stat().st_mtime
        and is_mp3_128(dst)
    ):
        return dst

    _log(f"converting {src.name} -> {dst.name} (MP3 128 kbps)")
    encode_mp3_128(src, dst)
    if not is_mp3_128(dst):
        raise RuntimeError(f"conversion did not produce a 128 kbps MP3: {dst}")
    return dst


# ---------------------------------------------------------------------------
# Upload / list / play
# ---------------------------------------------------------------------------
def _safe_remote_name(name: str) -> str:
    stem = Path(name).stem
    if stem.lower().endswith(".128k"):       # drop our conversion suffix
        stem = stem[:-5]
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._") or "audio"
    return f"{stem}.mp3"


def upload_audio(
    ip: str,
    local_path: Path,
    remote_name: str | None = None,
    timeout: float = 60.0,
) -> str:
    """Upload one MP3 to the robot; return the name the robot stores.

    The file is converted to 128 kbps MP3 first (the robot audio service
    rejects anything else).  Raises RuntimeError when the server refuses it.
    """
    import requests

    local = prepare_mp3_128(local_path)
    name = _safe_remote_name(remote_name or local.name)
    payload = local.read_bytes()
    if len(payload) > 5 * 1024 * 1024:
        _log(f"warning: {len(payload)} bytes is above the 5 MB guide")
    url = f"http://{ip}:{HTTP_PORT}{AUDIO_ROUTE}"
    _log(f"uploading {local.name} ({len(payload)} bytes) as '{name}'")
    session = requests.Session()
    session.trust_env = False          # never route 192.168.x.x via a proxy
    response = session.post(
        url,
        files={"file": (name, payload, "audio/mpeg")},
        headers={"User-Agent": "FTServer"},
        timeout=timeout,
    )
    if response.status_code != 200:
        raise RuntimeError(
            f"upload failed: HTTP {response.status_code}: {response.text[:200]}"
        )
    try:
        result = response.json()
    except ValueError:
        raise RuntimeError(f"upload returned non-JSON: {response.text[:200]}")
    if result.get("code") != 0:
        raise RuntimeError(
            f"robot rejected the upload: {result.get('code')} "
            f"{result.get('msg', '')}"
        )
    _log(f"upload accepted: {name}")
    return name


def list_uploaded(got) -> list[str]:
    """Names of the files in the robot's upload area (audio type 0)."""
    from ugot.grpc_pb import audio_pb2

    response = got.AUDIO.client.getAudioFileList(
        audio_pb2.AudioFileListRequest(audio_type=0)
    )
    return [item.file for item in response.files]


def play(got, name: str) -> bool:
    """Play an uploaded file and return True only if the robot accepts it."""
    try:
        response = got.AUDIO.playAudioFile(name, 0)
    except Exception as exc:  # noqa: BLE001
        _log(f"play RPC failed for '{name}': {type(exc).__name__}: {exc}")
        return False
    code = getattr(response, "code", 0)
    if code:
        message = getattr(response, "msg", "")
        _log(f"robot refused '{name}' (code {code} {message})")
        return False
    return True


def ensure_uploaded(
    got,
    ip: str,
    local_path: Path,
    remote_name: str | None = None,
    force: bool = False,
) -> str:
    """Upload ``local_path`` unless a file with the same name already exists."""
    local = prepare_mp3_128(local_path)
    name = _safe_remote_name(remote_name or local.name)
    if not force:
        try:
            existing = list_uploaded(got)
        except Exception as exc:  # noqa: BLE001
            _log(f"could not list uploaded files: {type(exc).__name__}: {exc}")
            existing = []
        if name in existing or any(Path(item).name == name for item in existing):
            _log(f"'{name}' is already on the robot")
            return name
    name = upload_audio(ip, local, name)
    try:
        listed = list_uploaded(got)
        if not any(Path(item).name == name for item in listed):
            _log(
                f"warning: '{name}' did not appear in getAudioFileList; "
                "the robot may have rejected its MP3 format"
            )
    except Exception:  # noqa: BLE001
        pass
    return name


# ---------------------------------------------------------------------------
# Helper used by the greeter
# ---------------------------------------------------------------------------
class RobotAudio:
    """Upload local audio on demand and play it on the robot speaker."""

    def __init__(self, got, ip: str = DEFAULT_IP, cache_dir: Path | None = None):
        self.got = got
        self.ip = ip
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self._names: dict[Path, str] = {}
        self._durations: dict[Path, float] = {}
        self.current: str | None = None
        self.playing_until = 0.0

    def ensure(self, path: Path, force: bool = False) -> str:
        path = Path(path).resolve()
        if not force and path in self._names:
            return self._names[path]
        local = prepare_mp3_128(path, self.cache_dir)
        name = ensure_uploaded(self.got, self.ip, local, force=force)
        self._names[path] = name
        self._durations[path] = mp3_duration(local)
        return name

    def play_file(self, path: Path) -> bool:
        try:
            name = self.ensure(path)
        except Exception as exc:  # noqa: BLE001
            _log(
                f"cannot upload {Path(path).name}: "
                f"{type(exc).__name__}: {exc}"
            )
            return False
        if not play(self.got, name):
            return False
        self.current = name
        resolved = Path(path).resolve()
        self.playing_until = time.time() + self._durations.get(resolved, 0.0)
        return True

    def is_playing(self) -> bool:
        return time.time() < self.playing_until

    def stop(self) -> None:
        self.current = None
        self.playing_until = 0.0
        try:
            self.got.stop_audio()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _connect(ip: str):
    from ugot import ugot

    got = ugot.UGOT()
    got.initialize(ip)
    return got


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Upload real MP3/WAV audio to the UGOT and play it."
    )
    parser.add_argument("ip", nargs="?", default=DEFAULT_IP)
    parser.add_argument(
        "--list", action="store_true", help="list the files already uploaded"
    )
    parser.add_argument(
        "--upload",
        metavar="FILE",
        default="",
        help="local MP3/WAV to convert (if needed) and upload",
    )
    parser.add_argument(
        "--name",
        default="",
        help="name to use on the robot (default: file name)",
    )
    parser.add_argument(
        "--play", action="store_true", help="play the uploaded file"
    )
    parser.add_argument(
        "--seconds",
        type=float,
        default=0.0,
        help="stop playback after N seconds (0 = let it end)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="upload even when the name already exists",
    )
    args = parser.parse_args()

    try:
        got = _connect(args.ip)
    except Exception as exc:  # noqa: BLE001
        print(f"Could not connect to {args.ip}: {type(exc).__name__}: {exc}")
        return 1

    try:
        if args.list:
            names = list_uploaded(got)
            print("Uploaded files on the robot:")
            for name in names:
                print("  ", name)
            if not names:
                print("   (none)")

        if args.upload:
            name = ensure_uploaded(
                got,
                args.ip,
                Path(args.upload),
                args.name or None,
                force=args.force,
            )
            print(f"Ready on robot: {name}")
            if args.play:
                if not play(got, name):
                    return 2
                duration = mp3_duration(prepare_mp3_128(Path(args.upload)))
                seconds = args.seconds or duration
                print(f"Playing {name} ({seconds:.1f} s) ...")
                time.sleep(max(0.0, seconds))
                got.stop_audio()
    finally:
        try:
            got.AUDIO.stopPlayAudio()
        except Exception:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
