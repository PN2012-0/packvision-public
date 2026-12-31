"""Research cases: random orders and random mistakes in a 30 × 20 cm tray with one layer.

The same seed always makes the same cases. They are made like the saved run of 3,600 cases, but orders that only the
exact solver can pack (mostly at 95% full) can get another plan than they had there.
"""
import random
from time import perf_counter

from backend.explore.flat import Case, Check, Model, Rect, arrange
from backend.models import BoxType, Product
from backend.packing import heuristic
from backend.packing.geometry import make_item

W, H, PIECES, LOADED = 30, 20, 8, 5
FULLNESS = (60, 70, 80, 85, 90, 95)
EFFORT = 2  # of the exact solver, for one order
KINDS = ("random", "snug")  # snug: pushed against a wall or another item


class TooSlow(Exception):
    """No order of this fullness was ready in time."""


def make_case(seed: int, full: int, wrong: int, kind: str, n: int, check: Check, seconds: float = 30) -> Case:
    rng = random.Random(f"{seed}-{full}-{wrong}-{kind}-{n}")
    end = perf_counter() + seconds
    while True:
        plan = _order(rng, full, end)
        if loaded := _mistake(rng, plan[:LOADED], wrong, kind):
            case = Case(W, H, 10, tuple("ABCDEFGH"), plan, loaded, True)
            if not Model(case).check(plan, check).valid:
                raise AssertionError("The original plan is not valid.")
            return case


def _order(rng, full: int, end: float) -> tuple[Rect, ...]:
    """Eight items with sides of 4 to 13 cm whose total area is within 1% of the target, and that PackVision can pack."""
    size = (W * 10, H * 10, 100)
    tray = BoxType(id="tray", name="Tray", inner_mm=size, outer_mm=size, tare_g=0, max_load_g=100_000, price_cents=100, stock=1)
    while True:
        if perf_counter() > end:
            raise TooSlow
        sides = [(rng.randint(4, 13), rng.randint(4, 13)) for _ in range(PIECES)]
        if abs(sum(a * b for a, b in sides) / (W * H) - full / 100) > 0.01:
            continue
        items = [make_item(f"p{i}#1", Product(id=f"p{i}", name=f"Item {i}", size_mm=(a * 10, b * 10, 100), weight_g=100,
                                              keep_upright=True, shape="box")) for i, (a, b) in enumerate(sides)]
        if packed := heuristic.pack_all(items, tray):
            layout = [(p.at[0] // 10, p.at[1] // 10, p.size[0] // 10, p.size[1] // 10) for p in packed]
        else:
            empty = Case(W, H, 10, tuple("ABCDEFGH"), tuple((0, 0, a, b) for a, b in sides), (), True)
            layout = arrange(empty, set(), effort=EFFORT)[1]
        if layout:
            return tuple(sorted(layout, key=lambda r: (r[1], r[0])))


def _mistake(rng, placed: tuple[Rect, ...], wrong: int, kind: str) -> tuple[Rect, ...] | None:
    """Move `wrong` of the items to a free place that is not the planned one. None: there is no such place."""
    chosen = rng.sample(range(LOADED), wrong)
    now = {i: placed[i] for i in range(LOADED) if i not in chosen}
    for i in chosen:
        spots = []
        for w, h in {placed[i][2:], placed[i][:1:-1]}:
            for x in range(W - w + 1):
                for y in range(H - h + 1):
                    if (x, y, w, h) == placed[i]:
                        continue
                    if any(x < a + c and a < x + w and y < b + d and b < y + h for a, b, c, d in now.values()):
                        continue
                    if kind == "snug":
                        side = x == 0 or x + w == W or any((a + c == x or x + w == a) and y < b + d and b < y + h
                                                           for a, b, c, d in now.values())
                        end = y == 0 or y + h == H or any((b + d == y or y + h == b) and x < a + c and a < x + w
                                                          for a, b, c, d in now.values())
                        if not (side and end):
                            continue
                    spots.append((x, y, w, h))
        if not spots:
            return None
        now[i] = rng.choice(sorted(spots))
    return tuple(now[i] for i in range(LOADED))
