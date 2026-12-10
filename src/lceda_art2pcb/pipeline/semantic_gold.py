"""Semantic anime PCB gold accent detectors (`detect_eyes`, restrained iris/pupil & text accents).

Follows authentic high-craft anime Black-Gold ENIG PCB aesthetics:
- Restrained luxury: gold belongs on focal points (eyes/pupils, typography/emblems,
  or a user-chosen object/character), NEVER sprawling across hair, skin, or clothing.
"""

from __future__ import annotations

import gc
import hashlib
import os
import threading
from collections import OrderedDict

import cv2
import numpy as np
from PIL import Image

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

_EYE_LOCK = threading.Lock()
_EYE_BOX_CACHE: OrderedDict[tuple[str, int, int], list[tuple[int, int, int, int, float]]] = (
    OrderedDict()
)
_MAX_EYE_CACHE = 6


def _digest_rgb(rgb: np.ndarray) -> str:
    return hashlib.blake2b(np.ascontiguousarray(rgb).view(np.uint8), digest_size=12).hexdigest()


def detect_anime_eye_boxes(rgb: np.ndarray) -> list[tuple[int, int, int, int, float]]:
    """Detect anime eye bounding boxes `(x0, y0, x1, y1, score)` with LRU caching."""
    h, w = rgb.shape[:2]
    key = (_digest_rgb(rgb), h, w)
    with _EYE_LOCK:
        cached = _EYE_BOX_CACHE.get(key)
        if cached is not None:
            _EYE_BOX_CACHE.move_to_end(key)
            return list(cached)

        try:
            from imgutils.detect import detect_eyes

            pil_rgb = Image.fromarray(rgb)
            raw = detect_eyes(pil_rgb)
            boxes = [
                (
                    max(0, int(round(x0))),
                    max(0, int(round(y0))),
                    min(w, int(round(x1))),
                    min(h, int(round(y1))),
                    float(score),
                )
                for (x0, y0, x1, y1), _, score in raw
                if float(score) >= 0.34 and (x1 - x0) >= 8 and (y1 - y0) >= 6
            ]
            # Handle tilted / upside-down anime portraits when upright pass catches <= 1 eye
            if len(boxes) <= 1:
                rot_raw = detect_eyes(pil_rgb.rotate(180))
                for (rx0, ry0, rx1, ry1), _, score in rot_raw:
                    if float(score) < 0.36:
                        continue
                    bx0, by0 = max(0, w - int(round(rx1))), max(0, h - int(round(ry1)))
                    bx1, by1 = min(w, w - int(round(rx0))), min(h, h - int(round(ry0)))
                    if (bx1 - bx0) < 8 or (by1 - by0) < 6:
                        continue
                    # Skip if overlapping an already-detected upright eye
                    dup = False
                    for ex0, ey0, ex1, ey1, _ in boxes:
                        ix0, iy0 = max(bx0, ex0), max(by0, ey0)
                        ix1, iy1 = min(bx1, ex1), min(by1, ey1)
                        inter = max(0, ix1 - ix0) * max(0, iy1 - iy0)
                        area = max(1, min((bx1 - bx0) * (by1 - by0), (ex1 - ex0) * (ey1 - ey0)))
                        if inter / area > 0.25:
                            dup = True
                            break
                    if not dup:
                        boxes.append((bx0, by0, bx1, by1, float(score)))
        except Exception:
            boxes = []

        _EYE_BOX_CACHE[key] = boxes
        while len(_EYE_BOX_CACHE) > _MAX_EYE_CACHE:
            _EYE_BOX_CACHE.popitem(last=False)
            gc.collect()
        return list(boxes)


def extract_anime_eye_gold_mask(
    rgb: np.ndarray,
    black_mask: np.ndarray,
    safe_mask: np.ndarray,
    *,
    ppmm: float,
) -> np.ndarray:
    """Extract clean iris/pupil gold masks inside detected anime eye boxes.

    Prioritizes colored/luminous irises (avoiding white sclera and black lashes/eyebrows),
    and falls back to the inner non-ink eye region for stylized monochrome/spiral eyes.
    """
    h, w = rgb.shape[:2]
    gold = np.zeros((h, w), dtype=np.uint8)
    boxes = detect_anime_eye_boxes(rgb)
    if not boxes:
        return gold

    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    sat = hsv[:, :, 1].astype(np.float32) / 255.0
    val = hsv[:, :, 2].astype(np.float32) / 255.0
    chroma = np.hypot(lab[:, :, 1] - 128.0, lab[:, :, 2] - 128.0)

    for x0, y0, x1, y1, _ in boxes:
        bw, bh = x1 - x0, y1 - y0
        if bw < 6 or bh < 6:
            continue
        # Soft elliptical eye-interior ROI (shrinks away eyelashes/eyebrows/skin corners)
        roi_ellipse = np.zeros((bh, bw), dtype=np.uint8)
        cv2.ellipse(
            roi_ellipse,
            (bw // 2, bh // 2),
            (max(2, int(round(bw * 0.44))), max(2, int(round(bh * 0.44)))),
            0,
            0,
            360,
            255,
            -1,
        )

        roi_blk = black_mask[y0:y1, x0:x1]
        roi_sat = sat[y0:y1, x0:x1]
        roi_val = val[y0:y1, x0:x1]
        roi_chr = chroma[y0:y1, x0:x1]

        # 1) Prefer vivid colored iris pixels (never white sclera, never black lash ink!)
        colored_iris = (
            (roi_ellipse > 0)
            & (roi_blk == 0)
            & (roi_sat >= 0.28)
            & (roi_chr >= 22.0)
            & (roi_val >= 0.22)
        ).astype(np.uint8) * 255

        min_eye_px = max(12, int(round(bw * bh * 0.06)))
        if int(np.count_nonzero(colored_iris)) >= min_eye_px:
            # Close tiny specular highlight pinholes inside the iris cleanly
            k = max(3, int(round(0.14 * ppmm)) | 1)
            iris = cv2.morphologyEx(
                colored_iris,
                cv2.MORPH_CLOSE,
                cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)),
            )
            iris = cv2.bitwise_and(iris, cv2.bitwise_not(roi_blk))
            gold[y0:y1, x0:x1] = cv2.bitwise_or(gold[y0:y1, x0:x1], iris)
        else:
            # 2) Stylized B&W / spiral eye: highlight the inner pupil cleanly
            inner_pupil = np.zeros((bh, bw), dtype=np.uint8)
            cv2.ellipse(
                inner_pupil,
                (bw // 2, bh // 2),
                (max(2, int(round(bw * 0.30))), max(2, int(round(bh * 0.32)))),
                0,
                0,
                360,
                255,
                -1,
            )
            iris = cv2.bitwise_and(inner_pupil, cv2.bitwise_not(roi_blk))
            if int(np.count_nonzero(iris)) >= max(8, min_eye_px // 2):
                gold[y0:y1, x0:x1] = cv2.bitwise_or(gold[y0:y1, x0:x1], iris)

    gold = cv2.bitwise_and(gold, cv2.bitwise_and(safe_mask, cv2.bitwise_not(black_mask)))
    return gold
