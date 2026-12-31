"""Mistakes in a small box, in 3D: which blocks have to be lifted out so that everything fits.

The box is a grid of cubes. Every block is (x, y, z, length, width, height) in whole cubes; x, y and z are its corner
nearest the origin and z is up. The first blocks of the list already lie on the floor of the box, some of them in a wrong
place or rotated. The others still have to go in. A block that goes in may be rotated any way, on any of its sides. A
block that stays in the box stays as it lies. Nothing may hang over an empty space.

`solve` is exact and needs no time limit: it goes through every arrangement of these small boxes, first with 0 blocks
lifted out, then 1, then 2. Its answer does not come from PackVision's own correction feature, which gets the same case in
`ask_packvision`, so that the two can be compared.
"""
from dataclasses import dataclass, replace
from functools import cached_property, lru_cache
from itertools import combinations, permutations

from backend.explore.flat import Check
from backend.models import (BoxType, Order, OrderLine, PackedBox, PackingPlan, Placement, Product, RecoveryRequest, ScanItem,
                            ScanLayer, ScanReport, ScanSummary, Verification)
from backend.packing.geometry import ORIENTATIONS
from backend.replan import recover

Block = tuple[int, int, int, int, int, int]
Size = tuple[int, int, int]
CUBE_MM = 50
WEIGHT_G = 20  # one cube of light wood


@dataclass(frozen=True)
class Case:
    size: tuple[int, int, int]
    names: tuple[str, ...]
    plan: tuple[Block, ...]  # where every block belongs
    loaded: tuple[Block, ...]  # where the first blocks really are, on the floor
    rotate: bool = True  # False: a block only goes in the way the plan shows it

    @property
    def wrong(self) -> list[int]:
        return [i for i, b in enumerate(self.loaded) if b != self.plan[i]]

    def volume(self, i: int) -> int:
        _, _, _, a, b, c = self.plan[i]
        return a * b * c

    def cells(self, block: Block) -> int:
        """The cubes of the box that a block takes up, as a set of bits."""
        x, y, z, a, b, c = block
        length, width, _ = self.size
        return sum(1 << ((k * width + j) * length + i) for i in range(x, x + a) for j in range(y, y + b) for k in range(z, z + c))

    def ways(self, i: int) -> list[Size]:
        """The sizes along x, y and z that a block can have when it goes in: at most six."""
        size = self.plan[i][3:]
        return sorted(set(permutations(size))) if self.rotate else [size]

    def lies(self, i: int) -> Size:
        """How a block lies before it goes in: in the box, or outside the way the plan shows it."""
        return (self.loaded if i < len(self.loaded) else self.plan)[i][3:]

    def spots(self, i: int) -> list[Block]:
        """Every place of a block inside the box, every way round."""
        return [(x, y, z, a, b, c) for a, b, c in self.ways(i) for z in range(self.size[2] - c + 1)
                for y in range(self.size[1] - b + 1) for x in range(self.size[0] - a + 1)]

    @cached_property
    def starting_at(self) -> tuple[tuple[tuple[Block, int], ...], ...]:
        """For every cube of the box, counted from the bottom up: which block can have its corner there, and its cubes."""
        length, width, height = self.size
        found: list[list] = [[] for _ in range(length * width * height)]
        for i in range(len(self.plan)):
            for spot in self.spots(i):
                found[(spot[2] * width + spot[1]) * length + spot[0]].append((i, spot, self.cells(spot)))
        return tuple(tuple(f) for f in found)


@dataclass(frozen=True)
class Answer:
    moved: tuple[int, ...]  # blocks that have to be lifted out
    layout: tuple[Block, ...]  # where everything ends up
    rotated: tuple[int, ...]  # blocks that go in another way round than they lie now
    distance: int  # cubes sideways, to the front or back, and up, for all lifted blocks together
    ruled_out: int  # smaller choices of blocks, none of which is enough


