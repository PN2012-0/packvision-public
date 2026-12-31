"""Simulated photos of the open box, for testing without a camera.

The picture is drawn from a true 3D arrangement with perspective, shading, blur and noise.
It then goes through exactly the same analysis as a real photo.
"""
import random
from dataclasses import dataclass

import cv2
import numpy as np

from backend.models import BoxType, Placement, ScanSetup, SimulatedChange
from backend.vision import markers
from backend.vision.camera import Pose, marker_corners, reference_centres
from backend.vision.setup import AXIS_OF_SIDE, QUIET, layers

FOREIGN_MARKER = 249


class SimulationError(ValueError):
    """The requested change is not physically possible."""


@dataclass(frozen=True)
class Shot:
    width: int = 1600
    height: int = 1200
    above_rim_mm: float = 900
    focal: float = 0.85  # over the longer side
    tilt_deg: float = 4
    shift_mm: tuple[float, float] = (15, -10)
    blur: float = 0.7
    noise: float = 3


def shot_for(setup: ScanSetup, box: BoxType) -> Shot:
    """A photo that shows the box and its corner markers, from the height in the setup if there is one."""
    height = setup.camera_height_mm or 900
    edge = 2 * (setup.corner_gap_mm + setup.marker_mm) + 60
    widest = max(box.inner_mm[0] + edge, (box.inner_mm[1] + edge) * 4 / 3)
    return Shot(above_rim_mm=height, focal=round(min(max(height / widest, 0.62), 1.25), 2)
                if not setup.camera_height_mm else round(height / widest, 2))


def arrange(placements: list[Placement], layer: int, changes: list[SimulatedChange], box: BoxType,
            least_shift: int, seed: int = 0) -> list[Placement]:
    """Load the items up to a layer one by one, letting each come to rest on what is below."""
    loaded_ids = {i for s in layers(placements)[:layer + 1] for i in s.item_ids}
    order = [p for p in sorted(placements, key=lambda p: p.step) if p.item_id in loaded_ids]
    change = {c.item_id: c.change for c in changes}
    if stray := sorted(set(change) - loaded_ids):
        raise SimulationError(f"Not loaded at this layer: {', '.join(stray)}.")
    rng = random.Random(seed)
    # Changed items go in last within reach of free space, so the others keep their places.
    calm = [p for p in order if change.get(p.item_id) not in ("missing", "moved", "turned")]
    there: list[Placement] = []
    for p in calm:
        there.append(_rest(p, there))
    for p in order:
        kind = change.get(p.item_id)
        if kind == "turned":
            x, y, z = p.size_mm
            name = p.orientation
            p = p.model_copy(update={"size_mm": (y, x, z), "orientation": name[1] + name[0] + name[2]})
        if kind in ("moved", "turned"):
            there.append(_free_spot(p, there, box, least_shift if kind == "moved" else 0, rng))
    return there


def _rest(p: Placement, there: list[Placement]) -> Placement:
    x, y, _ = p.position_mm
    dx, dy, _ = p.size_mm
    z = max((q.position_mm[2] + q.size_mm[2] for q in there
             if x < q.position_mm[0] + q.size_mm[0] and q.position_mm[0] < x + dx
             and y < q.position_mm[1] + q.size_mm[1] and q.position_mm[1] < y + dy), default=0)
    return p.model_copy(update={"position_mm": (x, y, z)})


def _free_spot(p: Placement, there: list[Placement], box: BoxType, least: int, rng: random.Random) -> Placement:
    options = []
    most_x, most_y = box.inner_mm[0] - p.size_mm[0], box.inner_mm[1] - p.size_mm[1]
    for x in {*range(0, most_x + 1, 10), most_x}:
        for y in {*range(0, most_y + 1, 10), most_y}:
            away = float(np.hypot(x - p.position_mm[0], y - p.position_mm[1]))
            if x < 0 or y < 0 or away < least:
                continue
            q = _rest(p.model_copy(update={"position_mm": (x, y, 0)}), there)
            if q.position_mm[2] + q.size_mm[2] <= box.inner_mm[2]:
                options.append((q.position_mm[2], round(away, 1), rng.random(), q))
    if not options:
        raise SimulationError(f"There is no free space in the box to put {p.item_id} somewhere else.")
    return min(options, key=lambda o: o[:3])[3]


