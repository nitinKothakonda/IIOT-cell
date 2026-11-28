"""Camera capture and colour classification (OpenCV, HSV)."""
from __future__ import annotations

import cv2
import numpy as np


class Camera:
    def __init__(self, source: str = "webcam", roi=None, webcam_index: int = 0):
        self.source, self.roi = source, roi
        if source == "webcam":
            self.cap = cv2.VideoCapture(webcam_index)
            if not self.cap.isOpened():
                raise RuntimeError(f"Camera {webcam_index} didn't open. Try webcam_index: 1 in config.yaml.")
            self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)   # always give the newest frame
            for _ in range(5):          # let auto-exposure settle
                self.cap.read()
        elif source == "screen":
            import mss

            self.sct = mss.mss()
        else:
            raise ValueError(f"Unknown camera source {source!r}")

    def full_frame(self) -> np.ndarray:
        if self.source == "webcam":
            self.cap.grab()             # drop a possibly stale buffered frame
            ok, frame = self.cap.read()
            if not ok:
                raise RuntimeError("Couldn't read a frame from the camera.")
            return frame
        return cv2.cvtColor(np.array(self.sct.grab(self.sct.monitors[1])), cv2.COLOR_BGRA2BGR)

    def grab(self) -> np.ndarray:
        frame = self.full_frame()
        if self.roi:
            x, y, w, h = self.roi
            frame = frame[y:y + h, x:x + w]
        return frame


def classify(img: np.ndarray, classes: dict, min_fraction: float = 0.04):
    """Return (label, confidence). label is a class name from config, or 'none'."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    total = img.shape[0] * img.shape[1]
    shares = {}
    for name, c in classes.items():
        lo = np.array([c["h"][0], c["s"][0], c["v"][0]])
        hi = np.array([c["h"][1], c["s"][1], c["v"][1]])
        shares[name] = float(cv2.inRange(hsv, lo, hi).sum() / 255) / total
    if not shares:
        return "none", 0.0
    label = max(shares, key=shares.get)
    if shares[label] < min_fraction:
        return "none", 0.0
    return label, round(shares[label] / sum(shares.values()), 3)


def hsv_stats(img: np.ndarray) -> str:
    """Median and spread of the brightly coloured pixels, for --calibrate."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    p10, p50, p90 = np.percentile(hsv, [10, 50, 90], axis=0).astype(int)
    return (f"H {p50[0]:3d} ({p10[0]}-{p90[0]})   S {p50[1]:3d} ({p10[1]}-{p90[1]})   "
            f"V {p50[2]:3d} ({p10[2]}-{p90[2]})")


def annotate(img: np.ndarray, label: str, conf: float, verdict: str, lines: list[str]) -> np.ndarray:
    view = cv2.resize(img, (360, max(1, int(360 * img.shape[0] / max(img.shape[1], 1)))))
    colour = {"GOOD": (80, 200, 80), "DEFECT": (60, 60, 230)}.get(verdict, (200, 200, 200))
    cv2.rectangle(view, (0, 0), (view.shape[1] - 1, view.shape[0] - 1), colour, 4)
    cv2.putText(view, f"{verdict}  {label} {conf:.0%}", (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.75, colour, 2)
    panel = np.full((26 * len(lines) + 16, view.shape[1], 3), 30, np.uint8)
    for i, t in enumerate(lines):
        cv2.putText(panel, t, (10, 28 + 26 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (235, 235, 235), 1)
    return np.vstack([view, panel])
