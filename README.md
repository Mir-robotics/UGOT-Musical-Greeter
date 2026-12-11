# UGOT Musical Greeter

**A person-detecting musical performer for the UBTECH UGOT robot.**

The robot watches for a visitor, plays two real voice clips through its own
speaker, drives a continuous circle, performs a "talking" routine with its arm,
gripper and wheels, and finishes with a 90° counter-clockwise bow. Then it is
immediately ready for the next person.

![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)
![Robot](https://img.shields.io/badge/Robot-UBTECH%20UGOT-orange)
![Status](https://img.shields.io/badge/Status-working-success)
![License](https://img.shields.io/badge/License-MIT-green)

---

## What it does

| Step | Robot behaviour | Audio |
| --- | --- | --- |
| 1 | Detects a person with the human-pose model | — |
| 2 | Drives one continuous circle while rotating | Voice 1, repeated twice back-to-back |
| 3 | Brief pause | — |
| 4 | Gripper flaps like a mouth, arm gestures, wheels do small dance moves, lights change colour | Voice 2 (the main show) |
| 5 | Turns 90° counter-clockwise | — |
| 6 | Returns the arm to rest, closes the gripper, shows `WAITING...` | — |

The loop is designed for an exhibition or reception desk: after a show it can
greet the same person again or wait for the next visitor.

---

## Repository focus

This is the musical-greeter part of a larger UGOT project, extracted into a
small, self-contained repository. It keeps:

- the full greeter state machine and robot choreography;
- the robot-speaker upload path (MP3 → robot HTTP service → gRPC playback);
- the tone-engine and desktop-playback fallbacks;
- the bundled voice recordings;
- unit tests, CI, setup scripts and documentation.

It deliberately does **not** include the QR task runner, task cards, arm
calibration/PID demos, pick-and-place scripts, diagnostics, logs, virtual
environments or duplicate folders.

---

## Repository layout

```text
.
├── musical_greeter.py       # Entry point: detection, choreography, main loop
├── detection.py             # Pose-box helpers (no robot SDK needed)
├── music.py                 # Volume, tones and uploaded-file helpers
├── robot_audio.py           # Convert + upload MP3 to the robot speaker
├── play_music.py            # Standalone audio test player
├── assets/
│   ├── voice1_greeting.wav  # 4.08 s source recording
│   ├── voice1_greeting.mp3  # 128 kbps robot-ready version
│   ├── voice2_show.wav      # 25.42 s source recording
│   └── voice2_show.mp3      # 128 kbps robot-ready version
├── tests/
│   ├── test_assets.py
│   ├── test_detection.py
│   ├── test_music.py
│   └── test_robot_audio.py
├── .github/workflows/tests.yml
├── requirements.txt
├── requirements-dev.txt
├── setup_windows.bat
├── setup_unix.sh
├── run_greeter.bat
├── run_greeter.sh
└── README.md
```

Generated files (`.cache/`, `logs/`, converted `*.128k.mp3`, joined WAVs) are
ignored by Git.

---

## Hardware and network

- **UBTECH UGOT** in the engineering-vehicle configuration:
  - mecanum base;
  - 3-DOF arm and gripper;
  - camera and human-pose model;
  - speaker, microphone, RGB lights and display.
- A computer with Python **3.9+** on the same Wi-Fi as the robot.
- The robot's own hotspot, normally `192.168.88.1`.

The greeter connects to the UGOT control service on port `50051` and uploads
audio through the robot web service on port `7000`.

> **The robot hotspot has no internet.** Install the Python dependencies
> before joining it.

---

## Quick start

### Windows

1. Install Python 3.9+ (64-bit) and enable **Add python.exe to PATH**.
2. Join the UGOT hotspot.
3. Double-click **`setup_windows.bat`** once. It creates `.venv` and installs
   `requirements.txt`.
4. Double-click **`run_greeter.bat`**.

### macOS / Linux

```bash
./setup_unix.sh
source .venv/bin/activate
python musical_greeter.py 192.168.88.1
```

### Manual install

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python musical_greeter.py 192.168.88.1
```

### First-run checklist

- [ ] The robot is powered on and the hotspot is visible.
- [ ] The computer is connected to the **UGOT** hotspot, not the normal Wi-Fi.
- [ ] No other script or app is holding the robot connection.
- [ ] There is clear floor space around the robot for the circle and dance moves.
- [ ] The volume is audible. The greeter unmutes/raises it on startup when needed.
- [ ] The display shows `WAITING...` while it looks for visitors.

---

## Voice assets

| File | Duration | Role |
| --- | --- | --- |
| `assets/voice1_greeting.mp3` / `.wav` | 4.08 s | Short welcome; played twice while circling |
| `assets/voice2_show.mp3` / `.wav` | 25.42 s | Main performance; drives the talking routine |

The `.mp3` files are already **128 kbps**, which is the only format the robot
audio service accepts. The `.wav` files are the editable sources and are used
to build a seamless joined voice-1 clip.

### Replace the voices

1. Put your recordings in `assets/`.
2. Either keep the names `voice1_greeting` / `voice2_show`, or pass
   `--voice1` / `--voice2` with a name or path.
3. 16-bit PCM WAV is ideal. The greeter converts it to 128 kbps MP3 on first
   upload and caches the result in `.cache/`.
4. Update `VOICE1_SECONDS` and `VOICE2_SECONDS` in `musical_greeter.py` if the
   new clips are a different length. These values are only timers for the rare
   case when no player is available.

> The bundled recordings are the original demo takes. Replace them with your
> own audio if you publish a public demo.

---

## Usage

```bash
# Default robot IP (192.168.88.1)
python musical_greeter.py

# Explicit IP
python musical_greeter.py 192.168.88.1

# Greet one person and exit (useful for testing)
python musical_greeter.py --once

# Custom voices
python musical_greeter.py --voice1 assets/intro --voice2 assets/show

# Troubleshooting: test individual subsystems
python musical_greeter.py --no-arm
python musical_greeter.py --no-wheels
python musical_greeter.py --no-clamp
```

| Option | Meaning |
| --- | --- |
| `ip` | Robot address; defaults to `192.168.88.1`. |
| `--voice1 NAME_OR_PATH` | Voice-1 stem or file path. |
| `--voice2 NAME_OR_PATH` | Voice-2 stem or file path. |
| `--once` | Exit after one greeting. |
| `--no-arm` | Disable arm gestures. |
| `--no-clamp` | Disable the gripper "mouth". |
| `--no-wheels` | Disable wheel dance moves. |

Stop with **Ctrl+C**. The finally-block stops the wheels and audio, closes the
gripper and releases the vision models.

---

## Configuration

All tuning values live at the top of `musical_greeter.py`.

### Detection

| Constant | Default | Purpose |
| --- | --- | --- |
| `MIN_BOX_HEIGHT` | `150` px | Minimum person height to count as a visitor |
| `HITS_NEEDED` | `3` | Consecutive detections before greeting |
| `POLL` | `0.15` s | Detection loop period |
| `RETRIGGER` | `"immediate"` | Greet again immediately, or use `"after_leave"` |
| `GONE_NEEDED` | `1.0` s | Absence time needed for `"after_leave"` |

### Circle (voice 1)

| Constant | Default | Purpose |
| --- | --- | --- |
| `CIRCLE_SPEED` | `18` | Translation speed |
| `CIRCLE_TURNS` | `2` | Full rotations during voice 1 |
| `CIRCLE_TURN_SCALE` | `1.15` | Calibrates commanded vs real turn speed |
| `CIRCLE_TURN_SPEED` | `None` | `None` = compute from timing; a number overrides |
| `CIRCLE_DIRECTION` | `CCW` | Rotation direction |
| `CIRCLE_REFRESH` | `1.0` s | How often the continuous drive command is refreshed |

If the robot does fewer than `CIRCLE_TURNS`, raise `CIRCLE_TURN_SCALE`. If it
does more, lower it. A whole number of turns makes the robot finish near its
starting heading.

### Talking performance (voice 2)

| Constant | Default | Purpose |
| --- | --- | --- |
| `PERF_SPEED` | `0.65` | Speed scale for arm and wheels |
| `FLAP_MIN` / `FLAP_MAX` | `0.3` / `0.6` s | Gripper toggle interval |
| `BREATH_CHANCE` | `0.12` | Chance of a longer closed-mouth pause |
| `USE_CLAMP_FLAP` | `True` | Gripper mouth |
| `USE_ARM_GESTURES` | `True` | Arm gestures |
| `USE_WHEEL_MOVES` | `True` | Wheel dance moves |

### Finale and rest pose

| Constant | Default | Purpose |
| --- | --- | --- |
| `FINAL_TURN_DEG` | `90` | Final quarter-circle turn |
| `FINAL_TURN_DIRECTION` | `CCW` | Counter-clockwise |
| `ARM_REST` | `{1: 0, 2: 10, 3: 0}` | Arm pose after every show |
| `ARM_UP` | `{1: 0, 2: -20, 3: -30}` | Raised speaking pose |
| `GREETING_SHOWN` | `"WELCOME TO MKB"` | Text on the robot display |

---

## How it works

### Detection loop

`person_seen()` calls `got.get_pose_total_info()`. Each pose is converted to a
bounding box, and the box must be at least `MIN_BOX_HEIGHT` pixels tall. After
`HITS_NEEDED` consecutive positive frames the greeter starts a show.

### Part 1 — circle and welcome

1. Raise the arm to `ARM_UP`.
2. Play voice 1 (or the pre-joined `voice1_greeting_x2.wav`).
3. While audio is playing, refresh `mecanum_move_turn()` every second so the
   robot keeps circling without stopping.
4. Stop the wheels, stop the audio, wait `PART_GAP`.

### Part 2 — talking performance

While voice 2 plays, a single loop randomly:

- opens/closes the gripper like a mouth;
- moves the arm to random gesture poses;
- runs short wheel routines that return to the starting position;
- changes the RGB lights.

When voice 2 ends, the robot performs the final `FINAL_TURN_DEG` turn, stops,
and returns to the waiting state.

### Safety layers

- `Guard` disables a subsystem after three consecutive SDK errors, so one
  failing joint does not abort the whole greeting.
- Every timed robot command eventually stops by itself.
- `finally` blocks always stop the wheels and audio and close the gripper.
- `--no-arm`, `--no-clamp` and `--no-wheels` isolate a misbehaving subsystem.
- The final turn is retried even if the wheel subsystem was disabled earlier.

---

## Robot audio pipeline

The Python SDK can play a file that is already on the robot, but it cannot
upload bytes. `robot_audio.py` uses the same HTTP route as the official app:

```text
POST http://<robot>:7000/ucode/audio      multipart/form-data, field "file"
```

The flow is:

1. Convert the asset to **128 kbps CBR MP3** with `lameenc` / `miniaudio`.
2. Upload it once and verify the name in `getAudioFileList`.
3. Play it with `got.AUDIO.playAudioFile(name, 0)`.
4. Time the playback locally with the MP3 frame duration so the choreography
   stays in sync.

If the robot path fails, the greeter falls back to Windows MCI, then pygame,
then a timed fallback.

### Audio tools

```bash
# List files currently on the robot
python robot_audio.py 192.168.88.1 --list

# Upload and play a voice
python robot_audio.py 192.168.88.1 --upload assets/voice1_greeting.mp3 --play

# Convert a WAV, upload and play it
python robot_audio.py 192.168.88.1 --upload assets/voice2_show.wav --play

# Test the tone engine / uploaded playback
python play_music.py --upload assets/voice1_greeting.mp3
python play_music.py --file voice1_greeting.mp3
python play_music.py --probe
```

---

## Tests

The unit tests do not need a robot or the `ugot` SDK.

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

Covered:

- pose-box geometry and the visitor size threshold;
- Jingle Bells transposition and playback;
- MP3 bitrate/duration parsing;
- WAV → 128 kbps MP3 conversion;
- upload multipart request and error handling;
- robot playback timing;
- bundled asset presence and format.

GitHub Actions runs the same suite on Python 3.9, 3.11 and 3.12.

---

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `Could not connect` | Join the UGOT hotspot; close other robot scripts/apps; restart the robot. |
| Robot connects but is silent | Run `python play_music.py --probe` and `python robot_audio.py --list`; check the volume. |
| `no .mp3/.wav found` | Put the files in `assets/` or pass `--voice1` / `--voice2`. |
| Upload fails with HTTP 500 | The robot only accepts 128 kbps MP3; let `robot_audio.py` convert the file. |
| Audio plays on the computer, not the robot | Port 7000 is blocked or the upload failed; check the log lines starting with `robot-audio:`. |
| Robot greets too often | Set `RETRIGGER = "after_leave"` and increase `GONE_NEEDED`. |
| Robot does not circle enough | Increase `CIRCLE_TURN_SCALE` slightly. |
| Robot ends facing the wrong way | Use a whole number of `CIRCLE_TURNS` and tune the scale on your floor. |
| Arm moves are too fast/slow | Change `PERF_SPEED`; lower is slower. |
| No `pygame` on macOS/Linux | Install it with `python -m pip install pygame`, or rely on the timed fallback. |

---

## Safety

- Use the greeter only with clear floor space around the robot.
- Keep people away from the arm during the talking routine.
- Test new audio and choreography with `--no-wheels` or `--no-arm` first.
- Ctrl+C is the primary stop. If the robot behaves unexpectedly, use its
  physical stop/power control.
- The circle uses continuous motion; make sure the hotspot stays connected.

---

## Known limitations

- The circle radius and final heading depend on floor friction and battery
  level; re-tune `CIRCLE_TURN_SCALE` for a new venue.
- The robot speaker accepts only 128 kbps MP3.
- The desktop fallback on macOS/Linux needs `pygame`; otherwise the greeter
  still runs the choreography with a timed audio placeholder.
- Detection uses the UGOT human-pose model only; it does not identify people.
- The bundled voices are demo recordings, not a production sound design.

---

## Roadmap ideas

- [ ] A `config.toml` or CLI profile for venue-specific tuning.
- [ ] Face/gesture-triggered variations.
- [ ] A recorded "applause" or light-show finale.
- [ ] A small browser dashboard for volume, test playback and logs.
- [ ] More language packs for the voice assets.

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Keep changes focused on the musical
greeter and run `python -m pytest` before opening a pull request.

---

## License

MIT. See [LICENSE](LICENSE).

## Credits

- Built for the **UBTECH UGOT** education robot using the official
  [`ugot`](https://pypi.org/project/ugot/) Python SDK.
- Audio conversion uses [`lameenc`](https://pypi.org/project/lameenc/) and
  [`miniaudio`](https://pypi.org/project/miniaudio/).
- The robot upload route follows the official UGOT app / uCode audio path.

UGOT and UBTECH are trademarks of their respective owners. This project is an
independent demonstration and is not affiliated with UBTECH.
