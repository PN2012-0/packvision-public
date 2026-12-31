"""Measure one flat, rectangular side of a product from one photo.

A printed marker of known size lies flat on the side that is measured, so it shows both the scale and the
tilt of that surface. The size of the side follows from the picture alone. A photo of one side says nothing
about the depth behind it: a product needs one photo from above and one from the side.
"""
import cv2
import numpy as np

from backend.models import Measurement
from backend.vision import markers

SHEETS = {240: 50, 241: 90, 242: 130}  # marker number -> printed black square, mm
QUIET = 1.5  # the white card compared with the black square
SMALLEST_PX = 40
MARKER_PX, OUTLINE_PX = 0.35, 1.5  # assumed reading errors
PRINT_ERROR = 0.005
GOOD, ROUGH = 0.025, 0.08  # largest error compared with the side
SEARCH_PX = 700


class MeasureError(ValueError):
    """The photo cannot be used at all."""


def measure(image: np.ndarray, corners: list[tuple[float, float]] | None = None) -> Measurement:
    """`corners` are the four corners of the side, marked by a person. None: look for the outline."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    found = [(i, c) for i, c in markers.find(gray, precise=True) if i in SHEETS]
    if not found:
        raise MeasureError("The reference marker was not found. Lay a printed PackVision measuring card flat on the side "
                           "you measure, fully in view, sharp and without glare.")
    if len(found) > 1:
        raise MeasureError("More than one measuring card is in the photo. Use only one.")
    marker_id, marker = found[0]
    side = SHEETS[marker_id]
    pixels = float(np.linalg.norm(marker - np.roll(marker, 1, axis=0), axis=1).min())
    if pixels < SMALLEST_PX:
        raise MeasureError("The measuring card is too small in the photo. Move closer or use the larger card.")

    how = "by_hand"
    if corners is None:
        outline = _outline(image, marker)
        if outline is None:
            return Measurement(marker_mm=side, corners_px=None, outline="not_found", confidence="insufficient",
                               message="The card was found, but the edges of the product were not clear. "
                                       "Mark the four corners in the photo.")
        corners, how = outline, "automatic"
    quad = _ordered(np.array(corners, float))
    if quad is None:
        raise MeasureError("The four corners do not form a clear four-sided shape. Mark them again.")
    height, width = gray.shape
    if (quad < -1).any() or (quad > [width + 1, height + 1]).any():
        raise MeasureError("A corner is outside the photo. The whole side must be visible.")

    flat = _flatten(marker, side, quad)
    if flat is None:
        raise MeasureError("The photo is too slanted to measure. Take it straight from the front.")
    sides, skew = _sides(flat)
    rng = np.random.default_rng(0)
    tries = []
    for _ in range(200):
        again = _flatten(marker + rng.normal(0, MARKER_PX, (4, 2)), side, quad + rng.normal(0, OUTLINE_PX, (4, 2)))
        if again is not None:
            tries.append(_sides(again)[0])
    spread = 2 * np.std(tries, axis=0) if len(tries) > 150 else np.array(sides)
    # Opposite sides of a real rectangle are equally long, so a difference shows a wrong corner or a bent side.
    uneven = np.abs([np.linalg.norm(flat[0] - flat[1]) - np.linalg.norm(flat[3] - flat[2]),
                     np.linalg.norm(flat[1] - flat[2]) - np.linalg.norm(flat[0] - flat[3])]) / 2
    error = np.maximum(spread, uneven) + np.array(sides) * PRINT_ERROR + 1
    worst = float(max(error / np.array(sides)))
    confidence = "insufficient" if skew > 12 or worst > ROUGH else "good" if worst <= GOOD and skew <= 4 else "rough"
    message = {
        "good": "Clear photo. Check that the outline follows the edges of the product.",
        "rough": "Usable, but not exact. A photo from closer and straight above, or the larger card, gives a better result.",
        "insufficient": "This photo is not good enough to rely on. "
                        + ("The outline is not a rectangle. Correct the corners, or measure by hand."
                           if skew > 12 else "Take it from closer, use the larger card, or measure by hand."),
    }[confidence]
    return Measurement(
        marker_mm=side, corners_px=[(round(float(x), 1), round(float(y), 1)) for x, y in quad], outline=how,
        sides_mm=(round(sides[0], 1), round(sides[1], 1)), error_mm=(round(float(error[0]), 1), round(float(error[1]), 1)),
        confidence=confidence, message=message)


def _flatten(marker, side: float, points) -> np.ndarray | None:
    """Points on the marker's surface in millimetres."""
    target = np.float32([[0, 0], [side, 0], [side, side], [0, side]])
    h = cv2.getPerspectiveTransform(np.float32(marker), target)
    scale = np.column_stack([points, np.ones(4)]) @ h[2]
    if (scale <= 0.05).any():
        return None
    return cv2.perspectiveTransform(np.float64(points)[None], h)[0]


def _sides(flat: np.ndarray) -> tuple[tuple[float, float], float]:
    """Mean length of both pairs of sides, and the largest corner's difference from a right angle, in degrees."""
    edges = np.roll(flat, -1, axis=0) - flat
    length = np.linalg.norm(edges, axis=1)
    cosines = [abs(edges[i] @ edges[(i + 1) % 4]) / max(length[i] * length[(i + 1) % 4], 1e-9) for i in range(4)]
    return ((length[0] + length[2]) / 2, (length[1] + length[3]) / 2), float(np.degrees(np.arcsin(min(1, max(cosines)))))


