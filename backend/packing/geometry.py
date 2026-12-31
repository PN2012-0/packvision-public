"""Types shared by the packing algorithms."""
from dataclasses import dataclass
from itertools import permutations

from backend.models import BoxType, Placement, Product
from backend.models.strength import product_carries_g

ORIENTATIONS = tuple("".join(p) for p in permutations("lwh"))


@dataclass(frozen=True)
class Item:
    id: str
    size: tuple[int, int, int]
    weight: int
    fragile: bool
    options: tuple[tuple[str, tuple[int, int, int]], ...]  # (orientation, size along x, y, z)
    max_on_top: tuple[int, ...] | int | None = None  # total weight that may stand on it, directly or
    # through others: one number, or one for each option. None: no limit

    def limit_for(self, size: tuple[int, int, int]) -> int | None:
        """The limit when it is placed with this size along x, y, z."""
        if not isinstance(self.max_on_top, tuple):
            return self.max_on_top
        return next(m for (_, s), m in zip(self.options, self.max_on_top) if s == size)

    @property
    def limit(self) -> int | None:
        """The limit in its strongest position."""
        return max(self.max_on_top) if isinstance(self.max_on_top, tuple) else self.max_on_top

    @property
    def top_layer(self) -> bool:
        """Better packed late, so that it ends up on top."""
        return self.fragile or self.limit is not None and self.limit < self.weight

    @property
    def volume(self) -> int:
        return self.size[0] * self.size[1] * self.size[2]


@dataclass(frozen=True)
class Placed:
    item: Item
    orientation: str
    at: tuple[int, int, int]
    size: tuple[int, int, int]


def make_item(item_id: str, product: Product) -> Item:
    sides = dict(zip("lwh", product.size_mm))
    options = {}
    for name in ORIENTATIONS:
        if product.keep_upright and name[2] != "h" or not product.allow_rotation and name != "lwh":
            continue
        options.setdefault(tuple(sides[c] for c in name), name)  # skip equal-sided repeats
    return Item(item_id, product.size_mm, product.weight_g, product.fragile,
                tuple((name, size) for size, name in options.items()),
                tuple(product_carries_g(product, x, y) for x, y, _ in options))


def fits_alone(item: Item, box: BoxType) -> bool:
    return item.weight <= box.max_load_g and any(
        all(s <= limit for s, limit in zip(size, box.inner_mm)) for _, size in item.options)


def volume(box: BoxType) -> int:
    x, y, z = box.inner_mm
    return x * y * z


def cannot_hold(items: list[Item], box: BoxType) -> bool:
    """True only when it is certain that the box cannot hold all the items."""
    return (sum(i.volume for i in items) > volume(box)
            or sum(i.weight for i in items) > box.max_load_g
            or not all(fits_alone(i, box) for i in items))


def to_placements(placed: list[Placed]) -> list[Placement]:
    """Number the loading steps from the bottom up, so nothing goes in under another item."""
    ordered = sorted(placed, key=lambda p: (p.at[2], p.at[1], p.at[0]))
    return [Placement(item_id=p.item.id, position_mm=p.at, size_mm=p.size,
                      orientation=p.orientation, step=n) for n, p in enumerate(ordered, 1)]
