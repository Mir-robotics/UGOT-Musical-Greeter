# Contributing

Thanks for taking a look at the UGOT Musical Greeter.

## Good contributions

- Bug fixes for the greeter state machine, audio upload or playback timing.
- Safer motion defaults or clearer configuration.
- Documentation improvements, especially venue-specific tuning notes.
- Tests that do not require a physical robot.

## Before opening a pull request

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

If your change touches choreography or motion, describe how you tested it on
the robot and which configuration (arm/wheels/clamp) was enabled.

## Code style

- Keep the flat repository layout; small modules are preferred over deep
  packages for this project.
- Add type hints to new functions where practical.
- Wrap robot SDK calls so a single failure does not abort the whole show.
- Never commit `.venv/`, `.cache/`, logs, generated `*.128k.mp3` files or
  machine-specific calibration data.

## Reporting a problem

Include the robot model/configuration, the Python version, the exact command,
and the relevant lines from the console (the greeter prints `PART 1`,
`PART 2`, `AUDIO` and `robot-audio` messages).
