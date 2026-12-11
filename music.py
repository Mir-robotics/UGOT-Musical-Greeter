#!/usr/bin/env python3
"""Music, tones and volume helpers for the UGOT musical greeter.

Why real MP3 playback needs an upload
-------------------------------------
``got.play_sound_upload("file.mp3")`` only plays a file that is already in the
robot's *upload* audio area.  The Python SDK has play/record controls but no
method that sends file bytes, so a file in this repository changes nothing
until it is uploaded.

:mod:`robot_audio` performs the upload through the robot's own web service
(port 7000, ``POST /ucode/audio``), the same path the official app uses.  The
robot audio service accepts **MP3 at 128 kbps**, so WAV files and other MP3
bitrates are converted first.  The built-in tone engine is only a last-resort
fallback.

Public helpers
--------------
- ``play_melody(got, ...)``          play the built-in Jingle Bells melody.
- ``play_uploaded_file(got, name)``  play a file already on the robot.
- ``upload_and_play(got, ip, path)`` upload a real MP3/WAV, then play it.
- ``start_music(got, ...)``          play in a background thread.
- ``stop_music(got, event)``         stop the thread and the robot audio.
"""

from __future__ import annotations

import threading
import time

# Beat codes accepted by got.play_tone(): 0 = 1/8, 1 = 1/4, 2 = 1/2,
# 3 = 1 beat, 4 = 2 beats.
BEAT_SECONDS = {0: 0.18, 1: 0.36, 2: 0.72, 3: 1.44, 4: 2.88}

# Robot tone range, from the SDK documentation.
TONE_LOW = "C5"
TONE_HIGH = "C6"

_NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def _note_index(note: str) -> int:
    """Return a MIDI-style index for a note such as ``E4`` or ``C#6``."""
    name = note[:-1].upper()
    octave = int(note[-1])
    return _NOTE_NAMES.index(name) + 12 * (octave + 1)


def _note_from_index(index: int) -> str:
    name = _NOTE_NAMES[index % 12]
    octave = index // 12 - 1
    return f"{name}{octave}"


def fit_to_tone_range(notes, low: str = TONE_LOW, high: str = TONE_HIGH):
    """Shift notes by octaves until every note is inside the robot range."""
    low_index = _note_index(low)
    high_index = _note_index(high)
    fitted = []
    for note, beat in notes:
        index = _note_index(note)
        while index < low_index:
            index += 12
        while index > high_index:
            index -= 12
        fitted.append((_note_from_index(index), beat))
    return fitted


# Jingle Bells chorus, written in the usual key (E4..F5).  E4/G4 are below the
# robot's C5 limit, so fit_to_tone_range() raises those two notes by an
# octave; the result stays recognisable and uses only C5..C6.
JINGLE_BELLS_RAW = [
    # Jingle bells, jingle bells, jingle all the way
    ("E4", 1), ("E4", 1), ("E4", 2),
    ("E4", 1), ("E4", 1), ("E4", 2),
    ("E4", 1), ("G4", 1), ("C5", 1), ("D5", 1), ("E5", 4),
    # Oh what fun it is to ride in a one-horse open sleigh
    ("F5", 1), ("F5", 1), ("F5", 1), ("F5", 1),
    ("F5", 1), ("E5", 1), ("E5", 1), ("E5", 1),
    ("E5", 1), ("D5", 1), ("D5", 1), ("E5", 1),
    ("D5", 1), ("G4", 2),
    # Second verse / repeat
    ("E4", 1), ("E4", 1), ("E4", 2),
    ("E4", 1), ("E4", 1), ("E4", 2),
    ("E4", 1), ("G4", 1), ("C5", 1), ("D5", 1), ("E5", 4),
    ("F5", 1), ("F5", 1), ("F5", 1), ("F5", 1),
    ("F5", 1), ("E5", 1), ("E5", 1), ("E5", 1),
    ("E5", 1), ("D5", 1), ("D5", 1), ("E5", 1),
    ("D5", 1), ("G4", 2),
]

JINGLE_BELLS = fit_to_tone_range(JINGLE_BELLS_RAW)


