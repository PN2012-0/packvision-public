"""How much weight an item or a closed box can carry on top. Used by the planner and by the checker.

The figures below are cautious starting values, not measurements of real products:
- an item may be pressed with a fixed pressure on its top. A fragile item gets a tenth of the pressure.
- only part of the top touches what stands on it when the item is not flat, such as a bottle or a ball.
- a carton follows the short McKee formula for new single-wall board, divided by a safety factor
  for damp, time, handling and stacking that is not perfectly aligned.
"""
from math import sqrt

from backend.models import BoxType, Product

G = 9.80665
NORMAL_PA = 10_000  # about 100 kg on a flat surface of 1 m x 0.1 m
FRAGILE_PA = 1_000
# Share of the top, in percent, that can carry something.
FLAT_TOP = {"box": 100, "book": 100, "can": 78, "tube": 60, "mug": 60, "plate": 60, "bag": 60, "lamp": 20,
            "bottle": 10, "ball": 10}

EDGE_CRUSH_N_PER_M = 5_600  # common board, "32 ECT"
BOARD_M = 0.004
SAFETY = 5
SAFETY_FRAGILE = 10


def product_carries_g(product: Product, x_mm: int, y_mm: int) -> int:
    """The most weight that may stand on an item, for the size of the side that is on top."""
    pressure = FRAGILE_PA if product.fragile else NORMAL_PA
    return int(pressure * FLAT_TOP[product.shape] * x_mm * y_mm / (100 * 1000 * G))


def box_carries_g(box: BoxType, fragile: bool) -> int:
    """The most weight that may stand on a closed box. A limit entered for the box wins over the formula."""
    if box.max_on_top_g is not None:
        return box.max_on_top_g
    around = 2 * (box.outer_mm[0] + box.outer_mm[1]) / 1000
    newton = 5.874 * EDGE_CRUSH_N_PER_M * sqrt(BOARD_M * around)
    return int(newton / G * 1000 / (SAFETY_FRAGILE if fragile else SAFETY))
