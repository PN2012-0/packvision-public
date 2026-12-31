"""Choose cartons and trips together, so that cartons plus trips cost the least.

Small cases only: every combination of cartons is tried, and for each one the smallest number of trips is worked out
exactly. Cartons stand on the floor in one layer and may be turned. Lengths are whole numbers in any one unit.
"""
from dataclasses import dataclass
from functools import cache
from itertools import combinations, product

Spot = tuple[int, int, int, int]  # x, y, length, width


@dataclass(frozen=True)
class Carton:
    name: str
    length: int
    width: int
    price_cents: int


@dataclass(frozen=True)
class Combination:
    choice: tuple[int, ...]  # the carton of each order
    cartons_cents: int
    trips: tuple[tuple[tuple[int, Spot], ...], ...] | None  # each trip: (order, place). None: a carton is too large


def combinations_of(orders: int, cartons: list[Carton], floor: tuple[int, int]) -> list[Combination]:
    found = []
    for choice in product(range(len(cartons)), repeat=orders):
        sizes = tuple((cartons[c].length, cartons[c].width) for c in choice)
        found.append(Combination(choice, sum(cartons[c].price_cents for c in choice), fewest_trips(sizes, floor)))
    return found


def fewest_trips(sizes: tuple[tuple[int, int], ...], floor: tuple[int, int]):
    """Split the cartons over as few trips as possible. Tries every way to fill the trip of the first carton left."""

    @cache
    def split(left: tuple[int, ...]):
        if not left:
            return ()
        best = None
        first, others = left[0], left[1:]
        for count in range(len(others), -1, -1):
            for more in combinations(others, count):
                together = (first, *more)
                places = one_trip(tuple(sizes[i] for i in together), floor)
                if places is None:
                    continue
                rest = split(tuple(i for i in others if i not in more))
                if rest is not None and (best is None or 1 + len(rest) < len(best)):
                    best = (tuple(zip(together, places)), *rest)
        return best

    return split(tuple(range(len(sizes))))


@cache
def one_trip(sizes: tuple[tuple[int, int], ...], floor: tuple[int, int]) -> tuple[Spot, ...] | None:
    """Places for these cartons on one floor, or None if there are none.

    Any arrangement can be pushed left and down until every carton touches something. So a carton's corner only has to
    be tried at 0 or at the edge of another carton. Every order of placing is tried, so None is a proof.
    """
    if sum(a * b for a, b in sizes) > floor[0] * floor[1]:
        return None

    def place(done: dict[int, Spot]):
        if len(done) == len(sizes):
            return done
        for i in range(len(sizes)):
            if i in done:
                continue
            for a, b in {sizes[i], sizes[i][::-1]}:
                for x in {0, *(q[0] + q[2] for q in done.values())}:
                    for y in {0, *(q[1] + q[3] for q in done.values())}:
                        if x + a <= floor[0] and y + b <= floor[1] and not any(
                                x < q[0] + q[2] and q[0] < x + a and y < q[1] + q[3] and q[1] < y + b for q in done.values()):
                            if full := place({**done, i: (x, y, a, b)}):
                                return full
        return None

    found = place({})
    return tuple(found[i] for i in range(len(sizes))) if found else None