def _ordered(points: np.ndarray) -> np.ndarray | None:
    """Top left, top right, bottom right, bottom left as seen in the photo."""
    if points.shape != (4, 2):
        return None
    hull = cv2.convexHull(np.float32(points)).reshape(-1, 2)
    if len(hull) != 4 or cv2.contourArea(hull) < 400:
        return None
    middle = hull.mean(0)
    around = sorted(hull.tolist(), key=lambda p: np.arctan2(p[1] - middle[1], p[0] - middle[0]))
    first = min(range(4), key=lambda i: sum(around[i]))
    return np.array(around[first:] + around[:first], float)


def _outline(image: np.ndarray, marker: np.ndarray) -> list | None:
    """The four corners of the product's side around the card, or None when they are not clear."""
    scale = min(1.0, SEARCH_PX / max(image.shape[:2]))
    small = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(small, (0, 0), 1.2)
    h, w = small.shape[:2]
    centre = marker.mean(0)

    def card(factor: float) -> np.ndarray:
        return np.int32(np.round((centre + (marker - centre) * factor) * scale))

    mask = np.full((h, w), cv2.GC_PR_BGD, np.uint8)
    cv2.fillConvexPoly(mask, card(3.2), cv2.GC_PR_FGD)
    # The card is part of the product's side, but its black and white must not count as product colours.
    ring = np.zeros((h, w), np.uint8)
    cv2.fillConvexPoly(ring, card(QUIET * 1.3), 1)
    cv2.fillConvexPoly(ring, card(QUIET * 1.04), 0)
    painted = small.copy()
    colour = np.median(small[ring > 0], axis=0) if ring.any() else np.zeros(3)
    cv2.fillConvexPoly(painted, card(QUIET * 1.04), colour.tolist())
    cv2.fillConvexPoly(mask, card(QUIET * 1.3), cv2.GC_FGD)
    edge = max(2, round(0.015 * max(h, w)))
    mask[:edge], mask[-edge:], mask[:, :edge], mask[:, -edge:] = (cv2.GC_BGD,) * 4
    try:
        cv2.setRNGSeed(0)
        cv2.grabCut(painted, mask, None, np.zeros((1, 65)), np.zeros((1, 65)), 6, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return None
    area = np.uint8((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD))
    area = cv2.morphologyEx(area, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    x, y = np.int32(centre * scale)
    contours, _ = cv2.findContours(area, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    shape = next((c for c in contours if cv2.pointPolygonTest(c, (float(x), float(y)), False) > 0), None)
    if shape is None:
        return None
    hull = cv2.convexHull(shape)
    quad = next((q.reshape(4, 2).astype(float) for q in (
        cv2.approxPolyDP(hull, e * cv2.arcLength(hull, True), True) for e in np.arange(0.01, 0.08, 0.005)) if len(q) == 4), None)
    if quad is None or cv2.contourArea(shape) < 0.93 * cv2.contourArea(np.float32(quad)):
        return None
    if (quad < edge + 2).any() or (quad > [w - edge - 3, h - edge - 3]).any():
        return None  # it runs out of the photo
    lines = []
    points = shape.reshape(-1, 2).astype(float)
    for a, b in zip(quad, np.roll(quad, -1, axis=0)):
        way = (b - a) / np.linalg.norm(b - a)
        along = (points - a) @ way
        off = np.abs((points - a) @ np.array([-way[1], way[0]]))
        near = points[(along > 0.1 * np.linalg.norm(b - a)) & (along < 0.9 * np.linalg.norm(b - a)) & (off < 6)]
        if len(near) < 10:
            return None
        vx, vy, x0, y0 = cv2.fitLine(np.float32(near), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        lines.append((np.array([x0, y0]), np.array([vx, vy])))
    corners = []
    for (p, u), (q, v) in zip([lines[-1], *lines[:-1]], lines):
        t = np.linalg.solve(np.column_stack([u, -v]), q - p) if abs(u[0] * v[1] - u[1] * v[0]) > 0.05 else None
        if t is None:
            return None
        corners.append((p + t[0] * u + 0.5) / scale - 0.5)
    return _sharpen(image, np.array(corners))


def _sharpen(image: np.ndarray, quad: np.ndarray, reach: int = 18) -> list | None:
    """Move each rough edge to the strongest change of colour near it in the full-size photo."""
    soft = cv2.GaussianBlur(image, (0, 0), 1.5).astype(np.float32)
    steps = np.arange(-reach, reach + 0.5, 0.5)
    lines = []
    for a, b in zip(quad, np.roll(quad, -1, axis=0)):
        way = (b - a) / np.linalg.norm(b - a)
        out = np.array([-way[1], way[0]])
        starts = a + np.linspace(0.06, 0.94, 120)[:, None] * (b - a)
        spots = np.float32(starts[:, None] + steps[None, :, None] * out)
        seen = cv2.remap(soft, spots[..., 0], spots[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        change = np.linalg.norm(seen[:, 4:] - seen[:, :-4], axis=2)  # over 2 pixels
        best = change.argmax(1)
        clear = change[np.arange(len(best)), best] > np.maximum(6, 2.5 * np.median(change, axis=1))
        if clear.sum() < 60:
            return None  # the edge cannot be told from the background
        points = starts[clear] + steps[best[clear] + 2][:, None] * out
        for _ in range(3):  # leave out points on shadows or prints
            vx, vy, x0, y0 = cv2.fitLine(np.float32(points), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
            off = np.abs((points - [x0, y0]) @ np.array([-vy, vx]))
            points = points[off <= max(1.5, 2.5 * np.median(off))]
        if len(points) < 50:
            return None
        lines.append((np.array([x0, y0]), np.array([vx, vy])))
    corners = []
    for (p, u), (q, v) in zip([lines[-1], *lines[:-1]], lines):
        if abs(u[0] * v[1] - u[1] * v[0]) < 0.05:
            return None
        corners.append(tuple(map(float, p + np.linalg.solve(np.column_stack([u, -v]), q - p)[0] * u)))
    return corners
