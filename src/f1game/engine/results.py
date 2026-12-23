"""Final classification."""

from dataclasses import dataclass

import numpy as np

from f1game.engine.params import Bools, Floats, Ints
from f1game.engine.state import RaceState, positions


@dataclass(frozen=True)
class Classification:
    """Indexed [race, car]."""

    position: Ints
    """From 1. Retired cars, then disqualified ones, come last."""
    laps: Ints
    time_s: Floats
    retired: Bools
    disqualified: Bools

    @property
    def classified(self) -> Bools:
        return ~self.retired & ~self.disqualified


def classify(state: RaceState) -> Classification:
    """Results once a race is over. A finisher on a single dry compound is disqualified."""
    if not state.over.all():
        raise ValueError("a race is still running")
    kinds = sum((state.used >> c) & 1 for c in range(3))
    disqualified = ~state.retired & (np.asarray(kinds) < 2)
    key = positions(state) + 1000 * disqualified
    position = key.argsort(axis=1).argsort(axis=1) + 1
    return Classification(
        position=position,
        laps=np.where(state.retired, state.lap - 1, np.rint(state.progress)).astype(np.int64),
        time_s=state.finished_at,
        retired=state.retired,
        disqualified=disqualified,
    )
