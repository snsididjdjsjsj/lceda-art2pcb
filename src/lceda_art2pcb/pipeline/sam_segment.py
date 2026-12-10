"""Open-source MobileSAM (Tiny-ViT 5M ONNX) interactive click-to-segment engine.

Uses `Acly/MobileSAM` ONNX weights (`mobile_sam_image_encoder.onnx` +
`sam_mask_decoder_single.onnx`) via `onnxruntime` CPUExecutionProvider with per-image
embedding LRU caching (~0.8s first click, ~0.1s per refinement click) and an automatic
offline CIE-Lab flood-region fallback if weights cannot be fetched.
"""

from __future__ import annotations

import gc
import hashlib
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass

import cv2
import numpy as np

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

_SAM_REPO = "Acly/MobileSAM"
_SAM_ENCODER_FILE = "mobile_sam_image_encoder.onnx"
_SAM_DECODER_FILE = "sam_mask_decoder_single.onnx"

_SAM_LOCK = threading.Lock()
_ENCODER_SESSION = None
_DECODER_SESSION = None
_SAM_LOAD_FAILED = False

# Cache (image_embeddings, scale) keyed by (digest, h, w) so subsequent clicks take ~100ms
_EMBED_CACHE: OrderedDict[tuple[str, int, int], tuple[np.ndarray, float]] = OrderedDict()
_MAX_EMBED_CACHE = 3


@dataclass
class SegmentResult:
    """Result of interactive click-to-segment object extraction."""

    mask: np.ndarray  # uint8 (H, W), 0 or 255
    backend: str  # "mobilesam_onnx" or "fallback_lab_region"
    iou_score: float
    coverage_ratio: float


def _digest_rgb(rgb: np.ndarray) -> str:
    return hashlib.blake2b(np.ascontiguousarray(rgb).view(np.uint8), digest_size=12).hexdigest()


def _ensure_mobilesam_sessions():
    """Lazily download & load MobileSAM ONNX encoder/decoder sessions (thread-safe)."""
    global _ENCODER_SESSION, _DECODER_SESSION, _SAM_LOAD_FAILED
    if _ENCODER_SESSION is not None and _DECODER_SESSION is not None:
        return _ENCODER_SESSION, _DECODER_SESSION
    if _SAM_LOAD_FAILED:
        return None, None

    try:
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download

        enc_path = hf_hub_download(_SAM_REPO, _SAM_ENCODER_FILE)
        dec_path = hf_hub_download(_SAM_REPO, _SAM_DECODER_FILE)

        sess_opts = ort.SessionOptions()
        sess_opts.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 2)))
        sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

        _ENCODER_SESSION = ort.InferenceSession(
            enc_path, sess_options=sess_opts, providers=["CPUExecutionProvider"]
        )
        _DECODER_SESSION = ort.InferenceSession(
            dec_path, sess_options=sess_opts, providers=["CPUExecutionProvider"]
        )
        return _ENCODER_SESSION, _DECODER_SESSION
    except Exception:
        _SAM_LOAD_FAILED = True
        return None, None


def _fallback_lab_region_segment(
    rgb: np.ndarray,
    points_norm: list[tuple[float, float, int]],
    safe_mask: np.ndarray | None = None,
) -> SegmentResult:
    """Zero-download offline fallback: edge-preserving CIE Lab flood-connected object mask."""
    h, w = rgb.shape[:2]
    smooth = cv2.bilateralFilter(rgb, d=9, sigmaColor=28, sigmaSpace=20)
    lab = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB).astype(np.float32)

    out_mask = np.zeros((h, w), dtype=np.uint8)
    for nx, ny, lbl in points_norm:
        px = max(0, min(w - 1, int(round(nx * (w - 1)))))
        py = max(0, min(h - 1, int(round(ny * (h - 1)))))
        seed = lab[py, px]
        dist = np.sqrt(
            0.55 * (lab[:, :, 0] - seed[0]) ** 2
            + 1.3 * (lab[:, :, 1] - seed[1]) ** 2
            + 1.3 * (lab[:, :, 2] - seed[2]) ** 2
        )
        similar = (dist <= 26.0).astype(np.uint8) * 255
        n_l, labels, _, _ = cv2.connectedComponentsWithStats(similar, connectivity=8)
        hit = int(labels[py, px])
        if hit > 0:
            comp = (labels == hit).astype(np.uint8) * 255
            if lbl == 1:
                out_mask = cv2.bitwise_or(out_mask, comp)
            else:
                out_mask = cv2.bitwise_and(out_mask, cv2.bitwise_not(comp))

    if safe_mask is not None:
        out_mask = cv2.bitwise_and(out_mask, safe_mask)
    cov = float(np.count_nonzero(out_mask)) / max(1, h * w)
    return SegmentResult(
        mask=out_mask,
        backend="fallback_lab_region",
        iou_score=0.75,
        coverage_ratio=round(cov, 4),
    )


