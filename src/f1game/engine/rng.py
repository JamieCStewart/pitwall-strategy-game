"""Random numbers looked up by what they are for, not by the order they are asked for.

The same seed, purpose, lap and car always give the same number. So one car's pit stop cannot
change a safety car or another car's luck.
"""

import numpy as np
from numpy.typing import NDArray

from f1game.engine.params import Floats, Ints

# One number per purpose. Changing any of these changes every race.
RACE_DAY_A, RACE_DAY_B, LAP_1_GAIN, LAP_1_TIE = 1, 2, 3, 4
LAP_SHAPE, SLOW_LAP, SLOW_SIZE = 5, 6, 7
RETIRE, RETIRE_AT, PASS, PASS_AT = 8, 9, 10, 11
STOP_TIME, SLOW_STOP, SLOW_STOP_TIME = 12, 13, 14
CAUTION, CAUTION_AT, CAUTION_LENGTH = 15, 17, 19  # each uses two, for safety car and VSC
SETTLE = 21
RACE_WEAR_A, RACE_WEAR_B = 22, 23


def _mix(x: NDArray[np.uint64]) -> NDArray[np.uint64]:
    """The SplitMix64 finaliser: every input bit affects every output bit."""
    x = x + np.uint64(0x9E3779B97F4A7C15)
    x = (x ^ (x >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    x = (x ^ (x >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    return x ^ (x >> np.uint64(31))


def uniform(seed: Ints, purpose: int, lap: Ints | int, car: Ints | int) -> Floats:
    """Numbers from 0 up to 1. The arguments broadcast together."""
    x = _mix(np.atleast_1d(np.asarray(seed)).astype(np.uint64))
    for part in (np.asarray([purpose]), np.atleast_1d(lap), np.atleast_1d(car)):
        x = _mix(x ^ part.astype(np.uint64))
    return np.asarray((x >> np.uint64(11)).astype(np.float64) * 2.0**-53)


def normal(seed: Ints, purposes: tuple[int, int], lap: Ints | int, car: Ints | int) -> Floats:
    a, b = (uniform(seed, p, lap, car) for p in purposes)
    return np.asarray(np.sqrt(-2 * np.log1p(-a)) * np.cos(2 * np.pi * b))
