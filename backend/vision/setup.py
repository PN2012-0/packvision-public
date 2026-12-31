"""Which marker goes where, and which items are loaded at each scan."""
from backend.models import MarkerMap, PackingPlan, Placement, ScanLayer, ScanSetup

REFERENCE_IDS = (0, 1, 2, 3)  # around the opening, anticlockwise from the origin corner
FIRST_ITEM_ID = 4
AXIS_OF_SIDE = {"l": "x", "w": "y", "h": "z"}
QUIET = 1.5  # printed label size compared with the black square


def label_for(marker_id: int, p: Placement) -> MarkerMap:
    """A marker on top of the item as planned, its top edge towards the back (+y) of the box."""
    return MarkerMap(marker_id=marker_id, item_id=p.item_id, face=f"+{AXIS_OF_SIDE[p.orientation[2]]}",
                     top_edge=p.orientation[1])


def default_setup(plan: PackingPlan) -> ScanSetup:
    placements = [p for b in plan.boxes for p in sorted(b.placements, key=lambda p: p.step)]
    smallest = min((min(p.size_mm[:2]) for p in placements), default=60)
    return ScanSetup(id=plan.id, marker_mm=max(20, min(40, int(smallest / QUIET))),
                     markers=[label_for(FIRST_ITEM_ID + n, p) for n, p in enumerate(placements)])


def setup_problems(setup: ScanSetup, plan: PackingPlan) -> list[str]:
    """Reasons why a marker map cannot be used."""
    items = {p.item_id for b in plan.boxes for p in b.placements}
    problems = []
    ids = [m.marker_id for m in setup.markers]
    if len(set(ids)) < len(ids):
        problems.append("Each marker number can be used only once.")
    if set(ids) & set(REFERENCE_IDS):
        problems.append("Markers 0 to 3 are kept for the corners of the box.")
    if unknown := sorted({m.item_id for m in setup.markers} - items):
        problems.append(f"Not in this plan: {', '.join(unknown)}.")
    if any(m.top_edge == {v: k for k, v in AXIS_OF_SIDE.items()}[m.face[1]] for m in setup.markers):
        problems.append("A marker's top edge cannot point out of the side it is on.")
    return problems


def layers(placements: list[Placement]) -> list[ScanLayer]:
    """Items that stand at one height form a layer. Lower layers are loaded first."""
    heights = sorted({p.position_mm[2] for p in placements})
    return [ScanLayer(index=n, z_mm=z, scanned=False,
                      item_ids=[p.item_id for p in sorted(placements, key=lambda p: p.step)
                                if p.position_mm[2] == z])
            for n, z in enumerate(heights)]
