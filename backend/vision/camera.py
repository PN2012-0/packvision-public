"""Where the camera is, worked out from the four markers around the box opening.

A photo of flat markers does not reveal how strongly the lens zooms. That matters for items
below the rim, so every position is worked out for a range of lenses, and the spread is
reported as uncertainty. Entering the camera height narrows the range.

World coordinates are the box's own: x length, y width, z up, origin at the inside bottom corner.
"""
from dataclasses import dataclass
from itertools import product

import cv2
import numpy as np

from backend.models import ScanSetup
from backend.vision.setup import REFERENCE_IDS

LENS_RANGE = (0.6, 1.3)  # focal length over the longer picture side: phones and webcams
MAX_FIT_ERROR_MM = 6


class CalibrationError(ValueError):
    """The reference markers do not give a usable camera position."""


@dataclass(frozen=True)
class Pose:
    focal: float
    middle: np.ndarray  # picture centre, pixels
    rotation: np.ndarray
    shift: np.ndarray

    @property
    def camera(self) -> np.ndarray:
        return -self.rotation.T @ self.shift

    def on_plane(self, pixels, z: float) -> np.ndarray:
        """Points at height z that appear at these pixels."""
        px = (np.asarray(pixels, float).reshape(-1, 2) - self.middle) / self.focal
        rays = np.column_stack([px, np.ones(len(px))]) @ self.rotation
        c = self.camera
        return c[:2] + rays[:, :2] * ((z - c[2]) / rays[:, 2])[:, None]

    def to_pixels(self, points) -> np.ndarray:
        p = np.asarray(points, float).reshape(-1, 3) @ self.rotation.T + self.shift
        return p[:, :2] / p[:, 2:] * self.focal + self.middle


@dataclass(frozen=True)
class Calibration:
    poses: tuple[Pose, Pose, Pose]  # best guess, then the two ends of the range
    fit_error_mm: float

    @property
    def best(self) -> Pose:
        return self.poses[0]

    def locate(self, pixels, z: float) -> tuple[np.ndarray, float]:
        """Best estimate at height z, and how far off it could be."""
        points = [p.on_plane(pixels, z) for p in self.poses]
        spread = max(np.linalg.norm(q - points[0], axis=1).max() for q in points)
        return points[0], float(spread) + self.fit_error_mm + 1.0


def marker_corners(centre, side: float, z: float) -> np.ndarray:
    """ArUco order, seen from above with the marker's top edge towards +y."""
    h = side / 2
    return np.array([[centre[0] + dx, centre[1] + dy, z] for dx, dy in ((-h, h), (h, h), (h, -h), (-h, -h))])


def reference_centres(inner_mm, gap: float) -> dict[int, tuple[float, float]]:
    x, y, _ = inner_mm
    return dict(zip(REFERENCE_IDS, ((-gap, -gap), (x + gap, -gap), (x + gap, y + gap), (-gap, y + gap))))


def calibrate(found: dict[int, np.ndarray], setup: ScanSetup, inner_mm, picture: tuple[int, int]) -> Calibration:
    """`found` holds the pixel corners of each reference marker seen once."""
    if len(found) < 3:
        missing = [str(i) for i in REFERENCE_IDS if i not in found]
        raise CalibrationError(
            f"The box could not be located: corner marker{'s' if len(missing) > 1 else ''} {', '.join(missing)} "
            "not readable. At least three of markers 0 to 3 must be flat, sharp and fully in the picture.")
    ids = sorted(found)
    rim = inner_mm[2]
    centres = reference_centres(inner_mm, setup.corner_gap_mm)
    flat = {i: marker_corners(centres[i], setup.marker_mm, 0)[:, :2] for i in ids}
    pixels = np.concatenate([found[i] for i in ids]).astype(np.float64)

    # A corner marker may have been stuck on turned. Take the turns that fit best.
    best = None
    for turns in product(range(4), repeat=len(ids)):
        world = np.concatenate([np.roll(flat[i], t, axis=0) for i, t in zip(ids, turns)])
        h, _ = cv2.findHomography(pixels, world)
        if h is None:
            continue
        error = float(np.sqrt(((cv2.perspectiveTransform(pixels[None], h)[0] - world) ** 2).sum(1).mean()))
        if best is None or error < best[0]:
            best = error, world
    if best is None or best[0] > MAX_FIT_ERROR_MM:
        raise CalibrationError(
            "The corner markers are not where the setup says. Check their numbers, the marker size, the gap "
            "to the opening and the box, and use the whole photo without cropping."
            + (f" They are off by about {best[0]:.0f} mm." if best else ""))
    error, world = best
    width, height = picture
    longer = max(width, height)
    middle = np.array([width / 2, height / 2])

    def pose(focal: float) -> Pose:
        k = np.array([[focal, 0, middle[0]], [0, focal, middle[1]], [0, 0, 1]])
        points = np.column_stack([world, np.zeros(len(world))])
        ok, r, t = cv2.solvePnP(points, pixels, k, None, flags=cv2.SOLVEPNP_IPPE)
        if not ok:
            raise CalibrationError("The camera position could not be worked out from the corner markers.")
        r, t = cv2.solvePnPRefineLM(points, pixels, k, None, r, t)
        rotation = cv2.Rodrigues(r)[0]
        # The markers lie at height `rim`; move the origin down to the box floor.
        return Pose(focal, middle, rotation, t.ravel() - rotation @ np.array([0, 0, rim]))

    if setup.camera_height_mm:
        wanted = [setup.camera_height_mm * s for s in (1, 1 - setup.camera_error, 1 + setup.camera_error)]
        focals = [_focal_for_height(lambda f: pose(f).camera[2] - rim, w, longer) for w in wanted]
    else:
        low, high = (longer * s for s in LENS_RANGE)
        focals = [(low * high) ** 0.5, low, high]
    poses = tuple(pose(f) for f in focals)
    if any(p.camera[2] <= rim for p in poses):
        raise CalibrationError("The photo must be taken from above the box.")
    return Calibration(poses, error)


def _focal_for_height(height_of, wanted: float, longer: int) -> float:
    low, high = 0.3 * longer, 5.0 * longer
    if not height_of(low) <= wanted <= height_of(high):
        raise CalibrationError("The camera height entered does not match this photo. Measure from the lens "
                               "straight down to the rim of the box, or leave it empty.")
    for _ in range(30):
        middle = (low + high) / 2
        low, high = (middle, high) if height_of(middle) < wanted else (low, middle)
    return (low + high) / 2
