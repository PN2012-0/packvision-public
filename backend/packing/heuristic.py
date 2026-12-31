"""Fast packer. Lowers items into the box one at a time from above.

Each item is tried at corners formed by the walls and the items already placed, in every
allowed orientation, and rests on whatever is below it. Several item orders and placement
rules are tried. Failing to find a layout proves nothing.
"""
import random
from collections.abc import Mapping, Sequence
from typing import Literal

import numpy as np

from backend.models import BoxType, Vehicle
from backend.packing.geometry import Item, Placed

Careful = Literal["no", "a little", "when possible", "always"]
WELL_SUPPORTED = 0.95  # share of the bottom that rests on something
MUCH_HEAVIER = 1.5  # careful packing puts nothing on an item that is lighter by this factor
FULL_GRID = 900  # above this many corner pairs, use only corners next to items
VEHICLE_GRID = 400  # lower, because vehicles hold more

ORDERS = (
    lambda i: (i.top_layer, -i.volume),
    lambda i: (i.top_layer, -max(i.size), -i.volume),
    lambda i: (i.top_layer, -max(s[0] * s[1] for _, s in i.options)),
    lambda i: (i.top_layer, -min(i.size), -i.volume),
    lambda i: (-i.weight, -i.volume),
)
# Placement rules: which free position is best. Columns are x, y, z, x end, y end, z end.
RULES = ((5, 2, 1, 0), (2, 5, 0, 1), (3, 5, 1, 0), (4, 5, 0, 1))


def attempts_for(count: int) -> int:
    return 60 if count <= 20 else 20 if count <= 60 else 6


def pack_all(items: list[Item], box: BoxType, start: Sequence[Placed] = ()) -> list[Placed] | None:
    """A layout holding every item, or None if no attempt found one.

    Items in `start` are already in the box and stay where they are.
    """
    for order, rule in _attempts(items):
        placed = _fill(order, box, rule, stop_on_failure=True, start=start)
        if placed is not None:
            return placed
    return None


def pack_once(order: Sequence[Item], box: BoxType, rule, careful: Careful) -> list[Placed] | None:
    """One pass in exactly this order. None if an item does not fit."""
    return _fill(order, box, rule, stop_on_failure=True, careful=careful)


def pack_most(items: list[Item], box: BoxType) -> list[Placed]:
    """The layout that uses the most volume, leaving out items that do not fit."""
    best, best_volume = [], 0
    for order, rule in _attempts(items, limit=8):
        placed = _fill(order, box, rule, stop_on_failure=False)
        used = sum(p.item.volume for p in placed)
        if used > best_volume:
            best, best_volume = placed, used
    return best


def _attempts(items: list[Item], limit: int = 1000):
    count = min(limit, attempts_for(len(items)))
    plain = [(sorted(items, key=key), rule) for key in ORDERS for rule in RULES]
    yield from plain[:count]
    rng = random.Random(0)  # fixed seed: the same order always gives the same plan
    for n in range(count - len(plain)):
        shuffled = sorted(items, key=lambda i: (i.top_layer, -i.volume * rng.uniform(0.4, 1.6)))
        yield shuffled, RULES[n % len(RULES)]


def fill(order: Sequence[Item], box: BoxType | Vehicle, rule, clear_path: bool,
         start: Sequence[Placed] = (), group_of: Mapping[str, str] | None = None,
         careful: Careful = "no") -> list[Placed]:
    """One pass in exactly this order, leaving out what does not fit.

    `careful` "always" puts an item only on the floor or where nearly its whole bottom rests on items that are
    not much lighter. "when possible" takes the best supported place there is, and
    "a little" only avoids places where a third or more would hang over.

    With `group_of` (item id -> group), items of one group must follow each other in `order`. When one
    of them does not fit, the whole group is left out."""
    return _fill(order, box, rule, stop_on_failure=False, clear_path=clear_path, start=start, group_of=group_of,
                 careful=careful)


