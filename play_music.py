#!/usr/bin/env python3
"""Play real music on the UGOT speaker, or Jingle Bells with the tone engine.

Real audio:
    python play_music.py --upload assets/voice1_greeting.mp3
    python play_music.py --upload assets/voice2_show.wav --name show.mp3

Already uploaded with the official app / robot_audio.py:
    python play_music.py --file "show.mp3"

No file available (last resort, synthesized tones):
    python play_music.py
    python play_music.py --probe                     # hear which notes work
"""

import argparse
import socket
import time

from ugot import ugot

from music import (
    JINGLE_BELLS,
    ensure_audible,
    play_melody,
    play_uploaded_file,
    upload_and_play,
)


def tcp_open(host: str, port: int = 50051, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "ip",
        nargs="?",
        default="192.168.88.1",
        help="robot IP (default 192.168.88.1)",
    )
    parser.add_argument(
        "--file",
        default="",
        help="name of a file already uploaded to the robot",
    )
    parser.add_argument(
        "--upload",
        default="",
        help="local MP3/WAV: convert (if needed), upload, play",
    )
    parser.add_argument(
        "--name",
        default="",
        help="name to use on the robot (default: file name)",
    )
    parser.add_argument(
        "--seconds",
        type=float,
        default=0.0,
        help="stop after N seconds (0 = play to the end)",
    )
    parser.add_argument(
        "--probe",
        action="store_true",
        help="play C4..E6 to find the robot's real tone range",
    )
    args = parser.parse_args()

    if not tcp_open(args.ip):
        print(f"Robot port 50051 is not open on {args.ip}.")
        print("Join the UGOT hotspot and try again.")
        return 1

    got = ugot.UGOT()
    got.initialize(args.ip)
    print("Connected.")

    ensure_audible(got)

    if args.probe:
        notes = [
            "C4", "D4", "E4", "F4", "G4", "A4", "B4",
            "C5", "D5", "E5", "F5", "G5", "A5", "B5",
            "C6", "D6", "E6",
        ]
        print("Probe: listen for which notes are audible.")
        for note in notes:
            print("  ", note)
            try:
                got.play_tone(tone=note, beat=1, wait=True)
            except Exception as exc:  # noqa: BLE001
                print(f"     error: {type(exc).__name__}: {exc}")
            time.sleep(0.15)
        return 0

    try:
        if args.upload:
            print(f"Uploading {args.upload} to the robot speaker...")
            if not upload_and_play(got, args.ip, args.upload, args.name or None):
                print("Upload/play failed.")
                return 2
            print(f"Playing {args.upload} on the robot speaker...")
            if args.seconds > 0:
                time.sleep(args.seconds)
                try:
                    got.stop_audio()
                except Exception:  # noqa: BLE001
                    pass
        elif args.file and play_uploaded_file(got, args.file):
            print(f"Playing uploaded file: {args.file}")
            if args.seconds > 0:
                time.sleep(args.seconds)
                try:
                    got.stop_audio()
                except Exception:  # noqa: BLE001
                    pass
        else:
            print(f"Playing Jingle Bells with {len(JINGLE_BELLS)} built-in tones...")
            if not play_melody(got):
                print("Tone melody could not be played.")
                return 2
        print("Done.")
    finally:
        try:
            got.stop_audio()
        except Exception:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