def segment_object_by_points(
    rgb: np.ndarray,
    points_norm: list[tuple[float, float, int]],
    *,
    safe_mask: np.ndarray | None = None,
) -> SegmentResult:
    """Segment a semantic anime/graphic object from normalized click prompts `[(x, y, 1|0), ...]`.

    Args:
        rgb: RGB uint8 image `(H, W, 3)` aligned to the board grid.
        points_norm: List of `(x_norm, y_norm, label)` with `x_norm, y_norm in [0, 1]` and
            `label=1` (positive foreground) or `label=0` (negative background exclusion).
        safe_mask: Optional board safe-copper mask `(H, W)` to clip output inside printable area.
    """
    h, w = rgb.shape[:2]
    if not points_norm:
        return SegmentResult(
            mask=np.zeros((h, w), dtype=np.uint8),
            backend="mobilesam_onnx",
            iou_score=0.0,
            coverage_ratio=0.0,
        )

    with _SAM_LOCK:
        enc_sess, dec_sess = _ensure_mobilesam_sessions()
        if enc_sess is None or dec_sess is None:
            return _fallback_lab_region_segment(rgb, points_norm, safe_mask)

        key = (_digest_rgb(rgb), h, w)
        cached = _EMBED_CACHE.get(key)
        if cached is not None:
            _EMBED_CACHE.move_to_end(key)
            embeddings, scale = cached
        else:
            scale = 1024.0 / float(max(h, w))
            nh = max(1, int(round(h * scale)))
            nw = max(1, int(round(w * scale)))
            resized = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_LINEAR).astype(np.float32)
            embeddings = enc_sess.run(None, {"input_image": resized})[0]
            _EMBED_CACHE[key] = (embeddings, scale)
            while len(_EMBED_CACHE) > _MAX_EMBED_CACHE:
                _EMBED_CACHE.popitem(last=False)
                gc.collect()

        # Meta SAM ONNX prompt convention: append a dummy (0, 0) point with label -1 when no box
        coord_list = [
            [
                max(0.0, min(1.0, float(nx))) * (w - 1) * scale,
                max(0.0, min(1.0, float(ny))) * (h - 1) * scale,
            ]
            for nx, ny, _ in points_norm
        ]
        label_list = [1.0 if int(lbl) == 1 else 0.0 for _, _, lbl in points_norm]
        coord_list.append([0.0, 0.0])
        label_list.append(-1.0)

        point_coords = np.array([coord_list], dtype=np.float32)
        point_labels = np.array([label_list], dtype=np.float32)

        masks, iou_preds, _ = dec_sess.run(
            None,
            {
                "image_embeddings": embeddings,
                "point_coords": point_coords,
                "point_labels": point_labels,
                "mask_input": np.zeros((1, 1, 256, 256), dtype=np.float32),
                "has_mask_input": np.zeros((1,), dtype=np.float32),
                "orig_im_size": np.array([float(h), float(w)], dtype=np.float32),
            },
        )

    mask_bin = (masks[0, 0] > 0.0).astype(np.uint8) * 255
    if mask_bin.shape[:2] != (h, w):
        mask_bin = cv2.resize(mask_bin, (w, h), interpolation=cv2.INTER_NEAREST)

    # Light morphological close removes pinhole edge noise from TinyViT logits
    mask_bin = cv2.morphologyEx(
        mask_bin, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    )
    if safe_mask is not None:
        mask_bin = cv2.bitwise_and(mask_bin, safe_mask)

    iou_val = round(float(np.clip(iou_preds[0, 0], 0.0, 1.0)), 3)
    cov = round(float(np.count_nonzero(mask_bin)) / max(1, h * w), 4)
    return SegmentResult(
        mask=mask_bin,
        backend="mobilesam_onnx",
        iou_score=iou_val,
        coverage_ratio=cov,
    )