def _fill(order: Sequence[Item], box: BoxType | Vehicle, rule, stop_on_failure: bool,
          start: Sequence[Placed] = (), clear_path: bool = False,
          group_of: Mapping[str, str] | None = None, careful: Careful = "no") -> list[Placed] | None:
    placed: list[Placed] = list(start)
    low = np.empty((len(order) + len(placed), 3), np.int64)
    high = np.empty((len(order) + len(placed), 3), np.int64)
    for n, p in enumerate(placed):
        low[n], high[n] = p.at, [a + s for a, s in zip(p.at, p.size)]
    load = _Load(len(low))
    weights = np.array([p.item.weight for p in placed] + [0] * len(order), np.int64)
    for n, p in sorted(enumerate(placed), key=lambda e: e[1].at[2]):
        load.add(n, p, low, high, range(len(placed)))
    weight = sum(p.item.weight for p in placed)
    failed: set = set()  # shapes that did not fit; the box only gets fuller
    group, dropped, before = None, None, None
    for item in order:
        if group_of and group_of[item.id] != group:
            group = group_of[item.id]
            before = len(placed), weight, load.copy(), set(failed)
        if group is not None and group == dropped:
            continue
        shape = (item.options, item.weight if load.limited or careful != "no" else 0)
        spot = None
        if weight + item.weight <= box.max_load_g and shape not in failed:
            n = len(placed)
            spot = _best_spot(item, box, placed, low[:n], high[:n], rule, clear_path,
                              load.full(item.weight, n), careful,
                              item.weight > MUCH_HEAVIER * weights[:n])
            if spot is None:
                failed.add(shape)
        if spot is None:
            if stop_on_failure:
                return None
            if group is not None:  # take out what was already placed of this group
                count, weight, load, failed = before
                del placed[count:]
                dropped = group
            continue
        low[len(placed)] = spot.at
        high[len(placed)] = [a + s for a, s in zip(spot.at, spot.size)]
        weights[len(placed)] = item.weight
        placed.append(spot)
        load.add(len(placed) - 1, spot, low, high, range(len(placed)))
        weight += item.weight
    return placed


class _Load:
    """The weight each item carries. Every item below counts the full weight of what stands on it."""

    def __init__(self, size: int):
        self.room = np.full(size, np.inf)
        self.below = np.zeros((size, size), bool)  # below[a, b]: a stands on b, directly or through others
        self.limited = False

    def copy(self) -> "_Load":
        same = _Load(0)
        same.room, same.below, same.limited = self.room.copy(), self.below.copy(), self.limited
        return same

    def add(self, n: int, p: Placed, low, high, others) -> None:
        limit = p.item.limit_for(p.size)
        if limit is not None:
            self.limited = True
            self.room[n] = limit
        count = len(others)
        a, b = low[:count], high[:count]
        contact = ((b[:, 2] == low[n, 2]) & (a[:, 0] < high[n, 0]) & (b[:, 0] > low[n, 0])
                   & (a[:, 1] < high[n, 1]) & (b[:, 1] > low[n, 1]))
        contact[n] = False
        self.below[n, :count] = contact | self.below[:count, :count][contact].any(0)
        self.room[self.below[n]] -= p.item.weight

    def full(self, weight: int, count: int) -> np.ndarray:
        """Items that nothing of this weight may be put on."""
        tight = self.room[:count] < weight
        return tight | self.below[:count, :count][:, tight].any(1)