def legal(case: Case) -> bool:
    """Every loaded block lies on the floor inside the box, on one of its sides, and nothing overlaps."""
    if any(sorted(b[3:]) != sorted(p[3:]) for b, p in zip(case.loaded, case.plan)):
        return False
    inside = all(min(b[:3]) >= 0 and b[2] == 0 and all(b[a] + b[a + 3] <= case.size[a] for a in (0, 1, 2)) for b in case.loaded)
    return inside and not any(case.cells(a) & case.cells(b) for a, b in combinations(case.loaded, 2))


def arrange(case: Case, moved: frozenset[int] = frozenset()) -> tuple[tuple[int, int], tuple[Block, ...]] | None:
    """The arrangement that rotates the fewest blocks and then has the shortest way for the blocks in `moved`, while the
    other loaded blocks stay. With it: how many are rotated, and the way. None: impossible.

    The search looks at the first empty cube, counted from the bottom up. Either a block starts there, or it stays empty.
    Then everything above it stays empty too, because nothing may hang over an empty space. So nothing is missed.
    """
    length, width, height = case.size
    floor = length * width
    start = 0
    for i, b in enumerate(case.loaded):
        if i not in moved:
            start |= case.cells(b)
    waiting = (*sorted(moved), *range(len(case.loaded), len(case.plan)))
    whole = (1 << floor * height) - 1

    @lru_cache(None)
    def best(filled: int, left: tuple[int, ...], spare: int):
        """`filled` includes the cubes that stay empty; `spare` is how many more may stay empty."""
        if not left:
            return (0, 0), ()
        cube = (~filled & whole & -(~filled & whole)).bit_length() - 1
        found = None
        for i, spot, cells in case.starting_at[cube]:
            if i not in left or cells & filled:
                continue
            rest = best(filled | cells, tuple(j for j in left if j != i), spare)
            if rest is not None:
                far = sum(abs(spot[a] - case.loaded[i][a]) for a in (0, 1, 2)) if i < len(case.loaded) else 0
                cost = rest[0][0] + (spot[3:] != case.lies(i)), rest[0][1] + far
                if found is None or cost < found[0]:
                    found = cost, ((i, spot), *rest[1])
        column = range(cube, floor * height, floor)
        if len(column) <= spare:
            rest = best(filled | sum(1 << c for c in column), left, spare - len(column))
            if rest is not None and (found is None or rest[0] < found[0]):
                found = rest
        return found

    result = best(start, waiting, floor * height - start.bit_count() - sum(case.volume(i) for i in waiting))
    if result is None:
        return None
    at = dict(enumerate(case.loaded)) | dict(result[1])
    return result[0], tuple(at[i] for i in range(len(case.plan)))


def solve(case: Case) -> Answer:
    """The fewest blocks to lift out. If several choices are as small, one with fewer rightly placed blocks wins, then one
    that rotates fewer blocks, then the shortest way.

    With every wrong block out the plan itself fits, so the search always ends.
    """
    smaller = 0
    for count in range(len(case.wrong) + 1):
        choices = [frozenset(c) for c in combinations(range(len(case.loaded)), count)]
        fitting = [(len(c - set(case.wrong)), found, sorted(c)) for c in choices if (found := arrange(case, c))]
        if fitting:
            _, ((_, far), layout), moved = min(fitting, key=lambda f: (f[0], f[1][0]))
            stay = set(range(len(case.loaded))) - set(moved)
            rotated = tuple(i for i, b in enumerate(layout) if i not in stay and b[3:] != case.lies(i))
            return Answer(tuple(moved), layout, rotated, far, smaller)
        smaller += len(choices)
    raise AssertionError("The original plan does not fit.")


def homeless(case: Case) -> list[int]:
    """Waiting blocks that have no free place at all, at any height and any way round, while the loaded blocks stay. An easy reason to see."""
    taken = sum(case.cells(b) for b in case.loaded)
    return [i for i in range(len(case.loaded), len(case.plan)) if all(case.cells(s) & taken for s in case.spots(i))]