def render(setup: ScanSetup, box: BoxType, items: list[Placement], changes: list[SimulatedChange],
           colors: dict[str, str], shot: Shot = Shot(), seed: int = 0) -> tuple[np.ndarray, Pose]:
    """A BGR picture and the true camera."""
    pose = _camera(box, shot)
    h, w = shot.height, shot.width
    rng = np.random.default_rng(seed)
    image = np.full((h, w, 3), (168, 178, 186), np.uint8)
    near = np.zeros((h, w), np.float32)  # one over the distance of what is drawn at each pixel
    x, y, z = box.inner_mm
    card = (120, 165, 200)

    def face(corners, texture, light=1.0):
        _draw(image, near, pose, np.array(corners, float), texture, light)

    def plain(color):
        return np.full((8, 8, 3), color, np.uint8)

    face([(-400, y + 400, -5), (x + 400, y + 400, -5), (x + 400, -400, -5), (-400, -400, -5)], plain((150, 160, 165)))
    face([(0, y, 0), (x, y, 0), (x, 0, 0), (0, 0, 0)], plain(card), 0.8)
    for a, b, light in (((0, 0), (x, 0), 0.62), ((x, 0), (x, y), 0.7), ((x, y), (0, y), 0.74), ((0, y), (0, 0), 0.66)):
        face([(*a, z), (*b, z), (*b, 0), (*a, 0)], plain(card), light)
    flap = setup.corner_gap_mm + setup.marker_mm
    for x0, x1, y0, y1 in ((-flap, x + flap, -flap, 0), (-flap, x + flap, y, y + flap),
                           (-flap, 0, 0, y), (x, x + flap, 0, y)):
        face([(x0, y1, z), (x1, y1, z), (x1, y0, z), (x0, y0, z)], plain(card), 0.95)
    for marker_id, centre in reference_centres(box.inner_mm, setup.corner_gap_mm).items():
        face(marker_corners(centre, setup.marker_mm * QUIET, z + 0.3), _label(marker_id))

    kinds = {c.item_id: c.change for c in changes}
    for p in items:
        (ax, ay, az), (bx, by, bz) = p.position_mm, np.add(p.position_mm, p.size_mm)
        code = colors.get(p.item_id, "#4f7cac")
        paint = plain([int(code[i:i + 2], 16) for i in (5, 3, 1)])
        face([(ax, by, bz), (bx, by, bz), (bx, ay, bz), (ax, ay, bz)], paint)
        for a, b, light in (((ax, ay), (bx, ay), 0.72), ((bx, ay), (bx, by), 0.8),
                            ((bx, by), (ax, by), 0.66), ((ax, by), (ax, ay), 0.76)):
            face([(*a, bz), (*b, bz), (*b, az), (*a, az)], paint, light)
        middle = ((ax + bx) / 2, (ay + by) / 2)
        for m in setup.markers:
            if m.item_id == p.item_id and m.face[1] == AXIS_OF_SIDE[p.orientation[2]]:
                marker_id = FOREIGN_MARKER if kinds.get(p.item_id) == "wrong_marker" else m.marker_id
                corners = marker_corners(middle, setup.marker_mm * QUIET, bz + 0.3)
                if p.orientation[1] != m.top_edge:
                    corners = np.roll(corners, 1, axis=0)
                face(corners, _label(marker_id))
        if kinds.get(p.item_id) == "covered":  # a strip of tape across half of the label
            s = setup.marker_mm * QUIET / 2
            face([(middle[0] - s, middle[1] + s, bz + 0.6), (middle[0], middle[1] + s, bz + 0.6),
                  (middle[0], middle[1] - s, bz + 0.6), (middle[0] - s, middle[1] - s, bz + 0.6)], plain((90, 140, 170)))

    light = np.linspace(0.92, 1.04, w, dtype=np.float32)
    table = np.arange(256, dtype=np.float32)
    for start in range(0, w, 100):  # slightly uneven light from left to right
        image[:, start:start + 100] = cv2.LUT(image[:, start:start + 100],
                                              np.clip(table * light[start], 0, 255).astype(np.uint8))
    if shot.blur:
        image = cv2.GaussianBlur(image, (0, 0), shot.blur)
    if shot.noise:
        grain = np.clip(rng.normal(128, shot.noise, (h, w)), 0, 255).astype(np.uint8)
        image = cv2.addWeighted(image, 1, cv2.merge([grain] * 3), 1, -128)
    return image, pose