def _corners(low: np.ndarray, high: np.ndarray, most: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The x values, the y values, and the pairs of their positions to try."""
    xs, ys = np.unique(np.append(high[:, 0], 0)), np.unique(np.append(high[:, 1], 0))
    if len(xs) * len(ys) <= most:
        return xs, ys, np.stack(np.meshgrid(np.arange(len(xs)), np.arange(len(ys))), -1).reshape(-1, 2)
    zero = np.zeros(len(low), np.int64)
    pairs = [(high[:, 0], low[:, 1]), (low[:, 0], high[:, 1]), (high[:, 0], zero),
             (zero, high[:, 1]), (high[:, 0], high[:, 1])]
    points = np.concatenate([np.stack(p, -1) for p in pairs] + [[[0, 0]]])
    xs, ys = np.unique(points[:, 0]), np.unique(points[:, 1])
    codes = np.unique(np.searchsorted(xs, points[:, 0]) * len(ys) + np.searchsorted(ys, points[:, 1]))
    return xs, ys, np.stack(np.divmod(codes, len(ys)), -1)


def _best_spot(item: Item, box: BoxType | Vehicle, placed: list[Placed], low, high, rule,
               clear_path: bool, full: np.ndarray, careful: Careful = "no", light: np.ndarray | None = None) -> Placed | None:
    xs, ys, pairs = _corners(low, high, VEHICLE_GRID if clear_path else FULL_GRID)
    tops = high[:, 2]
    rows, names = [], []
    for orientation, (dx, dy, dz) in item.options:
        at = pairs[(xs[pairs[:, 0]] + dx <= box.inner_mm[0]) & (ys[pairs[:, 1]] + dy <= box.inner_mm[1])]
        if not len(at) or dz > box.inner_mm[2]:
            continue
        z = np.zeros(len(at), np.int64)
        good = steady = np.ones(len(at), bool)
        risk = z
        if placed:
            # Work with every x and every y once, then combine them for each pair.
            over_x = (xs[:, None] < high[:, 0]) & (xs[:, None] + dx > low[:, 0])
            over_y = (ys[:, None] < high[:, 1]) & (ys[:, None] + dy > low[:, 1])
            over = over_x[at[:, 0]] & over_y[at[:, 1]]
            z = (over * tops).max(1)
            low_enough = z + dz <= box.inner_mm[2]
            at, z, over = at[low_enough], z[low_enough], over[low_enough]
            contact = over & (tops == z[:, None])
            good = ~(contact & full).any(1)
            centred_x = (2 * xs[:, None] + dx > 2 * low[:, 0]) & (2 * xs[:, None] + dx < 2 * high[:, 0])
            centred_y = (2 * ys[:, None] + dy > 2 * low[:, 1]) & (2 * ys[:, None] + dy < 2 * high[:, 1])
            steady = (z == 0) | (contact & centred_x[at[:, 0]] & centred_y[at[:, 1]]).any(1)
            risk = np.zeros(len(at), np.int64)
            if careful != "no":
                wide = np.minimum(xs[:, None] + dx, high[:, 0]) - np.maximum(xs[:, None], low[:, 0])
                deep = np.minimum(ys[:, None] + dy, high[:, 1]) - np.maximum(ys[:, None], low[:, 1])
                row, n = np.nonzero(contact)
                held = np.bincount(row, wide[at[row, 0], n] * deep[at[row, 1], n], len(at))
                share = np.where(z == 0, 1, held / (dx * dy))
                risk = (share < WELL_SUPPORTED) * (1 + np.floor((1 - share) * 5).astype(np.int64)) + (contact & light).any(1)
                if careful == "a little":
                    risk = np.maximum(risk - 2, 0)
                if careful == "always":
                    good &= risk == 0
            if clear_path:
                # The door is at the far end of x: nothing may stand between it and this place.
                beyond = (high[:, 0] > xs[:, None] + dx)[at[:, 0]] & over_y[at[:, 1]]
                good &= ~(beyond & (z[:, None] < tops) & (z[:, None] + dz > low[:, 2])).any(1)
        x, y = xs[at[:, 0]], ys[at[:, 1]]
        columns = np.stack([x, y, z, x + dx, y + dy, z + dz, steady, risk], 1)[good]
        rows.append(columns)
        names += [(orientation, (dx, dy, dz))] * len(columns)
    if not names:
        return None
    table = np.concatenate(rows)
    for k in np.lexsort([table[:, c] for c in reversed((7, *rule))]):
        x, y, z = map(int, table[k, :3])
        orientation, size = names[k]
        if table[k, 6] or _steady_on_several(x, y, z, size, low, high):
            return Placed(item, orientation, (x, y, z), size)
    return None


def _steady_on_several(x: int, y: int, z: int, size, low, high) -> bool:
    """True if the centre is strictly inside the convex hull of all the contact areas."""
    points = set()
    for (ax, ay, _), (bx, by, bz) in zip(low.tolist(), high.tolist()):
        x1, x2, y1, y2 = max(x, ax), min(x + size[0], bx), max(y, ay), min(y + size[1], by)
        if bz == z and x1 < x2 and y1 < y2:
            points |= {(2 * px, 2 * py) for px in (x1, x2) for py in (y1, y2)}
    hull = _hull(sorted(points))
    c = (2 * x + size[0], 2 * y + size[1])
    return len(hull) > 2 and all(_turn(a, b, c) > 0 for a, b in zip(hull, hull[1:] + hull[:1]))


def _turn(a, b, c) -> int:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _hull(points: list) -> list:
    """Corners of the convex hull, anticlockwise (Andrew's monotone chain)."""
    halves = []
    for sequence in (points, points[::-1]):
        half: list = []
        for p in sequence:
            while len(half) > 1 and _turn(half[-2], half[-1], p) <= 0:
                half.pop()
            half.append(p)
        halves += half[:-1]
    return halves
