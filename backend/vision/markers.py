"""Printed marker detection. Reports identity and image position, never height."""
import cv2
import numpy as np

DICTIONARY = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
MAX_PIXELS = 25_000_000


class ImageError(ValueError):
    """The upload is not an image we can use."""


def decode_image(data: bytes, color: bool = False) -> np.ndarray:
    if not data:
        raise ImageError("The image is empty.")
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR if color else cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ImageError("The file is not a readable image.")
    if image.shape[0] * image.shape[1] > MAX_PIXELS:
        raise ImageError(f"The image is larger than {MAX_PIXELS // 1_000_000} megapixels.")
    return image


def detect(image: np.ndarray) -> list[dict]:
    """Markers sorted by id, with corners in pixels (x right, y down)."""
    found = [{"marker_id": i, "corners_px": np.round(c, 1).tolist()} for i, c in find(image)]
    return sorted(found, key=lambda m: m["marker_id"])


def find(image: np.ndarray, precise: bool = False) -> list[tuple[int, np.ndarray]]:
    """(id, corners) for every marker, including repeats of one id."""
    settings = cv2.aruco.DetectorParameters()
    if precise:
        settings.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    # A detector per call: OpenCV does not document sharing one between threads.
    corners, ids, _ = cv2.aruco.ArucoDetector(DICTIONARY, settings).detectMarkers(image)
    return [] if ids is None else [(int(i), c.reshape(4, 2)) for i, c in zip(ids.ravel(), corners)]


def draw(marker_id: int, pixels: int = 400) -> np.ndarray:
    """One marker with the white border it needs to be detected."""
    marker = cv2.aruco.generateImageMarker(DICTIONARY, marker_id, pixels)
    margin = pixels // 4
    return cv2.copyMakeBorder(marker, margin, margin, margin, margin, cv2.BORDER_CONSTANT, value=255)