def ensure_audible(got, minimum: int = 60, target: int = 80):
    """Unmute the robot and raise the volume when it is too low.

    The SDK exposes ``get_volume()``/``set_volume()`` but no public unmute
    method, so the mute RPC is called directly when the robot reports muted.
    Returns ``(volume, muted)`` from the first read, or ``None`` on error.
    """
    try:
        volume, muted = got.get_volume()
    except Exception as exc:  # noqa: BLE001
        print(f"music: volume read failed: {type(exc).__name__}: {exc}")
        return None

    print(f"music: volume={volume}, muted={muted}")
    if muted:
        try:
            from ugot.grpc_pb import device_pb2

            got.DEVICE.client.muteVolume(
                device_pb2.MuteVolumeRequest(mute=False)
            )
            print("music: speaker unmuted")
        except Exception as exc:  # noqa: BLE001
            print(f"music: unmute failed: {type(exc).__name__}: {exc}")

    if muted or volume < minimum:
        try:
            got.set_volume(target)
            print(f"music: volume set to {target}")
        except Exception as exc:  # noqa: BLE001
            print(f"music: volume set failed: {type(exc).__name__}: {exc}")
    return volume, muted


def list_uploaded_files(got):
    """Return the names of files in the robot's uploaded-audio area."""
    from ugot.grpc_pb import audio_pb2

    response = got.AUDIO.client.getAudioFileList(
        audio_pb2.AudioFileListRequest(audio_type=0)
    )
    return [item.file for item in response.files]


def play_uploaded_file(got, filename: str) -> bool:
    """Try an audio file already uploaded to the robot.

    Returns True only when the robot accepts the play request.  A missing or
    unsupported file normally returns a non-zero ``code`` and the caller can
    fall back to the tone melody.
    """
    if not filename:
        return False
    try:
        # Audio type 0 = uploaded file, 1 = recorded file, 2 = built-in.
        response = got.AUDIO.playAudioFile(filename, 0)
    except Exception as exc:  # noqa: BLE001
        print(f"music: upload playback failed: {type(exc).__name__}: {exc}")
        return False

    code = getattr(response, "code", 0)
    if code:
        message = getattr(response, "msg", "")
        print(f"music: robot rejected '{filename}' (code {code} {message}); using tones")
        try:
            print("music: uploaded files on robot:", list_uploaded_files(got))
        except Exception:  # noqa: BLE001
            pass
        return False
    return True


def upload_and_play(got, ip: str, local_path, name: str = "") -> bool:
    """Upload a real MP3/WAV to the robot and play it on its speaker."""
    from robot_audio import ensure_uploaded, play

    try:
        remote = ensure_uploaded(got, ip, local_path, name or None)
    except Exception as exc:  # noqa: BLE001
        print(
            f"music: upload failed for {local_path}: "
            f"{type(exc).__name__}: {exc}"
        )
        return False
    return play(got, remote)


def play_melody(got, notes=None, stop_event=None) -> bool:
    """Play a note sequence.  Returns False if stopped or on a robot error."""
    sequence = JINGLE_BELLS if notes is None else notes
    for note, beat in sequence:
        if stop_event is not None and stop_event.is_set():
            return False
        started = time.monotonic()
        try:
            got.play_tone(tone=note, beat=beat, wait=True)
        except Exception as exc:  # noqa: BLE001
            print(f"music: tone error: {type(exc).__name__}: {exc}")
            return False

        # Normally wait=True blocks for the note.  If a firmware returns
        # immediately, keep the rhythm instead of firing all notes at once.
        remaining = BEAT_SECONDS.get(beat, 0) - (time.monotonic() - started)
        if remaining > 0:
            if stop_event is not None:
                if stop_event.wait(remaining):
                    return False
            else:
                time.sleep(remaining)
    return True


def start_music(
    got,
    uploaded_file: str = "",
    delay: float = 0.0,
    stop_event=None,
    local_file: str = "",
    ip: str = "192.168.88.1",
):
    """Start music in a daemon thread and return ``(stop_event, thread)``.

    ``local_file`` (a real MP3/WAV) is uploaded to the robot and played on its
    speaker; ``uploaded_file`` is a name already on the robot.  If neither can
    be played, the built-in Jingle Bells melody is used.  ``delay`` lets a TTS
    greeting finish before the music starts.
    """
    stop_event = stop_event or threading.Event()

    def worker():
        if delay > 0 and stop_event.wait(delay):
            return
        if stop_event.is_set():
            return
        if local_file and upload_and_play(got, ip, local_file):
            return
        if play_uploaded_file(got, uploaded_file):
            return
        play_melody(got, stop_event=stop_event)

    thread = threading.Thread(target=worker, name="ugot-music", daemon=True)
    thread.start()
    return stop_event, thread


def stop_music(got, stop_event=None):
    """Stop the music thread and any audio currently playing on the robot."""
    if stop_event is not None:
        stop_event.set()
    try:
        got.stop_audio()
    except Exception:  # noqa: BLE001
        pass