def simple_methods(case: Case) -> dict[str, int]:
    """How many blocks each simple method lifts out. All of them know which blocks are wrong. `no_rotation` puts every block
    in the way the plan shows it, and is the fewest for that rule."""
    out: set[int] = set()
    for i in sorted(case.wrong, key=lambda i: (case.volume(i), i)):  # the smallest wrong block first
        if arrange(case, frozenset(out)):
            break
        out.add(i)
    return {"no_rotation": len(solve(replace(case, rotate=False)).moved), "empty": len(case.loaded) if case.wrong else 0, "follow_plan": len(case.wrong), "one_by_one": len(out)}


class Model:
    """The same case in PackVision's own terms: a box, products and a packing plan, in millimetres."""

    def __init__(self, case: Case):
        self.case = case
        size = tuple(n * CUBE_MM for n in case.size)
        self.boxes = {"box": BoxType(id="box", name="Box", inner_mm=size, outer_mm=size, tare_g=0, max_load_g=100_000,
                                     price_cents=0, stock=1)}
        self.products = {f"p{i}": Product(
            id=f"p{i}", name=n, size_mm=tuple(v * CUBE_MM for v in b[3:]), weight_g=WEIGHT_G * case.volume(i),
            shape="box") for i, (n, b) in enumerate(zip(case.names, case.plan))}
        self.order = Order(id="o", lines=[OrderLine(product_id=p, quantity=1) for p in self.products])

    def orientation(self, i: int, size: Size) -> str:
        sides = dict(zip("lwh", self.case.plan[i][3:]))
        return next(o for o in ORIENTATIONS if tuple(sides[c] for c in o) == tuple(size))

    def packing_plan(self, layout) -> PackingPlan:
        order = sorted(range(len(layout)), key=lambda i: (layout[i][2], i))  # from the bottom up
        return PackingPlan(id="plan", order_id="o", method="heuristic", boxes=[PackedBox(box_type_id="box", placements=[
            Placement(item_id=f"p{i}#1", position_mm=tuple(v * CUBE_MM for v in layout[i][:3]),
                      size_mm=tuple(v * CUBE_MM for v in layout[i][3:]), orientation=self.orientation(i, layout[i][3:]), step=n)
            for n, i in enumerate(order, 1)])])

    def check(self, layout, check: Check) -> Verification:
        return check(self.packing_plan(layout), self.order, self.products, self.boxes)


def ask_packvision(case: Case, check: Check, seconds: float = 8) -> int | None:
    """How many blocks the correction feature for real boxes lifts out. None: it found no answer.

    A photo cannot show that an item lies on another side, so the feature is told how every block lies: the plan it gets
    has the blocks in the box the way round they really are.
    """
    if not case.wrong:
        return 0
    model = Model(case)
    ids = [f"p{i}#1" for i in range(len(case.plan))]
    items = [ScanItem(item_id=ids[i], status="misplaced" if i in case.wrong else "correct", uncertainty_mm=0, angle_deg=0,
                      seen_mm=((x + a / 2) * CUBE_MM, (y + b / 2) * CUBE_MM), turned=False, level_ok=True, confidence=1)
             for i, (x, y, _, a, b, _) in enumerate(case.loaded)]
    items += [ScanItem(item_id=i, status="uncertain", confidence=0) for i in ids[len(items):]]
    n = len(case.loaded)
    report = ScanReport(id="s", plan_id="plan", box_index=0, layer=0, items=items, created_at="", source="simulated",
                        markers_seen=[], reference_seen=[], fit_error_mm=0, camera_height_mm=(900, 900))
    scan = ScanSummary(plan_id="plan", box_index=0, status="errors", message="", items=items, latest=report,
                       layers=[ScanLayer(index=0, z_mm=0, item_ids=ids[:n], scanned=True),
                               ScanLayer(index=1, z_mm=0, item_ids=ids[n:], scanned=False)])
    told = [(*b[:3], *case.lies(i)) for i, b in enumerate(case.plan)]
    moves, fixed = recover(model.packing_plan(told), 0, model.boxes["box"], model.products, scan, RecoveryRequest(),
                           lambda p: check(p, model.order, model.products, model.boxes), "r", "new", seconds=seconds)
    return None if fixed is None else sum(m.action == "remove" for m in moves.moves)
