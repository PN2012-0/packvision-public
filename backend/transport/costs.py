"""Estimated cost of packing and delivery.

Box counts, empty space and trips are calculated from a verified plan. Every price is an
assumption that a person entered. The total is therefore an estimate, not a measurement.
"""
from collections.abc import Mapping, Sequence

from backend.models import BoxType, CostBreakdown, CostSettings, PackingPlan, Vehicle

MM3_PER_LITRE = 1_000_000


def cost_of(plans: Sequence[PackingPlan], boxes: Mapping[str, BoxType], vehicle: Vehicle, trips: int,
            distance_km: int, settings: CostSettings, typed: Sequence[BoxType] = ()) -> CostBreakdown:
    """`typed` holds one entry per box that was only counted: its contents, and so its filler, are unknown."""
    packed = [(boxes[b.box_type_id], b.placements) for p in plans for b in p.boxes]
    empty = sum(_product(box.inner_mm) - sum(_product(p.size_mm) for p in placements) for box, placements in packed)
    litres = empty / MM3_PER_LITRE
    parts = {
        "boxes_cents": sum(box.price_cents for box in [*(b for b, _ in packed), *typed]),
        "filler_cents": round(litres * settings.filler_cents_per_litre),
        "handling_cents": ((len(packed) + len(typed)) * settings.handling_cents_per_box
                           + sum(len(p) for _, p in packed) * settings.handling_cents_per_item),
        "vehicle_fixed_cents": trips * vehicle.fixed_cents,
        "distance_cents": trips * distance_km * vehicle.cents_per_km,
    }
    return CostBreakdown(**parts, total_cents=sum(parts.values()), filler_litres=round(litres, 2))


def _product(size) -> int:
    x, y, z = size
    return x * y * z
