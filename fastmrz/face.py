"""Locate the holder's portrait on a document, using the MRZ to orient the page.

The MRZ fixes the document's orientation and scale: the image is turned so the MRZ
reads left to right, then a face detector (YuNet, run with OpenCV) looks for the
portrait where ICAO 9303 places it relative to the MRZ.
"""
import math
import os
import threading

import cv2
import numpy as np

__all__ = ["FaceDetector", "upright", "find_portrait"]

_DEFAULT_MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "model",
                              "face_detection_yunet_2023mar.onnx")
_SCORE = 0.7          # YuNet confidence needed for a face
_MAX_SIDE = 1024      # images are scaled down to this before detection

# Portrait position relative to the MRZ, in units of the MRZ width W, measured in the upright
# image from the MRZ's left edge (x) and upwards from its top edge (y). On TD2, TD3, MRV-A, MRV-B
# and the French ID card the portrait sits on the left, above the MRZ (sample documents: centre at
# x 0.15-0.20 W, y 0.2-0.4 W). The limits leave room for other layouts and for perspective.
_X_RANGE = (-0.15, 0.55)
_Y_RANGE = (0.0, 0.9)

# Portrait crop around the detected face box (w x h): ICAO head-and-shoulders proportions.
_CROP_W, _CROP_H, _CROP_SHIFT = 1.8, 2.2, 0.05


class FaceDetector:
    """YuNet face detector. Thread safe: each thread gets its own OpenCV detector."""

    def __init__(self, model_path=None):
        self.model_path = str(model_path or _DEFAULT_MODEL)
        if not os.path.isfile(self.model_path):
            raise ValueError("Face detection model not found: %s" % self.model_path)
        self._local = threading.local()

    @property
    def detector(self):
        det = getattr(self._local, "detector", None)
        if det is None:
            det = self._local.detector = _create(self.model_path)
        return det

    def __call__(self, image):
        """Return the faces in a BGR image as ``(x, y, w, h, score)`` tuples, best first."""
        h, w = image.shape[:2]
        scale = min(1.0, _MAX_SIDE / float(max(h, w)))
        if scale < 1.0:
            image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        det = self.detector
        det.setInputSize((image.shape[1], image.shape[0]))
        _, faces = det.detect(image)
        if faces is None:
            return []
        out = [(*(float(v) / scale for v in f[:4]), float(f[14])) for f in faces]
        return sorted(out, key=lambda f: -f[4])


def _create(model_path):
    # OpenCV 5 logs a warning about DNN targets each time a YuNet detector is created; it is harmless
    logging = getattr(getattr(cv2, "utils", None), "logging", None)
    level = None
    if logging is not None:
        try:
            level = logging.getLogLevel()
            logging.setLogLevel(logging.LOG_LEVEL_ERROR)
        except Exception:
            level = None
    try:
        return cv2.FaceDetectorYN.create(model_path, "", (320, 320), _SCORE, 0.3, 50)
    finally:
        if level is not None:
            logging.setLogLevel(level)


def upright(image, quads):
    """Turn ``image`` so the MRZ reads left to right.

    Args:
        image: The image the MRZ was found in.
        quads: The MRZ line quads in text orientation (``MRZReading.quads``).

    Returns:
        ``(rotated image, quad corners in the rotated image as an N x 2 array)``. The canvas
        grows so nothing is cut off; new areas are white.
    """
    (x0, y0), (x1, y1) = quads[0][0], quads[0][1]
    angle = math.degrees(math.atan2(y1 - y0, x1 - x0))
    h, w = image.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 1.0)
    c, s = abs(m[0, 0]), abs(m[0, 1])
    nw, nh = int(h * s + w * c + 0.5), int(h * c + w * s + 0.5)
    m[0, 2] += nw / 2.0 - w / 2.0
    m[1, 2] += nh / 2.0 - h / 2.0
    fill = (255,) * (1 if image.ndim == 2 else image.shape[2])
    rotated = cv2.warpAffine(image, m, (nw, nh), flags=cv2.INTER_LINEAR, borderValue=fill)
    pts = np.array([p for q in quads for p in q], np.float64)
    pts = np.c_[pts, np.ones(len(pts))] @ m.T
    return rotated, pts


def find_portrait(image, quads, mrz_type, detector):
    """Return the portrait crop of the document, or ``None``.

    Args:
        image: BGR image the MRZ was found in.
        quads: MRZ line quads in text orientation.
        mrz_type: The MRZ type; on TD1 cards the MRZ and the portrait are on different sides.
        detector: A :class:`FaceDetector`.
    """
    up, pts = upright(image, quads)
    left, right, top = pts[:, 0].min(), pts[:, 0].max(), pts[:, 1].min()
    width = right - left
    best = None
    for x, y, w, h, score in detector(up):
        cx, cy = x + w / 2.0, y + h / 2.0
        if mrz_type != "TD1":
            # the portrait is on the MRZ side: it must be where the layout puts it
            if not (_X_RANGE[0] <= (cx - left) / width <= _X_RANGE[1]
                    and _Y_RANGE[0] <= (top - cy) / width <= _Y_RANGE[1]):
                continue
        elif pts[:, 0].min() <= cx <= right and pts[:, 1].min() <= cy <= pts[:, 1].max():
            continue    # TD1: the portrait is on the front, so any face that is not on the MRZ itself
        best = (x, y, w, h)
        break           # faces are sorted by score
    if best is None:
        return None
    x, y, w, h = best
    cw, ch = _CROP_W * w, _CROP_H * h
    cx, cy = x + w / 2.0, y + h / 2.0 + _CROP_SHIFT * h
    H, W = up.shape[:2]
    x0, x1 = int(max(0, round(cx - cw / 2))), int(min(W, round(cx + cw / 2)))
    y0, y1 = int(max(0, round(cy - ch / 2))), int(min(H, round(cy + ch / 2)))
    if mrz_type != "TD1":
        y1 = min(y1, int(top))    # the portrait ends above the MRZ
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    return up[y0:y1, x0:x1].copy()
