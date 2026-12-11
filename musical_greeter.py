#!/usr/bin/env python3
"""Musical greeter for the UBTECH UGOT robot.

Every time a person is seen (as many times as needed, in one run):

1. Voice 1 (about 4 s) plays twice back-to-back while the robot drives one
   continuous, non-stop circle and rotates.
2. A short pause.
3. Voice 2 (about 25 s) plays while the robot "talks": the gripper opens and
   closes like a mouth, the arm gestures, and the wheels do small dance moves.
4. At the end of the show the wheels turn a quarter circle counter-clockwise.
5. The robot is immediately ready to detect the next visitor.

The bundled voices live in ``assets/``.  They are uploaded once to the robot
and played through the robot's own speaker using :mod:`robot_audio`.  If the
robot audio path is unavailable, playback falls back to the computer.

Usage
-----
    python musical_greeter.py                # default robot IP
    python musical_greeter.py 192.168.88.1
    python musical_greeter.py --once         # greet one person, then exit

Stop with Ctrl+C.  Wheels stop, audio stops, and the gripper closes.
"""

from __future__ import annotations

import argparse
import ctypes
import random
import socket
import sys
import time
import wave
from pathlib import Path

from ugot import ugot
from ugot.grpc_pb import vision_pb2

import robot_audio
from detection import MIN_BOX_HEIGHT, any_person

# ---------------------------------------------------------------------------
# Paths and robot connection
# ---------------------------------------------------------------------------
DEFAULT_IP = "192.168.88.1"
HERE = Path(__file__).resolve().parent
ASSETS_DIR = HERE / "assets"
CACHE_DIR = HERE / ".cache"

GREEN = "FF00FF00"
MAGENTA = "FFFF00FF"
CW, CCW = 3, 2          # same direction codes as the UGOT SDK

# ---------------------------------------------------------------------------
# Voice files (file name without extension; .mp3 is tried before .wav)
# ---------------------------------------------------------------------------
VOICE1_STEM = "voice1_greeting"
VOICE2_STEM = "voice2_show"
VOICE1_REPEATS = 2
VOICE1_SECONDS = 4.08     # only used as a timer if a voice file cannot be played
VOICE2_SECONDS = 25.42    # (same)
PART_GAP = 0.5            # pause between voice 1 and voice 2 (s)

# ---------------------------------------------------------------------------
# Detection / re-trigger settings
# ---------------------------------------------------------------------------
HITS_NEEDED = 3           # consecutive detections before greeting
POLL = 0.15
# "immediate"  : as soon as the show ends, the next detected person (even the
#                one still standing there) starts a new show
# "after_leave": nobody in view for GONE_NEEDED seconds is needed first
RETRIGGER = "immediate"
GONE_NEEDED = 1.0

GREETING_SHOWN = "WELCOME TO MKB"   # robot screen text (Latin letters)

# ---------------------------------------------------------------------------
# Part 1: continuous circle while rotating (voice 1)
# ---------------------------------------------------------------------------
CIRCLE_SPEED = 18         # translation speed
CIRCLE_TURNS = 2          # full rotations during voice 1; a whole number means
                          # the robot ends exactly where it started
# The real rotation is slower than the commanded turn_speed.  If the robot does
# fewer than CIRCLE_TURNS turns, raise this scale; if it does more, lower it.
CIRCLE_TURN_SCALE = 1.15
CIRCLE_TURN_SPEED = None  # None = computed from CIRCLE_TURNS, voice length and
                          # the scale.  A number (e.g. 120) is used as is.
CIRCLE_DIRECTION = CCW
CIRCLE_REFRESH = 1.0      # re-send the same drive command this often (s), no stop

# ---------------------------------------------------------------------------
# Part 2: talking performance (voice 2)
# ---------------------------------------------------------------------------
USE_CLAMP_FLAP = True         # gripper opens/closes like a mouth
USE_ARM_GESTURES = True       # arm moves while "talking"
USE_WHEEL_MOVES = True        # small wheel dance moves

PERF_SPEED = 0.65             # 1.0 = previous speed, lower = slower
FLAP_MIN, FLAP_MAX = 0.3, 0.6 # seconds between gripper toggles
BREATH_CHANCE = 0.12          # chance of a longer pause with the mouth closed

# ---------------------------------------------------------------------------
# Final wheel move: quarter circle counter-clockwise at the end of the show
# ---------------------------------------------------------------------------
FINAL_TURN_DEG = 90
FINAL_TURN_DIRECTION = CCW
FINAL_TURN_EXTRA_WAIT = 0.4   # settle time after the turn (s)

