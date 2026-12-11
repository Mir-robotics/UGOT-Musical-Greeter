"""Small, robot-SDK-free person detection helpers.

The UGOT pose model returns a flat list of ``x, y`` pairs.  These helpers turn
that list into a bounding box and answer the only question the greeter needs:
*is there a person close enough to greet?*

Keeping this logic separate from ``musical_greeter.py`` means it can be tested
without a robot, the ``ugot`` SDK, or a camera.
"""

from __future__ import annotations

from typing import Iterable, Sequence

# Camera resolution requested by the greeter.
FRAME_WIDTH = 640
FRAME_HEIGHT = 480

# A person must be at least this tall in pixels, so passers-by far away do not
# trigger the show.
MIN_BOX_HEIGHT = 150


def pose_box(
    pose: Sequence[float],
    width: int = FRAME_WIDTH,
    height: int = FRAME_HEIGHT,
) -> tuple[float, float, float, float] | None:
    """Return ``(x1, y1, x2, y2)`` for the visible joints in a pose.

    ``pose`` is the flat ``[x0, y0, x1, y1, ...]`` list from the SDK.  Points
    outside the frame are ignored; ``None`` means no usable joint was found.
    """
    points = []
    for i in range(0, min(len(pose), 34), 2):
        x, y = pose[i], pose[i + 1]
        if 0 < x < width and 0 < y < height:
            points.append((x, y))

    if not points:
        return None

    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return min(xs), min(ys), max(xs), max(ys)


def box_height(box: tuple[float, float, float, float]) -> float:
    """Height of a bounding box in pixels."""
    return box[3] - box[1]


def is_person_pose(
    pose: Sequence[float],
    min_box_height: int = MIN_BOX_HEIGHT,
    width: int = FRAME_WIDTH,
    height: int = FRAME_HEIGHT,
) -> bool:
    """True when the pose's bounding box is tall enough to greet."""
    box = pose_box(pose, width=width, height=height)
    return box is not None and box_height(box) >= min_box_height


def any_person(
    poses: Iterable[Sequence[float]],
    min_box_height: int = MIN_BOX_HEIGHT,
    width: int = FRAME_WIDTH,
    height: int = FRAME_HEIGHT,
) -> bool:
    """True when at least one pose in ``poses`` passes the size threshold."""
    return any(
        is_person_pose(pose, min_box_height, width, height) for pose in poses
    )
