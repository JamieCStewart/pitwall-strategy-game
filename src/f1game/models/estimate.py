"""A parameter with its uncertainty and origin, and the statistics shared by the fits."""

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray

Array = NDArray[np.float64]
Source = Literal["fitted", "pooled", "assumed"]


@dataclass(frozen=True)
class Estimate:
    value: float
    uncertainty: float | None
    """One standard error. None for an assumption, which has no measured uncertainty."""
    n: int
    """Observations behind the value: laps, stops, races or lap pairs, as the note says."""
    source: Source
    note: str = ""

    def as_json(self) -> dict[str, Any]:
        row = asdict(self)
        row["value"] = float(f"{self.value:.5g}")
        if self.uncertainty is not None:
            row["uncertainty"] = float(f"{self.uncertainty:.3g}")
        return row


def assumed(value: float, note: str) -> Estimate:
    return Estimate(value, None, 0, "assumed", note)


def least_squares(x: Array, y: Array, groups: Sequence[object]) -> tuple[Array, Array]:
    """Coefficients and their covariance, allowing errors to be related within a group.

    Laps in one stint share whatever the model misses, so treating them as independent would
    make the uncertainty far too small.
    """
    inverse = np.linalg.pinv(x.T @ x)
    beta = inverse @ x.T @ y
    residual = y - x @ beta
    index = {g: i for i, g in enumerate(dict.fromkeys(groups))}
    scores = np.zeros((len(index), x.shape[1]))
    np.add.at(scores, [index[g] for g in groups], x * residual[:, None])
    correction = len(index) / max(len(index) - 1, 1)
    return beta, correction * inverse @ (scores.T @ scores) @ inverse


@dataclass(frozen=True)
class Pooled:
    mean: float
    mean_se: float
    spread: float
    """Real variation between groups, beyond measurement error."""
    n: int

    def combine(self, value: float, se: float) -> tuple[float, float]:
        """Shrink one group's own estimate towards the pooled mean."""
        prior = self.spread**2 + self.mean_se**2
        if prior == 0:
            return self.mean, self.mean_se
        weight = prior / (prior + se**2)
        return weight * value + (1 - weight) * self.mean, (weight * se**2) ** 0.5

    @property
    def new_group_se(self) -> float:
        """Uncertainty for a group with no data of its own."""
        return float(np.hypot(self.spread, self.mean_se))


def pool(values: Sequence[float], errors: Sequence[float]) -> Pooled:
    """Random-effects mean across groups (DerSimonian-Laird)."""
    v, w = np.asarray(values, float), 1 / np.asarray(errors, float) ** 2
    fixed = (w * v).sum() / w.sum()
    excess = (w * (v - fixed) ** 2).sum() - (len(v) - 1)
    scale = w.sum() - (w**2).sum() / w.sum()
    between = max(0.0, excess / scale) if scale > 0 else 0.0
    w = 1 / (1 / w + between)
    return Pooled(
        float((w * v).sum() / w.sum()), float(w.sum() ** -0.5), float(between**0.5), len(v)
    )


def robust_spread(values: Array) -> float:
    """Standard deviation estimated from the median, so outliers barely matter."""
    return float(1.4826 * np.median(np.abs(values - np.median(values))))


def median_estimate(values: Sequence[float]) -> tuple[float, float]:
    """Median and its approximate standard error."""
    v = np.asarray(values, float)
    return float(np.median(v)), 1.2533 * robust_spread(v) / len(v) ** 0.5