# Rest pose the arm returns to after every show.  Joint 1 = 0 faces the front
# of the robot (same direction as during the talking performance).
ARM_REST = {1: 0, 2: 10, 3: 0}
MOVE_ARM_TO_REST_AT_START = True
ARM_UP = {1: 0, 2: -20, 3: -30}   # raised "speaking" pose
GESTURE_J1 = (-25, 25)
GESTURE_J2 = (-25, -20, -15, -10)
GESTURE_J3 = (-55, -5)


def _scaled(value: float) -> int:
    return max(5, int(round(value * PERF_SPEED)))


TURN_SPEED = _scaled(70)
GESTURE_MS = int(800 / PERF_SPEED)


# ---------------------------------------------------------------------------
# Connection / screen helpers
# ---------------------------------------------------------------------------
def tcp_open(host: str, port: int = 50051, timeout: float = 2.0) -> bool:
    """Return True when the robot's gRPC port accepts a TCP connection."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def text(got, message: str, color: str = GREEN) -> None:
    try:
        got.DEVICE.print_text(message[:38], color)
    except Exception:
        pass


def lights(got, red: int, green: int, blue: int) -> None:
    try:
        got.show_light_rgb([0, 1, 2, 3], red, green, blue)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Audio from the computer (Windows MCI; falls back to pygame if installed)
# ---------------------------------------------------------------------------
def _mci(command: str, quiet: bool = False) -> tuple[bool, str]:
    """Send a Windows MCI command.  Returns ``(ok, returned_text)``."""
    buffer = ctypes.create_unicode_buffer(256)
    error = ctypes.windll.winmm.mciSendStringW(command, buffer, 255, 0)
    if error and not quiet:
        error_buffer = ctypes.create_unicode_buffer(256)
        ctypes.windll.winmm.mciGetErrorStringW(error, error_buffer, 255)
        print(f"AUDIO: MCI error for '{command}': {error_buffer.value}")
    return error == 0, buffer.value


def find_voice(stem: str | Path) -> list[Path]:
    """Return candidate files for a voice, best first.

    ``stem`` may be a bare name (``"voice1_greeting"``) or a path.  Bare names
    are searched in ``assets/`` first and then in the repository root.  A
    robot-ready ``.mp3`` is preferred over ``.wav``; the WAV is still used to
    build the seamless voice-1 repeat.
    """
    stem_text = str(stem)
    path = Path(stem_text)

    if path.suffix.lower() in (".mp3", ".wav"):
        candidates = [path] if path.is_absolute() else [HERE / path, ASSETS_DIR / path.name]
        found = [candidate for candidate in candidates if candidate.is_file()]
        if found:
            return found
        return []

    found = []
    for directory in (ASSETS_DIR, HERE):
        for extension in (".mp3", ".wav"):
            candidate = directory / f"{stem_text}{extension}"
            if candidate.is_file():
                found.append(candidate)

    if found:
        return found

    # Last resort: allow an exported file with a suffix such as ".128k".
    for directory in (ASSETS_DIR, HERE):
        for candidate in sorted(directory.glob(f"{stem_text}*")):
            if candidate.suffix.lower() in (".mp3", ".wav"):
                found.append(candidate)
    return found


def build_voice1_joined() -> tuple[Path | None, float]:
    """Join voice 1 with itself into one WAV so the repeats are seamless.

    Returns ``(joined_file, total_seconds)``.  ``joined_file`` is ``None`` when
    no plain PCM WAV is available; in that case the repeats are played one
    after the other.
    """
    fallback_total = VOICE1_SECONDS * VOICE1_REPEATS
    source = next(
        (path for path in find_voice(VOICE1_STEM) if path.suffix.lower() == ".wav"),
        None,
    )
    if source is None:
        return None, fallback_total

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    output = CACHE_DIR / f"{Path(str(VOICE1_STEM)).stem}_x{VOICE1_REPEATS}.wav"
    try:
        with wave.open(str(source), "rb") as wav:
            params = wav.getparams()
            frames = wav.readframes(wav.getnframes())
            seconds = wav.getnframes() / float(wav.getframerate())
        print(f"voice 1 length: {seconds:.2f} s")
        if not (output.exists() and output.stat().st_mtime >= source.stat().st_mtime):
            with wave.open(str(output), "wb") as joined:
                joined.setparams(params)
                for _ in range(VOICE1_REPEATS):
                    joined.writeframes(frames)
        return output, seconds * VOICE1_REPEATS
    except Exception as exc:  # noqa: BLE001
        print(
            f"could not join voice 1 ({type(exc).__name__}: {exc}); "
            "will play the repeats one after the other"
        )
        return None, fallback_total


class Audio:
    """Play audio on the robot speaker, with a computer fallback."""

    def __init__(self, robot=None):
        self.robot = robot
        self.backend = None
        self.pg = None
        self.started_at = 0.0
        self.max_until = 0.0
        self.fallback_until = 0.0

    def play(self, paths, fallback_s: float) -> bool:
        """Start playing the first file that works.  Never blocks."""
        self.stop()
        self.started_at = time.time()
        self.fallback_until = 0.0
        for path in paths:
            if self.robot is not None:
                try:
                    if self.robot.play_file(path):
                        self.backend = "robot"
                        print(f"AUDIO: robot speaker playing {path.name}")
                        return True
                except Exception as exc:  # noqa: BLE001
                    print(
                        f"AUDIO: robot playback failed for {path.name}: "
                        f"{type(exc).__name__}: {exc}"
                    )
            if self._start(path):
                print(f"AUDIO: computer playing {path.name}")
                return True
        print(
            "AUDIO: could not play, using a timed fallback "
            "(robot upload failed and no local player worked)"
        )
        self.fallback_until = time.time() + fallback_s
        return False

    def _start(self, path: Path) -> bool:
        extension = path.suffix.lower()
        if sys.platform == "win32":
            kind = "mpegvideo" if extension == ".mp3" else "waveaudio"
            _mci("close bgm", quiet=True)
            ok, _ = _mci(f'open "{path}" type {kind} alias bgm')
            if ok:
                _mci("set bgm time format milliseconds", quiet=True)
                ok_length, length = _mci("status bgm length", quiet=True)
                milliseconds = (
                    int(length) if ok_length and length.strip().isdigit() else 180000
                )
                if _mci("play bgm")[0]:
                    self.backend = "mci"
                    self.max_until = time.time() + milliseconds / 1000.0 + 3.0
                    return True
                _mci("close bgm", quiet=True)
        try:
            import pygame

            pygame.mixer.init()
            pygame.mixer.music.load(str(path))
            pygame.mixer.music.play()
            self.pg = pygame
            self.backend = "pygame"
            self.max_until = time.time() + 180.0
            return True
        except Exception as exc:  # noqa: BLE001
            print(
                f"AUDIO: pygame could not play {path.name}: "
                f"{type(exc).__name__}: {exc}"
            )
            return False

    def is_playing(self) -> bool:
        now = time.time()
        if self.backend == "robot":
            return now < self.robot.playing_until
        if self.backend == "mci":
            if now > self.max_until:
                return False
            ok, mode = _mci("status bgm mode", quiet=True)
            if ok and mode == "playing":
                return True
            return now - self.started_at < 0.6      # tolerate start-up lag
        if self.backend == "pygame":
            if now > self.max_until:
                return False
            try:
                return bool(self.pg.mixer.music.get_busy()) or now - self.started_at < 0.6
            except Exception:
                return False
        return now < self.fallback_until

    def stop(self) -> None:
        backend, self.backend = self.backend, None
        self.fallback_until = 0.0
        try:
            if backend == "robot":
                self.robot.stop()
            elif backend == "mci":
                _mci("stop bgm", quiet=True)
                _mci("close bgm", quiet=True)
            elif backend == "pygame":
                self.pg.mixer.music.stop()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Person detection
# ---------------------------------------------------------------------------
def person_seen(got) -> bool:
    """True when the pose model reports at least one close-enough person."""
    try:
        poses = got.get_pose_total_info()
    except Exception as exc:  # noqa: BLE001
        print(f"pose error: {type(exc).__name__}: {exc}")
        return False
    return any_person(poses, MIN_BOX_HEIGHT)


# ---------------------------------------------------------------------------
# Robot actions
# ---------------------------------------------------------------------------
def circle_drive(got, turn_speed: float) -> None:
    """Drive forward while rotating = a circle.  Continuous, no timer."""
    got.mecanum_move_turn(
        angle=0,
        speed=CIRCLE_SPEED,
        turn=CIRCLE_DIRECTION,
        turn_speed=int(turn_speed),
    )


def arm_to(got, pose, milliseconds: int) -> None:
    """Send an arm pose and return at once (the move happens on the robot)."""
    try:
        got.mechanical_joint_control(pose[1], pose[2], pose[3], int(milliseconds))
    except Exception:
        for joint in (2, 1, 3):
            got.mechanical_single_joint_control(joint, pose[joint], int(milliseconds))


def clamp(got, closed: bool) -> None:
    """Close or open the gripper (0 = open, 1 = closed on this unit)."""
    try:
        got.SERVO.controlSingleClamp(1 if closed else 0)
    except Exception:
        if closed:
            got.mechanical_clamp_close()
        else:
            got.mechanical_clamp_release()


def random_gesture() -> dict[int, int]:
    return {
        1: random.randint(*GESTURE_J1),
        2: random.choice(GESTURE_J2),
        3: random.randint(*GESTURE_J3),
    }


# Wheel steps: (function(got), seconds it takes).  Timed commands stop by themselves.
def w_move(angle: float, speed: float, centimetres: float):
    scaled = _scaled(speed)
    return (
        lambda got: got.mecanum_translate_speed_times(
            angle=angle, speed=scaled, times=int(centimetres), unit=1
        ),
        centimetres / float(scaled) + 0.3,
    )


def w_turn(direction: int, degrees: float):
    return (
        lambda got: got.mecanum_turn_speed_times(
            turn=direction, speed=TURN_SPEED, times=int(degrees), unit=2
        ),
        degrees / float(TURN_SPEED) + 0.3,
    )


# Every routine goes out and comes back, so the robot stays near its place.
WHEEL_ROUTINES = [
    [w_move(0, 14, 8), w_move(180, 14, 8)],
    [w_move(-90, 16, 8), w_move(90, 16, 8)],
    [w_move(-45, 16, 8), w_move(45, 16, 8)],
    [w_turn(CW, 40), w_turn(CCW, 40)],
    [w_turn(CW, 30), w_turn(CCW, 60), w_turn(CW, 30)],
    [w_turn(CW, 90), w_turn(CCW, 90)],
]


class Guard:
    """Runs a robot call; after 3 errors in a row, that feature is switched off."""

    def __init__(self):
        self.errors: dict[str, int] = {}
        self.off: set[str] = set()

    def run(self, name: str, function, *args) -> bool:
        if name in self.off:
            return False
        try:
            function(*args)
            self.errors[name] = 0
            return True
        except Exception as exc:  # noqa: BLE001
            self.errors[name] = self.errors.get(name, 0) + 1
            print(f"PERFORM {name} error: {type(exc).__name__}: {exc}")
            if self.errors[name] >= 3:
                print(f"PERFORM {name}: switched off for this greeting")
                self.off.add(name)
            return False


# ---------------------------------------------------------------------------
# Part 1: voice 1 x2 back-to-back + one continuous circle
# ---------------------------------------------------------------------------
def part1(got, audio: Audio, guard: Guard, state: dict, joined, turn_speed: float) -> None:
    if joined is not None:
        plays = [([joined], VOICE1_SECONDS * VOICE1_REPEATS)]
    else:
        plays = [(find_voice(VOICE1_STEM), VOICE1_SECONDS)] * VOICE1_REPEATS
    print(f"PART 1: voice 1 x{VOICE1_REPEATS} + circle")

    # Raise the arm while the robot circles, so voice 2 can start on time.
    if USE_ARM_GESTURES and guard.run("arm", arm_to, got, ARM_UP, 1500):
        state["arm_moved"] = True

    last_command = 0.0
    for paths, fallback_seconds in plays:
        audio.play(paths, fallback_seconds)
        while audio.is_playing():
            now = time.time()
            if now - last_command >= CIRCLE_REFRESH:
                guard.run("circle", circle_drive, got, turn_speed)
                last_command = now
            time.sleep(0.02)

    ended_at = time.time()
    try:
        got.mecanum_stop()
    except Exception:
        pass
    audio.stop()
    time.sleep(max(0.0, PART_GAP - (time.time() - ended_at)))


# ---------------------------------------------------------------------------
# Part 2: voice 2 + talking performance + final quarter CCW turn
# ---------------------------------------------------------------------------
def part2(got, audio: Audio, guard: Guard, state: dict) -> None:
    print("PART 2: voice 2 + talking performance")
    audio.play(find_voice(VOICE2_STEM), VOICE2_SECONDS)

    now = time.time()
    next_flap = now
    next_arm = now
    next_light = now
    wheel_free_at = now
    wheel_queue = []
    mouth_closed = True

    while audio.is_playing():
        now = time.time()

        if USE_CLAMP_FLAP and now >= next_flap:
            if random.random() < BREATH_CHANCE:
                mouth_closed = True
                guard.run("clamp", clamp, got, True)
                next_flap = now + random.uniform(0.6, 1.0)
            else:
                mouth_closed = not mouth_closed
                guard.run("clamp", clamp, got, mouth_closed)
                next_flap = now + random.uniform(FLAP_MIN, FLAP_MAX)

        if USE_ARM_GESTURES and now >= next_arm:
            if guard.run("arm", arm_to, got, random_gesture(), GESTURE_MS):
                state["arm_moved"] = True
            next_arm = now + GESTURE_MS / 1000.0 + random.uniform(0.2, 0.6)

        if USE_WHEEL_MOVES and now >= wheel_free_at:
            if not wheel_queue:
                wheel_queue = list(random.choice(WHEEL_ROUTINES))
            function, seconds = wheel_queue.pop(0)
            guard.run("wheels", function, got)
            wheel_free_at = now + seconds

        if now >= next_light:
            lights(
                got,
                random.randint(0, 255),
                random.randint(0, 255),
                random.randint(0, 255),
            )
            next_light = now + random.uniform(0.6, 1.2)

        time.sleep(0.03)

    # ----- FINAL WHEEL MOVE: quarter circle COUNTERCLOCKWISE -----
    print(f"PART 2 end: quarter turn CCW ({FINAL_TURN_DEG} deg)")
    function, seconds = w_turn(FINAL_TURN_DIRECTION, FINAL_TURN_DEG)
    guard.off.discard("wheels")     # make sure this last move is actually tried
    if guard.run("wheels", function, got):
        time.sleep(seconds + FINAL_TURN_EXTRA_WAIT)
    try:
        got.mecanum_stop()
    except Exception:
        pass


def greet(got, audio: Audio, joined, turn_speed: float) -> None:
    guard = Guard()
    state = {"arm_moved": False}
    text(got, GREETING_SHOWN, MAGENTA)
    lights(got, 0, 255, 120)
    try:
        part1(got, audio, guard, state, joined, turn_speed)
        part2(got, audio, guard, state)
        print("GREETING done")
    finally:
        audio.stop()
        try:
            got.mecanum_stop()
        except Exception:
            pass
        # These commands return at once, so detection can resume immediately.
        if USE_CLAMP_FLAP:
            guard.off.discard("clamp")
            guard.run("clamp", clamp, got, True)
        if state["arm_moved"]:
            guard.off.discard("arm")
            guard.run("arm", arm_to, got, ARM_REST, 1500)
        lights(got, 0, 90, 255)
        text(got, "WAITING...")


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------
def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Detect a person and perform the UGOT musical greeting."
    )
    parser.add_argument("ip", nargs="?", default=DEFAULT_IP, help="robot IP address")
    parser.add_argument(
        "--voice1",
        default=VOICE1_STEM,
        help="voice-1 name or path (default: voice1_greeting in assets/)",
    )
    parser.add_argument(
        "--voice2",
        default=VOICE2_STEM,
        help="voice-2 name or path (default: voice2_show in assets/)",
    )
    parser.add_argument(
        "--once", action="store_true", help="greet one person, then exit"
    )
    parser.add_argument("--no-arm", action="store_true", help="disable arm gestures")
    parser.add_argument("--no-clamp", action="store_true", help="disable gripper flap")
    parser.add_argument("--no-wheels", action="store_true", help="disable wheel moves")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    global VOICE1_STEM, VOICE2_STEM
    global USE_ARM_GESTURES, USE_CLAMP_FLAP, USE_WHEEL_MOVES

    args = parse_args(argv)
    IP = args.ip
    VOICE1_STEM = args.voice1
    VOICE2_STEM = args.voice2
    if args.no_arm:
        USE_ARM_GESTURES = False
    if args.no_clamp:
        USE_CLAMP_FLAP = False
    if args.no_wheels:
        USE_WHEEL_MOVES = False

    for stem in (VOICE1_STEM, VOICE2_STEM):
        files = find_voice(stem)
        if files:
            extra = f" (+{len(files) - 1} more)" if len(files) > 1 else ""
            print(f"voice file: {files[0].name}{extra}")
        else:
            other = sorted(path.name for path in ASSETS_DIR.glob("*.wav"))
            print(
                f"WARNING: no .mp3/.wav found for '{stem}'. "
                f"WAV files in {ASSETS_DIR.name}/: {other}"
            )

    joined, voice1_total = build_voice1_joined()
    if joined is not None:
        print(f"voice 1 joined x{VOICE1_REPEATS}: {joined.name}")
    if CIRCLE_TURN_SPEED is not None:
        turn_speed = int(CIRCLE_TURN_SPEED)
    else:
        turn_speed = int(
            round(CIRCLE_TURNS * 360.0 / voice1_total * CIRCLE_TURN_SCALE)
        )
    print(
        f"circle: {CIRCLE_TURNS} turns in {voice1_total:.2f} s "
        f"-> turn_speed command {turn_speed}"
    )

    got = ugot.UGOT()
    for attempt in range(1, 4):
        if tcp_open(IP):
            try:
                got.initialize(IP)
                print("Connected.")
                break
            except Exception as exc:  # noqa: BLE001
                print(f"Attempt {attempt}/3 failed: {type(exc).__name__}")
        else:
            print(f"Attempt {attempt}/3: robot port not open")
        time.sleep(2.0)
    else:
        print(
            "Could not connect. Close other scripts, check the hotspot, "
            "restart the robot."
        )
        return 1

    # Upload the voices to the robot once; then they play on its own speaker.
    try:
        from music import ensure_audible

        ensure_audible(got)
    except Exception as exc:  # noqa: BLE001
        print(f"volume check failed: {type(exc).__name__}: {exc}")

    robot = robot_audio.RobotAudio(got, IP, cache_dir=CACHE_DIR)
    voice_paths = []
    if joined is not None:
        voice_paths.append(joined)
    else:
        voice_paths.extend(find_voice(VOICE1_STEM)[:1])
    voice_paths.extend(find_voice(VOICE2_STEM)[:1])
    seen = set()
    print("Preparing voices on the robot (first run converts + uploads)...")
    for path in voice_paths:
        if path is None or path in seen:
            continue
        seen.add(path)
        try:
            name = robot.ensure(path)
            print(f"  robot speaker ready: {name}")
        except Exception as exc:  # noqa: BLE001
            print(f"  could not upload {path.name}: {type(exc).__name__}: {exc}")

    try:
        got.VISION.client.setResolution(
            vision_pb2.SetResolutionRequest(width=640, height=480, fps=30),
            timeout=3,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"setResolution error: {type(exc).__name__}: {exc}")
    got.open_camera()
    time.sleep(3.0)
    print("load_models:", got.load_models(["human_pose"]))
    text(got, "WAITING...")
    if MOVE_ARM_TO_REST_AT_START and (USE_ARM_GESTURES or USE_CLAMP_FLAP):
        try:
            arm_to(got, ARM_REST, 1500)
            clamp(got, True)
        except Exception as exc:  # noqa: BLE001
            print(f"start pose error: {type(exc).__name__}: {exc}")

    audio = Audio(robot)
    hits = 0
    armed = True
    was_seen = False
    last_seen = time.time()
    count = 0
    print("Waiting for visitors. Ctrl+C to stop.")
    try:
        while True:
            seen = person_seen(got)
            now = time.time()
            if seen:
                hits += 1
                last_seen = now
            else:
                hits = 0
            if seen != was_seen:
                print("person in view" if seen else "person gone")
                was_seen = seen

            if (
                RETRIGGER == "after_leave"
                and not armed
                and not seen
                and now - last_seen > GONE_NEEDED
            ):
                armed = True
                print("armed: waiting for the next visitor")

            if armed and hits >= HITS_NEEDED:
                count += 1
                print(f"GREETING #{count}")
                try:
                    greet(got, audio, joined, turn_speed)
                except Exception as exc:  # noqa: BLE001
                    print(f"GREETING error: {type(exc).__name__}: {exc}")
                if args.once:
                    print("--once: exiting after one greeting.")
                    break
                hits = 0
                was_seen = False
                last_seen = time.time()
                armed = RETRIGGER == "immediate"
            time.sleep(POLL)
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        audio.stop()
        try:
            got.mecanum_stop()
        except Exception:
            pass
        try:
            clamp(got, True)
        except Exception:
            pass
        try:
            got.release_models()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
