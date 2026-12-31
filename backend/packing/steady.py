"""How steady an arrangement is, and how much work it takes to build. Used to choose between arrangements
that hold the same items. It never decides whether an arrangement is allowed: the verifier does that.

Forces while driving are the usual design values for road transport (EN 12195-1): cargo is pushed forward with
0.8 of its weight in hard braking, and sideways with 0.5 in a bend. In a vehicle, forward is towards x = 0.
"""
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cached_property

import numpy as np

from backend.packing.heuristic import MUCH_HEAVIER, WELL_SUPPORTED

BRAKING, BEND = 0.8, 0.5  # share of the weight
GAP_MM = 50  # a neighbour or wall this close holds a box
HIGH_MM, HEAVY_G = 1200, 15_000  # lifting more than this above chest height is hard work


@dataclass(frozen=True)
class Steady:
    """Corners nearest to and furthest from the origin, and weights. One row for each box."""
    low: np.ndarray
    high: np.ndarray
    weight: np.ndarray
    width: int  # of the space, along y

    @classmethod
    def of(cls, places: Sequence, width: int) -> "Steady":
        """`places` holds (corner, size, weight) for each box."""
        low = np.array([p[0] for p in places], np.int64).reshape(-1, 3)
        return cls(low, low + np.array([p[1] for p in places], np.int64).reshape(-1, 3),
                   np.array([p[2] for p in places], float), width)

    def _shared(self, axis: int) -> np.ndarray:
        low, high = self.low[:, axis], self.high[:, axis]
        return np.minimum(high[:, None], high) - np.maximum(low[:, None], low)

    @cached_property
    def _rests(self) -> np.ndarray:
        """rests[a, b]: a stands directly on b."""
        return (self.low[:, None, 2] == self.high[None, :, 2]) & (self._shared(0) > 0) & (self._shared(1) > 0)

    @cached_property
    def stacked(self) -> np.ndarray:
        return self.low[:, 2] > 0

    @cached_property
    def support(self) -> np.ndarray:
        """Share of each bottom that rests on something."""
        base = (self.high - self.low)[:, :2].prod(1)
        area = np.where(self._rests, self._shared(0) * self._shared(1), 0).sum(1)
        return np.where(self.stacked, area / base, 1.0)

    @cached_property
    def hangs_over(self) -> np.ndarray:
        return self.support < WELL_SUPPORTED

    @cached_property
    def _carried(self) -> np.ndarray:
        """carried[a, b]: b is a itself, or stands on a directly or through others."""
        found = np.eye(len(self.low), dtype=bool)
        for n in np.argsort(self.low[:, 2]):  # from the bottom up
            found[:, n] |= found[:, self._rests[n]].any(1)
        return found

    def _held(self, axis: int, side: int) -> np.ndarray:
        """held[a, b]: b stops a from moving to this side. The last column is the wall."""
        low, high = self.low[:, axis], self.high[:, axis]
        gap = low[:, None] - high if side < 0 else low - high[:, None]
        middle = (self.low[:, 2] + self.high[:, 2]) / 2
        beside = ((gap >= 0) & (gap <= GAP_MM) & (self._shared(1 - axis) > 0)
                  & (self.low[:, 2] < middle[:, None]) & (self.high[:, 2] >= middle[:, None]))
        wall = low <= GAP_MM if side < 0 else self.width - high <= GAP_MM
        return np.column_stack([beside, wall])

    @cached_property
    def tips(self) -> np.ndarray:
        """Boxes that could tip, together with everything on them, in hard braking or a sharp bend."""
        found = np.zeros(len(self.low), bool)
        weights = self._carried * self.weight
        total = weights.sum(1)
        middle = (self.low + self.high) / 2
        centre = weights @ middle / total[:, None]
        height = centre[:, 2] - self.low[:, 2]
        outside = np.column_stack([~self._carried, np.ones(len(self.low), bool)])
        for axis, side, push in ((0, -1, BRAKING), (1, -1, BEND), (1, 1, BEND)):
            near = np.maximum(self.low[:, None, axis], self.low[None, :, axis])
            far = np.minimum(self.high[:, None, axis], self.high[None, :, axis])
            if side < 0:
                edge = np.where(self.stacked, np.where(self._rests, near, np.iinfo(np.int64).max).min(1), self.low[:, axis])
            else:
                edge = np.where(self.stacked, np.where(self._rests, far, -1).max(1), self.high[:, axis])
            falls = push * height > side * (edge - centre[:, axis])
            held = self._held(axis, side)
            # The stack is held when something outside it stops one of its boxes at or above the middle.
            high_up = self._carried & (self.high[None, :, 2] >= centre[:, None, 2])
            stopped = ((high_up @ held) & outside).any(1)
            found |= falls & ~stopped
        return found

    @cached_property
    def slides(self) -> np.ndarray:
        """Stacked boxes with nothing in front of them: they can slide off in hard braking."""
        return self.stacked & ~self._held(0, -1).any(1)

    @cached_property
    def heavy_on_light(self) -> np.ndarray:
        """Boxes much heavier than a box they stand on."""
        return (self._rests & (self.weight[:, None] > MUCH_HEAVIER * self.weight)).any(1)

    @cached_property
    def hard_lifts(self) -> np.ndarray:
        return (self.low[:, 2] > HIGH_MM) & (self.weight > HEAVY_G)

    def off_centre(self) -> float:
        """How far the weight is from the middle of the width, as a share of the width. Right is positive."""
        return float(((self.low + self.high)[:, 1] / 2 @ self.weight) / self.weight.sum() / self.width - 0.5)

    def penalty(self, driving: bool = True) -> float:
        """Lower is better. The weights are a judgement: falling counts most, then effort."""
        if not len(self.low):
            return 0.0
        n = len(self.low)
        hang = (4 * self.hangs_over + 10 * (1 - self.support)).sum()
        lift = self.stacked.sum() + 2 * (self.low[:, 2] @ self.weight) / self.weight.sum() / 1000 * n
        found = hang + lift + 2 * self.heavy_on_light.sum()
        if driving:
            found += 5 * self.tips.sum() + 2 * self.slides.sum() + 3 * self.hard_lifts.sum() \
                + n * max(0.0, abs(self.off_centre()) - 0.05) * 5
        return float(found)
