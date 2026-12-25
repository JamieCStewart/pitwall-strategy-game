"""A drawn track, laid out so that evenly spaced times give unevenly spaced points.

The engine knows how much of a lap's time a car has used, not where it is in metres. So each outline
gets a rough speed all the way round, from corner radius, braking and acceleration, and is then
sampled at equal steps of time. Points bunch up in corners and spread out on
straights, and a car moved from point to point slows down and speeds up.
"""

import tomllib
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from f1game.engine.params import Floats
from f1game.models.config import ROOT

SPACING_M = 4.0
POINTS = 720
# Rough figures for a modern car. Grip grows with the square of speed because of downforce.
TOP_SPEED, GRIP, DOWNFORCE = 91.0, 18.0, 0.003
BRAKING, ACCELERATION = 38.0, 13.0


@dataclass(frozen=True)
class TrackMap:
    points: Floats
    """Indexed [point, x or y] in metres, y downwards as on a screen, equal times apart."""
    speed: Floats
    """Metres a second at each point."""
    length_m: float
    lap_s: float


def load_map(track: str, path: Path = ROOT / "config" / "maps.toml") -> TrackMap:
    drawn = tomllib.loads(path.read_text())[track]
    return build_map(drawn["sections"], drawn["heading"])


def build_map(sections: list[list[float]], heading: float) -> TrackMap:
    straights = [s[0] if len(s) == 1 else 0.0 for s in sections]
    turned = sum(s[1] for s in sections if len(s) == 2)
    # A lap turns a full circle, or not at all if it crosses over itself, as at Suzuka.
    if min(abs(abs(turned) - 360), abs(turned)) > 1e-6:
        raise ValueError(f"the corners turn {turned:g} degrees, neither a full circle nor none")
    lengths = _close_the_lap(sections, straights, heading)
    points, curvature = _walk(sections, lengths, heading)
    gaps = np.hypot(*(np.roll(points, -1, axis=0) - points).T)
    speed = _speeds(curvature, gaps)
    # Time to reach each point, then the place reached after each equal share of the lap.
    times = np.hstack([0, np.cumsum(gaps / ((speed + np.roll(speed, -1)) / 2))])
    at = np.linspace(0, times[-1], POINTS, endpoint=False)
    closed, looped = np.vstack([points, points[:1]]), np.hstack([speed, speed[:1]])
    even = np.column_stack([np.interp(at, times, closed[:, i]) for i in (0, 1)])
    return TrackMap(even, np.interp(at, times, looped), float(gaps.sum()), float(times[-1]))


def _directions(sections: list[list[float]], heading: float) -> list[float]:
    """Heading at the start of each section."""
    out = []
    for s in sections:
        out.append(np.radians(heading))
        heading += s[1] if len(s) == 2 else 0
    return out


def _close_the_lap(
    sections: list[list[float]], straights: list[float], heading: float
) -> list[float]:
    """Stretch the straights, each in proportion to its length, so that the ends meet."""
    end = _walk(sections, straights, heading, whole=False)[0][-1]
    directions = _directions(sections, heading)
    # Smallest relative changes c with the sum of c * length * direction cancelling the gap.
    steps = np.array(
        [[n * np.sin(d), -n * np.cos(d)] for n, d in zip(straights, directions, strict=True)]
    ).T
    change = np.linalg.pinv(steps) @ -end
    if np.abs(change).max() > 0.5:
        raise ValueError(f"the lap misses its start by {np.hypot(*end):.0f} m")
    return [n * (1 + c) for n, c in zip(straights, change, strict=True)]


def _walk(
    sections: list[list[float]], straights: list[float], heading: float, whole: bool = True
) -> tuple[Floats, Floats]:
    points, curvature = [np.zeros(2)], [0.0]
    for s, n, d in zip(sections, straights, _directions(sections, heading), strict=True):
        here = points[-1]
        if len(s) == 1:
            t = np.linspace(0, n, max(int(n / SPACING_M), 1) + 1)[1:]
            path = np.column_stack([t * np.sin(d), -t * np.cos(d)])
            bend = 0.0
        else:
            radius, side = s[0], np.sign(s[1])
            arc = radius * np.radians(abs(s[1]))
            a = np.linspace(0, np.radians(abs(s[1])), max(int(arc / SPACING_M), 2) + 1)[1:]
            forward, across = radius * np.sin(a), side * radius * (1 - np.cos(a))
            path = np.column_stack(
                [
                    forward * np.sin(d) + across * np.cos(d),
                    -forward * np.cos(d) + across * np.sin(d),
                ]
            )
            bend = 1 / radius
        points += list(here + path)
        curvature += [bend] * len(path)
    if whole:  # the last point is the first again
        points, curvature = points[:-1], curvature[:-1]
    return np.array(points), np.array(curvature)


def _speeds(curvature: Floats, gaps: Floats) -> Floats:
    grip = np.maximum(curvature - DOWNFORCE, 1e-9)
    speed = np.minimum(np.sqrt(GRIP / grip), TOP_SPEED)
    n = len(speed)
    for i in range(2 * n):  # twice round, so that the finish line is nothing special
        v = speed[i % n]
        push = ACCELERATION * (1 - (v / (TOP_SPEED * 1.03)) ** 2)
        reach = np.sqrt(v**2 + 2 * push * gaps[i % n])
        speed[(i + 1) % n] = min(speed[(i + 1) % n], reach)
    for i in range(2 * n, 0, -1):
        reach = np.sqrt(speed[i % n] ** 2 + 2 * BRAKING * gaps[(i - 1) % n])
        speed[(i - 1) % n] = min(speed[(i - 1) % n], reach)
    return speed