def _label(marker_id: int) -> np.ndarray:
    return cv2.cvtColor(markers.draw(marker_id, 120), cv2.COLOR_GRAY2BGR)


def _camera(box: BoxType, shot: Shot) -> Pose:
    tilt = np.radians(shot.tilt_deg)
    down = np.diag([1.0, -1.0, -1.0])  # looks straight down, picture top towards +y
    rotation = np.array([[1, 0, 0], [0, np.cos(tilt), -np.sin(tilt)], [0, np.sin(tilt), np.cos(tilt)]]) @ down
    height = box.inner_mm[2] + shot.above_rim_mm
    aim = np.array([box.inner_mm[0] / 2, box.inner_mm[1] / 2, box.inner_mm[2]])
    camera = aim - rotation.T @ np.array([0, 0, 1]) * (shot.above_rim_mm / np.cos(tilt)) + [*shot.shift_mm, 0]
    camera[2] = height
    return Pose(shot.focal * max(shot.width, shot.height), np.array([shot.width / 2, shot.height / 2]),
                rotation, -rotation @ camera)


def _draw(image, near, pose: Pose, corners: np.ndarray, texture: np.ndarray, light: float) -> None:
    """Draw one flat four-sided face, hiding whatever is behind it."""
    pixels = pose.to_pixels(corners).astype(np.float32)
    x0, y0 = np.maximum(np.floor(pixels.min(0)).astype(int), 0)
    x1, y1 = np.minimum(np.ceil(pixels.max(0)).astype(int) + 1, [image.shape[1], image.shape[0]])
    if x0 >= x1 or y0 >= y1:
        return
    local = pixels - [x0, y0]
    mask = np.zeros((y1 - y0, x1 - x0), np.uint8)
    cv2.fillConvexPoly(mask, np.round(local * 16).astype(np.int32), 1, cv2.LINE_8, 4)
    closeness = 1 / (corners @ pose.rotation.T + pose.shift)[:, 2]
    plane = np.linalg.lstsq(np.column_stack([local, np.ones(4)]), closeness, rcond=None)[0].astype(np.float32)
    depth = (np.arange(x1 - x0, dtype=np.float32) * plane[0]
             + np.arange(y1 - y0, dtype=np.float32)[:, None] * plane[1] + plane[2])
    window = np.s_[y0:y1, x0:x1]
    show = (mask > 0) & (depth > near[window])
    if not show.any():
        return
    th, tw = texture.shape[:2]
    warp = cv2.getPerspectiveTransform(np.float32([[0, 0], [tw, 0], [tw, th], [0, th]]), local.astype(np.float32))
    painted = cv2.warpPerspective(texture, warp, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR,
                                  borderMode=cv2.BORDER_REPLICATE)
    if light != 1:
        painted = cv2.convertScaleAbs(painted, alpha=light)
    image[window][show] = painted[show]
    near[window][show] = depth[show]
