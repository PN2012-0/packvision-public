"""Compare one photo of the open box with the plan.

What a photo can show: which markers are visible, and where they are if each item stands at
its planned height. What it cannot show is reported as uncertain, never as an error:
hidden items, unreadable markers and offsets smaller than the measurement error.
"""
from collections.abc import Mapping
from dataclasses import dataclass

import cv2
import numpy as np

from backend.models import BoxType, PackingPlan, Placement, ScanItem, ScanLayer, ScanSetup, ScanSummary, ScanReport
from backend.vision import markers
from backend.vision.camera import Calibration, calibrate, marker_corners
from backend.vision.setup import AXIS_OF_SIDE, QUIET, REFERENCE_IDS, layers

ERRORS = ("missing", "misplaced", "wrong_orientation", "unexpected")
DEFINITE = ("correct", *ERRORS)
SMALLEST_MARKER_PX = 24
OPENING_MARGIN_MM = 15
UNKNOWN_SIZE_MM = 200  # assumed for something that is not in the plan


@dataclass
class Seen:
    item: ScanItem
    centre: np.ndarray  # if it stands at its planned height
    solids: list[tuple[np.ndarray, np.ndarray]]  # space it may fill, given that height is not measured


def analyze(image: np.ndarray, setup: ScanSetup, plan: PackingPlan, box_index: int, box: BoxType, layer: int,
            colors: Mapping[str, str], report_id: str, created_at: str, source: str,
            stages: list[list[str]] | None = None) -> ScanReport:
    """`image` is BGR. `colors` maps item ids to #rrggbb. `stages` lists the items of each
    layer when they are not simply those at one height. Raises CalibrationError."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    grouped: dict[int, list[np.ndarray]] = {}
    for marker_id, corners in markers.find(gray, precise=True):
        grouped.setdefault(marker_id, []).append(corners)
    single = {i: c[0] for i, c in grouped.items() if len(c) == 1}
    twice = {i for i, c in grouped.items() if len(c) > 1}
    warnings = [f"Marker {i} is in the photo {len(grouped[i])} times, so it was not used." for i in sorted(twice)]

    references = {i: single[i] for i in REFERENCE_IDS if i in single}
    height, width = gray.shape
    view = calibrate(references, setup, box.inner_mm, (width, height))
    if len(references) == 3:
        warnings.append("One corner marker could not be read, so positions are less certain.")
    if view.best.camera[0] < 0 or view.best.camera[0] > box.inner_mm[0] \
            or view.best.camera[1] < 0 or view.best.camera[1] > box.inner_mm[1]:
        warnings.append("The camera is not above the box opening. Items near the sides may be hidden.")

    placements = plan.boxes[box_index].placements
    stages = stages or [s.item_ids for s in layers(placements)]
    loaded = {i for stage in stages[:layer + 1] for i in stage}
    of_item: dict[str, list] = {}
    for m in setup.markers:
        of_item.setdefault(m.item_id, []).append(m)

    seen: dict[str, Seen] = {}
    results: list[ScanItem] = []
    beside: set[str] = set()
    for p in placements:
        for m in sorted(of_item.get(p.item_id, []), key=lambda m: m.face[1] != AXIS_OF_SIDE[p.orientation[2]]):
            if m.marker_id not in single:
                continue
            corners = single[m.marker_id]
            if not _through_opening(view, corners, box):
                beside.add(p.item_id)
                continue
            seen[p.item_id] = _observe(p, m, corners, view, setup, box)
            break

    here = {p.item_id for p in placements}
    where = {p.item_id: (n, p) for n, b in enumerate(plan.boxes, 1) for p in b.placements}
    owner = {m.marker_id: m.item_id for m in setup.markers}
    strangers: list[ScanItem] = []
    for marker_id, corners in sorted(single.items()):
        item_id = owner.get(marker_id)
        if marker_id in REFERENCE_IDS or item_id in here or not _through_opening(view, corners, box):
            continue
        name = item_id or f"marker_{marker_id}"
        size = np.array(where[item_id][1].size_mm if item_id else (UNKNOWN_SIZE_MM,) * 3, float)
        strangers.append(ScanItem(
            item_id=name, marker_id=marker_id, status="unexpected", confidence=0.95,
            detail=(f"This item belongs in box {where[item_id][0]}." if item_id
                    else f"Marker {marker_id} is not assigned to any item in this plan.")))
        seen[name] = Seen(strangers[-1], view.best.on_plane(corners, box.inner_mm[2] / 2).mean(0),
                          _anywhere_in_height(view, corners, size, box))

    for p in placements:
        if p.item_id in seen:
            results.append(seen[p.item_id].item)
        elif p.item_id in loaded:
            results.append(_not_seen(p, of_item.get(p.item_id, []), seen, beside, twice, single, placements, loaded, set(owner),
                                     view, setup, box, image, gray, colors.get(p.item_id)))

    results += strangers
    small = [i for i, c in single.items() if _side_px(c) < SMALLEST_MARKER_PX]
    if small:
        warnings.append("Some markers are very small in the photo. Move closer or use a sharper camera.")

    rim = box.inner_mm[2]
    heights = [float(p.camera[2] - rim) for p in view.poses]
    return ScanReport(
        id=report_id, plan_id=plan.id, box_index=box_index, layer=layer, items=results, created_at=created_at,
        source=source, markers_seen=sorted(grouped), reference_seen=sorted(references),
        fit_error_mm=round(view.fit_error_mm, 1),
        camera_height_mm=(round(min(heights)), round(max(heights))), warnings=warnings)


def _side_px(corners: np.ndarray) -> float:
    return float(np.linalg.norm(corners - np.roll(corners, 1, axis=0), axis=1).mean())


def _through_opening(view: Calibration, corners: np.ndarray, box: BoxType) -> bool:
    """Whatever is in the box is seen through its opening, at any height."""
    x, y = view.best.on_plane(corners, box.inner_mm[2]).mean(0)
    m = OPENING_MARGIN_MM
    return -m <= x <= box.inner_mm[0] + m and -m <= y <= box.inner_mm[1] + m


def _observe(p: Placement, marker, corners: np.ndarray, view: Calibration, setup: ScanSetup, box: BoxType) -> Seen:
    size, at = np.array(p.size_mm, float), np.array(p.position_mm, float)
    top = at[2] + size[2]
    expected = at[:2] + size[:2] / 2
    points, unsure = view.locate(corners, top)
    centre = points.mean(0)
    offset = float(np.linalg.norm(centre - expected))
    limit = setup.tolerance_mm

    # The marker's apparent size gives a rough height, used only to doubt a result.
    low_z, high_z = _rough_height(view, corners, setup.marker_mm, top)
    level_ok = low_z <= top <= high_z
    heights = np.clip([low_z, high_z], size[2], box.inner_mm[2])
    path = [view.best.on_plane(corners, z).mean(0) for z in np.linspace(*heights, 9)]
    nearest = min([offset] + [float(np.linalg.norm(c - expected)) for c in path])

    up = AXIS_OF_SIDE[p.orientation[2]]
    turned, slant = _turn(p, marker, points)
    detail, status, confidence = "", "correct", _score(limit - offset, unsure)
    if marker.face[1] != up:
        status, confidence, turned = "wrong_orientation", 0.95, None
        detail = "It lies on a different side than planned."
    elif slant > 25:
        status, confidence = "wrong_orientation", 0.95
        detail = ("It is turned a quarter turn on its base." if turned and slant > 65
                  else f"It is turned by about {slant:.0f} degrees.")
    elif not level_ok and nearest - unsure <= limit:
        status, confidence = "wrong_level_suspected", 0.4
        detail = (f"Its marker looks {'larger' if low_z > top else 'smaller'} than expected, so it may stand "
                  f"{'higher' if low_z > top else 'lower'} than planned. One photo cannot measure height.")
    elif nearest - unsure > limit:
        status, confidence = "misplaced", _score(nearest - limit, unsure)
        detail = f"It is about {offset:.0f} mm from its planned place."
    elif offset + unsure > limit or slant > 15:
        status, confidence = "uncertain", 0.4
        detail = (f"It is {offset:.0f} mm from its planned place, give or take {unsure:.0f} mm. "
                  f"The limit is {limit} mm, so this is not certain."
                  + ("" if setup.camera_height_mm else " Entering the camera height makes this more exact."))
    if status in ("wrong_orientation", "misplaced") and marker.face[1] == up:
        if status == "wrong_orientation" and nearest - unsure > limit:
            detail += f" It is also about {offset:.0f} mm from its planned place."
        if not level_ok:
            detail += f" It may also stand {'higher' if low_z > top else 'lower'} than planned."
    if turned and slant > 65:
        size = size[[1, 0, 2]]
    if status == "correct":
        low = np.array([*(centre - size[:2] / 2), at[2]])
        solids = [(low, low + size)]
    else:
        if marker.face[1] != up:
            size = np.full(3, size.max())
        solids = _anywhere_in_height(view, corners, size, box)
    return Seen(
        ScanItem(item_id=p.item_id, status=status, marker_id=marker.marker_id, confidence=confidence, detail=detail,
                 expected_mm=_pair(expected), seen_mm=_pair(centre), offset_mm=round(offset, 1),
                 uncertainty_mm=round(unsure, 1), turned=turned, level_ok=bool(level_ok),
                 angle_deg=round(slant, 1) if marker.face[1] == up else None),
        centre, solids)


def _anywhere_in_height(view: Calibration, corners: np.ndarray, size: np.ndarray, box: BoxType):
    """An item that is not where it should be may lie on others, so it may hide more than expected."""
    solids = []
    for top in np.linspace(min(size[2], box.inner_mm[2]), box.inner_mm[2], 6):
        centre = view.best.on_plane(corners, top).mean(0)
        solids.append((np.array([*(centre - size[:2] / 2), top - size[2]]), np.array([*(centre + size[:2] / 2), top])))
    return solids


def _pair(v) -> tuple[float, float]:
    return round(float(v[0]), 1), round(float(v[1]), 1)


def _score(margin: float, unsure: float) -> float:
    return round(0.5 + 0.49 * min(1.0, max(0.0, margin) / (2 * unsure)), 2)


def _turn(p: Placement, marker, points: np.ndarray) -> tuple[bool | None, float]:
    """Whether length and width look swapped, and the angle to the nearest arrangement that is as good as planned."""
    up = (points[0] + points[1] - points[2] - points[3]) / 2
    angle = np.degrees(np.arctan2(up[0], up[1]))  # 0 when the top edge points to +y
    planned = 0 if p.orientation[1] == marker.top_edge else 90
    away = abs((angle - planned + 90) % 180 - 90)  # half a turn fills the same space
    square = p.size_mm[0] == p.size_mm[1]
    return (away > 45 and not square), float(min(away, 90 - away) if square else away)


def _rough_height(view: Calibration, corners: np.ndarray, side_mm: float, z: float) -> tuple[float, float]:
    found = []
    for pose in view.poses:
        side = _side_px(pose.on_plane(corners, z))
        depth = (pose.camera[2] - z) * side_mm / side
        slack = depth * (0.012 + 1.2 / _side_px(corners)) + view.fit_error_mm
        found += [pose.camera[2] - depth - slack, pose.camera[2] - depth + slack]
    return min(found), max(found)


def _not_seen(p: Placement, maps, seen: dict[str, Seen], beside, twice, single, placements, loaded, own,
              view: Calibration, setup: ScanSetup, box: BoxType, image, gray, color: str | None) -> ScanItem:
    size, at = np.array(p.size_mm, float), np.array(p.position_mm, float)
    top, high = at[2] + size[2], at + size
    centre = at[:2] + size[:2] / 2
    usable = [m for m in maps if m.face[1] == AXIS_OF_SIDE[p.orientation[2]]]

    def answer(status: str, confidence: float, detail: str) -> ScanItem:
        return ScanItem(item_id=p.item_id, status=status, confidence=confidence, detail=detail,
                        marker_id=(usable or maps)[0].marker_id if maps else None, expected_mm=_pair(centre))

    if not maps:
        return answer("uncertain", 0, "No marker is assigned to this item.")
    if any(m.marker_id in twice for m in maps):
        return answer("uncertain", 0.2, "Its marker is in the photo more than once.")
    if p.item_id in beside:
        return answer("missing", 0.95, "It is next to the box, not in it.")
    if not usable:
        return answer("uncertain", 0, "Its marker is on a side that faces down or sideways in this plan.")

    # An item in its planned place shows from above although this one should cover it.
    for other_id, o in seen.items():
        if (o.item.status == "correct" and o.solids[0][1][2] <= at[2] + 1
                and (o.centre > at[:2]).all() and (o.centre < high[:2]).all()):
            return answer("missing", 0.95, f"{other_id}, which it should cover, is in full view.")
    for marker_id, corners in single.items():
        there = view.best.on_plane(corners, top).mean(0)
        if (marker_id not in REFERENCE_IDS and marker_id not in own
                and (there > at[:2]).all() and (there < high[:2]).all()):
            return answer("uncertain", 0.3, f"Marker {marker_id} is in its place: another item, or a wrong label.")

    label = marker_corners(centre, setup.marker_mm, top)
    targets = np.vstack([label, [[*centre, top]]])
    solids = {i: o.solids for i, o in seen.items()}
    for q in placements:
        if q.item_id in loaded and q.item_id not in seen and q is not p:
            solids[q.item_id] = [(np.array(q.position_mm, float), np.add(q.position_mm, q.size_mm).astype(float))]
    for pose in view.poses:
        rim_points = pose.on_plane(pose.to_pixels(targets), box.inner_mm[2])
        if (rim_points < 0).any() or (rim_points > np.array(box.inner_mm[:2])).any():
            return answer("not_visible", 0, "The side of the box hides its marker from this angle.")
        for other_id, spaces in solids.items():
            if any(_blocks(pose.camera, t, *space) for t in targets for space in spaces):
                sure = other_id not in seen or seen[other_id].item.status == "correct"
                return answer("not_visible", 0, f"{other_id} {'covers' if sure else 'may cover'} it in this photo.")
    pixels = view.best.to_pixels(targets)
    if (pixels < 0).any() or (pixels > np.array([gray.shape[1], gray.shape[0]]) - 1).any():
        return answer("not_visible", 0, "Its place is outside the photo.")

    if doubt := _doubt(view, gray, image, usable[0].marker_id, setup, centre, top, size, color):
        return answer("uncertain", 0.3, doubt)
    return answer("missing", 0.7, "Its place is in clear view, but its marker is not there. If the item is in the box, "
                                  "check that its label is on top and not covered, then take another photo.")


def _blocks(camera: np.ndarray, target: np.ndarray, low: np.ndarray, high: np.ndarray) -> bool:
    """True if a solid lies on the straight line from the camera to a point."""
    way = target + [0, 0, 0.5] - camera
    way = np.where(np.abs(way) < 1e-9, 1e-9, way)
    a, b = (low + 0.5 - camera) / way, (high - 0.5 - camera) / way
    return max(np.minimum(a, b).max(), 0) < min(np.maximum(a, b).min(), 1)


def _doubt(view: Calibration, gray, image, marker_id: int, setup: ScanSetup, centre, top, size, color) -> str | None:
    """Signs in the picture that the item may be there although its marker was not read."""
    unit = 48 / setup.marker_mm  # small picture of the item's top, straightened
    span = setup.marker_mm * QUIET + 2 * setup.tolerance_mm
    pixels = int(span * unit)
    target = np.float32([[0, 0], [pixels, 0], [pixels, pixels], [0, pixels]])
    source = view.best.to_pixels(marker_corners(centre, span, top)).astype(np.float32)
    patch = cv2.warpPerspective(gray, cv2.getPerspectiveTransform(source, target), (pixels, pixels),
                                flags=cv2.INTER_AREA)
    if (patch > 250).mean() > 0.4 or (patch < 12).mean() > 0.6:
        return "The photo is too bright or too dark there to tell."
    label = markers.draw(marker_id, 48)
    match = max(cv2.matchTemplate(patch, np.rot90(label, k).copy(), cv2.TM_CCOEFF_NORMED).max() for k in range(4))
    if match > 0.5:
        return "Something like its marker is there, but it is blurred or partly covered."
    if color:
        # Look at the item's top around the label.
        spots = [(centre[0] + sx * size[0] / 2 * 0.85, centre[1] + sy * size[1] / 2 * 0.85, top)
                 for sx in (-1, 0, 1) for sy in (-1, 0, 1) if sx or sy]
        xy = np.clip(view.best.to_pixels(spots).round().astype(int), 0, [gray.shape[1] - 1, gray.shape[0] - 1])
        rgb = [int(color[i:i + 2], 16) for i in (5, 3, 1)]
        both = np.vstack([image[xy[:, 1], xy[:, 0]], [rgb]]).astype(np.uint8)[None]
        lab = cv2.cvtColor(both.astype(np.float32) / 255, cv2.COLOR_BGR2LAB)[0]
        near = np.linalg.norm((lab[:-1] - lab[-1])[:, 1:], axis=1) < 14  # hue only; light varies
        if near.mean() >= 0.6 and np.linalg.norm(lab[-1][1:]) > 12:
            return "The item's colour is there, but its marker cannot be read."
    return None


def summarize(plan_id: str, box_index: int, placements: list[Placement], reports: list[ScanReport],
              confirmed_before: list[str]) -> ScanSummary:
    """Combine scans, oldest first. A later doubt does not cancel an earlier clear result.

    Going back to a lower layer means the box was unpacked that far, so older scans of
    higher layers no longer count.
    """
    reports = [r for n, r in enumerate(reports) if all(later.layer >= r.layer for later in reports[n + 1:])]
    known = {p.item_id: ScanItem(item_id=p.item_id, status="uncertain", confidence=0, detail="Not scanned yet.")
             for p in placements}
    for item_id in confirmed_before:
        if item_id in known:
            known[item_id] = ScanItem(item_id=item_id, status="correct", confidence=0.9,
                                      detail="Left in place during the recovery.")
    extras: dict[int, list[ScanItem]] = {}
    for r in reports:
        extras[r.layer] = [i for i in r.items if i.item_id not in known]
        for i in r.items:
            if i.item_id in known and (i.status in DEFINITE or known[i.item_id].status not in DEFINITE):
                known[i.item_id] = i
    unexpected = {i.item_id: i for found in extras.values() for i in found}
    items = [*known.values(), *unexpected.values()]

    done = {r.layer for r in reports}
    stages: list[ScanLayer] = [
        s.model_copy(update={"scanned": s.index in done or all(i in confirmed_before for i in s.item_ids)})
        for s in layers(placements)]
    wrong = sum(i.status in ERRORS for i in items)
    unsure = sum(i.status not in DEFINITE for i in items)
    left = sum(not s.scanned for s in stages)
    if not reports and not confirmed_before:
        status, message = "not_started", "Start with the lowest layer."
    elif wrong:
        status, message = "errors", f"{wrong} confirmed difference{'s' if wrong > 1 else ''} from the plan."
    elif left:
        status, message = "incomplete", "No errors so far."
    elif unsure:
        status, message = "uncertain", "Every layer was scanned and no error was confirmed, but not everything is certain."
    else:
        status, message = "verified", "Every item was seen in its planned place."
    if left and status != "not_started":
        message += f" {left} layer{'s' if left > 1 else ''} still to check."
    elif unsure and status in ("errors", "uncertain"):
        message += f" {unsure} item{'s' if unsure > 1 else ''} could not be confirmed."
    return ScanSummary(plan_id=plan_id, box_index=box_index, status=status, message=message, layers=stages,
                       items=items, latest=reports[-1] if reports else None)
