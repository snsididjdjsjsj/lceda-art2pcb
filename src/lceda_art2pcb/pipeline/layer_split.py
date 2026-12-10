"""v6 Physical-DFM PCB art layer splitting with native 3-tone AI woodcut zero-loss support.

Supports 3 automatic input modes for `black_gold_enig`:
1. `tritone_pcb_master`: Already-stylized 3-color (Black / White / ENIG Gold) artwork from
   AI stylizers (e.g. Google Nano Banana 3 / Gemini Image / ComfyUI) or vector editors ->
   100% zero-loss Lab-prototype separation + physical PCB DFM hygiene;
2. `monochrome_woodcut`: High-contrast 2-color B&W woodcut/engraving -> 1:1 unsharp Otsu +
   enclosed dark-field gold accents;
3. `color_illustration`: Offline pure-CV fallback (tiled full-res `lineart_anime` ONNX +
   clutter-filtered cel shadows + strict no-clothing-gold guard).
"""

from __future__ import annotations

import gc
import hashlib
import math
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from skimage.filters import apply_hysteresis_threshold

from lceda_art2pcb.domain.models import CraftPresetId, GoldStrategy, TextOverlayItem
from lceda_art2pcb.pipeline.preprocess import (
    PreparedArtwork,
    _extract_subject_alpha,
    _rasterize_polygon,
)

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

# Serialize heavy ONNX / numpy allocations across FastAPI worker threads to prevent OOM spikes
_INFERENCE_LOCK = threading.Lock()
_LINEART_CACHE: OrderedDict[tuple[str, int, int, float], tuple[np.ndarray, np.ndarray, str]] = (
    OrderedDict()
)
_SUBJECT_CACHE: OrderedDict[tuple[str, int, int], np.ndarray] = OrderedDict()
_MAX_CACHE_ITEMS = 4


def _rgb_cache_digest(rgb: np.ndarray) -> str:
    """Fast deterministic fingerprint of an RGB image buffer."""
    return hashlib.blake2b(np.ascontiguousarray(rgb).view(np.uint8), digest_size=12).hexdigest()


def _get_cached_neural_lineart(
    rgb: np.ndarray,
    ppmm: float,
) -> tuple[np.ndarray, np.ndarray, str]:
    """Thread-safe cached wrapper around `_extract_neural_lineart`."""
    h, w = rgb.shape[:2]
    key = (_rgb_cache_digest(rgb), h, w, round(float(ppmm), 2))
    with _INFERENCE_LOCK:
        cached = _LINEART_CACHE.get(key)
        if cached is not None:
            _LINEART_CACHE.move_to_end(key)
            return cached[0].copy(), cached[1].copy(), cached[2]

        full, strong, backend = _extract_neural_lineart(rgb, ppmm)
        _LINEART_CACHE[key] = (full.copy(), strong.copy(), backend)
        while len(_LINEART_CACHE) > _MAX_CACHE_ITEMS:
            _LINEART_CACHE.popitem(last=False)
            gc.collect()
        return full, strong, backend


def _get_cached_subject_mask(rgb: np.ndarray) -> np.ndarray:
    """Thread-safe cached wrapper around `_extract_subject_alpha`."""
    h, w = rgb.shape[:2]
    key = (_rgb_cache_digest(rgb), h, w)
    with _INFERENCE_LOCK:
        cached = _SUBJECT_CACHE.get(key)
        if cached is not None:
            _SUBJECT_CACHE.move_to_end(key)
            return cached.copy()

        try:
            mask, _ = _extract_subject_alpha(Image.fromarray(rgb), need_cutout=True)
        except Exception:
            mask = np.full((h, w), 255, dtype=np.uint8)
        _SUBJECT_CACHE[key] = mask.copy()
        while len(_SUBJECT_CACHE) > _MAX_CACHE_ITEMS:
            _SUBJECT_CACHE.popitem(last=False)
            gc.collect()
        return mask


@dataclass
class DfmCleanupStats:
    """Quantified DFM cleanup and craft composition metrics."""

    min_feature_mm: float
    detected_input_style: str = "color_illustration"
    lineart_backend: str = "neural:lineart_anime_tiled"
    speckles_removed_gold: int = 0
    speckles_removed_silk: int = 0
    speckles_removed_ink: int = 0
    silk_over_gold_removed_px: int = 0
    halftone_dots_kept: int = 0
    halftone_dots_dropped_too_small: int = 0
    black_ratio: float = 0.0
    gold_ratio: float = 0.0
    white_ratio: float = 0.0


@dataclass
class CraftMasks:
    """Binary physical layer masks aligned to the PreparedArtwork pixel grid."""

    preset_id: CraftPresetId
    copper_mask: np.ndarray  # Continuous copper plane (0/255)
    solder_mask_open: np.ndarray  # Solder mask opening -> exposed ENIG gold (0/255)
    silkscreen_mask: np.ndarray  # Crisp white silkscreen ink (0/255)
    color_silk_rgb: np.ndarray | None  # RGB image for white_color_silk preset
    dfm_stats: DfmCleanupStats


def _remove_small_components(mask: np.ndarray, min_area_px: int) -> tuple[np.ndarray, int]:
    """Drop tiny disconnected dust specks without eroding intentional continuous ink lines."""
    if min_area_px <= 1:
        return mask, 0
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    cleaned = np.zeros_like(mask)
    removed = 0
    for label_id in range(1, num_labels):
        area = int(stats[label_id, cv2.CC_STAT_AREA])
        if area >= min_area_px:
            cleaned[labels == label_id] = 255
        else:
            removed += 1
    return cleaned, removed


def _unsharp_gray(gray: np.ndarray, sigma: float = 1.0, amount: float = 0.50) -> np.ndarray:
    """Edge-enhancing unsharp mask for razor-crisp lineart and typography binarization."""
    f = gray.astype(np.float32)
    blur = cv2.GaussianBlur(f, (0, 0), sigmaX=sigma, sigmaY=sigma)
    sharp = f * (1.0 + amount) - blur * amount
    return np.clip(sharp, 0.0, 255.0).astype(np.uint8)


def _xdog_fallback_ink(rgb: np.ndarray, ppmm: float) -> tuple[np.ndarray, np.ndarray]:
    """Offline fallback lineart extractor if neural ONNX model is unavailable."""
    smooth = cv2.bilateralFilter(rgb, d=5, sigmaColor=24, sigmaSpace=24)
    gray = cv2.cvtColor(smooth, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
    sigma = max(0.8, min(1.4, ppmm / 26.0))
    g1 = cv2.GaussianBlur(gray, (0, 0), sigmaX=sigma, sigmaY=sigma)
    g2 = cv2.GaussianBlur(gray, (0, 0), sigmaX=sigma * 1.6, sigmaY=sigma * 1.6)
    diff = g1 - 0.99 * g2
    resp = np.where(diff >= -0.005, 1.0, 1.0 + np.tanh(35.0 * (diff + 0.005)))
    ink = ((1.0 - np.clip(resp, 0.0, 1.0)) * 255.0).astype(np.uint8)
    full = apply_hysteresis_threshold(ink, 40, 115).astype(np.uint8) * 255
    strong = (ink >= 120).astype(np.uint8) * 255
    return full, strong


def _infer_lineart_anime_tiled(rgb: np.ndarray) -> np.ndarray:
    """Run ControlNet `lineart_anime` ONNX at full native resolution via 2x2 overlapping tiles."""
    from imgutils.edge import edge_image_with_lineart_anime

    h, w = rgb.shape[:2]
    if max(h, w) <= 1500:
        line_pil = edge_image_with_lineart_anime(
            Image.fromarray(rgb), backcolor="white", forecolor="black"
        )
        return np.asarray(line_pil.convert("L"), dtype=np.uint8)

    max_work = 3000
    scale = min(1.0, max_work / max(h, w))
    if scale < 1.0:
        work = cv2.resize(
            rgb,
            (max(64, int(round(w * scale))), max(64, int(round(h * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        work = rgb

    wh, ww = work.shape[:2]
    rows, cols = 2, 2
    overlap = max(96, int(round(min(wh, ww) * 0.10)))
    th, tw = wh // rows, ww // cols

    acc = np.zeros((wh, ww), dtype=np.float32)
    wsum = np.zeros((wh, ww), dtype=np.float32)

    for r in range(rows):
        for c in range(cols):
            y0 = max(0, r * th - overlap)
            y1 = min(wh, (r + 1) * th + overlap if r < rows - 1 else wh)
            x0 = max(0, c * tw - overlap)
            x1 = min(ww, (c + 1) * tw + overlap if c < cols - 1 else ww)

            tile_pil = Image.fromarray(work[y0:y1, x0:x1])
            tile_out = edge_image_with_lineart_anime(
                tile_pil, backcolor="white", forecolor="black"
            )
            tile_gray = np.asarray(tile_out.convert("L"), dtype=np.float32)

            wy = np.ones(y1 - y0, dtype=np.float32)
            wx = np.ones(x1 - x0, dtype=np.float32)
            if y0 > 0:
                wy[:overlap] = np.linspace(0.05, 1.0, overlap)
            if y1 < wh:
                wy[-overlap:] = np.linspace(1.0, 0.05, overlap)
            if x0 > 0:
                wx[:overlap] = np.linspace(0.05, 1.0, overlap)
            if x1 < ww:
                wx[-overlap:] = np.linspace(1.0, 0.05, overlap)

            weight = wy[:, None] * wx[None, :]
            acc[y0:y1, x0:x1] += tile_gray * weight
            wsum[y0:y1, x0:x1] += weight

    merged = (acc / np.maximum(wsum, 1e-6)).astype(np.uint8)
    if merged.shape[:2] != (h, w):
        merged = cv2.resize(merged, (w, h), interpolation=cv2.INTER_LANCZOS4)
    return merged


def _extract_neural_lineart(
    rgb: np.ndarray,
    ppmm: float,
) -> tuple[np.ndarray, np.ndarray, str]:
    """Run full-resolution tiled `lineart_anime` + ridge sharpening + hysteresis."""
    try:
        line_gray = _infer_lineart_anime_tiled(rgb)
        ink = (255 - line_gray).astype(np.float32)

        blur = cv2.GaussianBlur(ink, (0, 0), sigmaX=1.1, sigmaY=1.1)
        sharp_ink = np.clip(ink * 1.55 - blur * 0.55, 0.0, 255.0)

        crisp_ink = apply_hysteresis_threshold(sharp_ink, 28.0, 76.0).astype(np.uint8) * 255
        strong_core = (sharp_ink >= 145.0).astype(np.uint8) * 255
        k_cross = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
        strong_clean = cv2.dilate(strong_core, k_cross)

        combined = cv2.bitwise_or(crisp_ink, strong_clean)
        combined = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, k_cross)
        return combined, strong_clean, "neural:lineart_anime_tiled"
    except Exception:
        full, strong = _xdog_fallback_ink(rgb, ppmm)
        return full, strong, "fallback:xdog+hysteresis"


def _detect_monochrome_woodcut(rgb: np.ndarray, safe_mask: np.ndarray) -> bool:
    """Detect whether the input is already a high-contrast 2-color B&W woodcut/engraving."""
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    valid = safe_mask > 0
    if not np.any(valid):
        return False
    mean_sat = float(np.mean(hsv[:, :, 1][valid]))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)[valid]
    mid_ratio = float(np.mean((gray > 45) & (gray < 210)))
    return mean_sat < 18.0 and mid_ratio < 0.16


def _detect_tritone_pcb_art(rgb: np.ndarray, safe_mask: np.ndarray) -> bool:
    """Detect whether input is an already-stylized 3-tone (Black / White / Gold) PCB master.

    This handles outputs from AI PCB stylizers (Nano Banana 3, Gemini, Flux, ComfyUI) or
    artist-prepared 3-color vector artwork directly with zero-loss separation.
    """
    valid = safe_mask > 0
    if not np.any(valid):
        return False

    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    h = hsv[:, :, 0][valid]
    s = hsv[:, :, 1][valid]
    v = hsv[:, :, 2][valid]

    is_black = (v <= 75) | ((s <= 48) & (v <= 115))
    is_white = (s <= 45) & (v >= 185)
    # Warm metallic gold/amber/ochre hue range in OpenCV HSV (0..179): 10..36
    is_gold = (h >= 10) & (h <= 36) & (s >= 42) & (v >= 80)
    # Vivid non-gold chromatic colors (pink/blue/purple/green/red) indicate a full-color image.
    is_non_gold_color = (s >= 55) & (v >= 72) & ~((h >= 8) & (h <= 38))

    gold_ratio = float(np.mean(is_gold))
    non_gold_ratio = float(np.mean(is_non_gold_color))
    tritone_coverage = float(np.mean(is_black | is_white | is_gold))

    return gold_ratio >= 0.008 and non_gold_ratio < 0.020 and tritone_coverage >= 0.86


def _split_tritone_black_gold_enig(
    art: PreparedArtwork,
    safe_mask: np.ndarray,
    min_feature_mm: float,
) -> CraftMasks:
    """Zero-loss perceptual Lab separation for 3-tone (Black / White / Gold) PCB woodcut masters."""
    total_safe = max(1, int(np.count_nonzero(safe_mask)))
    valid = safe_mask > 0

    # Light edge-preserving unsharp on luminance keeps AI anti-aliased contours razor-crisp.
    lab_raw = cv2.cvtColor(art.rgb, cv2.COLOR_RGB2LAB)
    l_sharp = _unsharp_gray(lab_raw[:, :, 0], sigma=0.85, amount=0.35).astype(np.float32)
    a_chan = lab_raw[:, :, 1].astype(np.float32)
    b_chan = lab_raw[:, :, 2].astype(np.float32)

    hsv = cv2.cvtColor(art.rgb, cv2.COLOR_RGB2HSV)
    h_chan = hsv[:, :, 0]
    s_chan = hsv[:, :, 1]
    v_chan = hsv[:, :, 2]

    # Estimate actual adaptive Lab prototypes for Black, White, and Gold from this image!
    gold_seed = valid & (h_chan >= 10) & (h_chan <= 36) & (s_chan >= 55) & (v_chan >= 90)
    black_seed = valid & (l_sharp <= 55.0)
    white_seed = valid & (l_sharp >= 215.0) & (s_chan <= 35)

    p_black = (
        np.array(
            [
                float(np.median(l_sharp[black_seed])),
                float(np.median(a_chan[black_seed])),
                float(np.median(b_chan[black_seed])),
            ],
            dtype=np.float32,
        )
        if int(np.count_nonzero(black_seed)) >= 100
        else np.array([10.0, 128.0, 128.0], dtype=np.float32)
    )
    p_white = (
        np.array(
            [
                float(np.median(l_sharp[white_seed])),
                float(np.median(a_chan[white_seed])),
                float(np.median(b_chan[white_seed])),
            ],
            dtype=np.float32,
        )
        if int(np.count_nonzero(white_seed)) >= 100
        else np.array([250.0, 128.0, 128.0], dtype=np.float32)
    )
    p_gold = (
        np.array(
            [
                float(np.median(l_sharp[gold_seed])),
                float(np.median(a_chan[gold_seed])),
                float(np.median(b_chan[gold_seed])),
            ],
            dtype=np.float32,
        )
        if int(np.count_nonzero(gold_seed)) >= 100
        else np.array([175.0, 136.0, 185.0], dtype=np.float32)
    )

    # Nearest-prototype Lab classification cleanly resolves anti-aliased border pixels without
    # creating gray halos or jagged step artifacts!
    d_black = (
        (l_sharp - p_black[0]) ** 2
        + (a_chan - p_black[1]) ** 2
        + (b_chan - p_black[2]) ** 2
    )
    d_white = (
        (l_sharp - p_white[0]) ** 2
        + (a_chan - p_white[1]) ** 2
        + (b_chan - p_white[2]) ** 2
    )
    # Weight chromatic distance (b*) slightly higher for gold so dark-gold anti-aliased edge
    # pixels next to black outlines stay clean rather than turning into gold fringes.
    d_gold = (
        (l_sharp - p_gold[0]) ** 2
        + 1.3 * (a_chan - p_gold[1]) ** 2
        + 1.3 * (b_chan - p_gold[2]) ** 2
    )

    # Guard gold pixels so neutral gray transition pixels between black and white never flip gold!
    gold_allowed = (b_chan >= 142.0) & (s_chan >= 42) & (h_chan >= 8) & (h_chan <= 38)
    d_gold_guarded = np.where(gold_allowed, d_gold, 1e12)

    is_gold = valid & (d_gold_guarded < d_black) & (d_gold_guarded < d_white)
    is_black = valid & ~is_gold & (d_black <= d_white)
    is_white = valid & ~is_gold & ~is_black

    gold_raw = is_gold.astype(np.uint8) * 255
    black_raw = is_black.astype(np.uint8) * 255
    white_raw = is_white.astype(np.uint8) * 255

    # Physical PCB DFM dust filter: strip microscopic unprintable confetti (< 0.11mm²).
    min_dust = max(4, int(round((min_feature_mm * art.ppmm) ** 2 * 0.25)))
    gold_clean, gold_removed = _remove_small_components(gold_raw, min_dust)
    black_clean, ink_removed = _remove_small_components(black_raw, min_dust)

    # Enforce zero silk-over-gold overlap strictly.
    silk_raw = cv2.bitwise_and(
        safe_mask, cv2.bitwise_not(cv2.bitwise_or(black_clean, gold_clean))
    )
    silk_over_gold = int(np.count_nonzero(cv2.bitwise_and(white_raw, gold_clean)))
    silk_final, silk_removed = _remove_small_components(silk_raw, min_dust)

    return CraftMasks(
        preset_id=CraftPresetId.BLACK_GOLD_ENIG,
        copper_mask=safe_mask.copy(),
        solder_mask_open=gold_clean,
        silkscreen_mask=silk_final,
        color_silk_rgb=None,
        dfm_stats=DfmCleanupStats(
            min_feature_mm=min_feature_mm,
            detected_input_style="tritone_pcb_master",
            lineart_backend="direct:tritone_lab_zero_loss",
            speckles_removed_gold=gold_removed,
            speckles_removed_silk=silk_removed,
            speckles_removed_ink=ink_removed,
            silk_over_gold_removed_px=silk_over_gold,
            black_ratio=round(float(np.count_nonzero(black_clean)) / total_safe, 4),
            gold_ratio=round(float(np.count_nonzero(gold_clean)) / total_safe, 4),
            white_ratio=round(float(np.count_nonzero(silk_final)) / total_safe, 4),
        ),
    )


def _extract_cel_cast_shadows(
    rgb: np.ndarray,
    subject_mask: np.ndarray,
    deep_dark: np.ndarray,
    safe_mask: np.ndarray,
    ppmm: float,
) -> np.ndarray:
    """Extract clean comic cast-shadow planes while rejecting Dalmatian/lace speckled noise."""
    h, w = safe_mask.shape
    subj_valid = (subject_mask > 0) & (safe_mask > 0) & (deep_dark == 0)
    if int(np.count_nonzero(subj_valid)) < 400:
        return np.zeros_like(safe_mask)

    max_side = 1800
    scale = min(1.0, max_side / max(h, w))
    if scale < 1.0:
        sw, sh = max(64, int(round(w * scale))), max(64, int(round(h * scale)))
        small = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA)
        cel_small = cv2.bilateralFilter(small, d=7, sigmaColor=24, sigmaSpace=14)
        cel_small = cv2.bilateralFilter(cel_small, d=7, sigmaColor=20, sigmaSpace=10)
        cel_rgb = cv2.resize(cel_small, (w, h), interpolation=cv2.INTER_LINEAR)
    else:
        cel_rgb = cv2.bilateralFilter(rgb, d=7, sigmaColor=24, sigmaSpace=14)

    l_cel = cv2.cvtColor(cel_rgb, cv2.COLOR_RGB2LAB)[:, :, 0].astype(np.float32)

    sigma_ref = max(28.0, max(h, w) * 0.055)
    l_ref = cv2.GaussianBlur(l_cel, (0, 0), sigmaX=sigma_ref, sigmaY=sigma_ref)
    shadow_drop = l_ref - l_cel

    subj_l = l_cel[subj_valid]
    p75_l = float(np.percentile(subj_l, 75))
    p20_l = float(np.percentile(subj_l, 20))
    if (p75_l - p20_l) < 28.0:
        return np.zeros_like(safe_mask)

    cand = (
        subj_valid
        & (
            ((l_cel <= min(160.0, p75_l - 40.0)) & (shadow_drop >= 34.0))
            | ((l_cel <= min(140.0, p75_l - 54.0)) & (shadow_drop >= 22.0))
        )
    ).astype(np.uint8) * 255

    k_small = max(3, int(round(0.18 * ppmm)) | 1)
    cand = cv2.morphologyEx(
        cand, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_small, k_small))
    )
    cand = cv2.morphologyEx(
        cand, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_small, k_small))
    )
    cand = cv2.bitwise_and(cand, safe_mask)

    # Reject Dalmatian/lace speckled components (high hole count + low solidity)!
    num_l, labels, stats, _ = cv2.connectedComponentsWithStats(cand, connectivity=8)
    clean_shadows = np.zeros_like(cand)
    min_block = max(40, int(round((0.55 * ppmm) ** 2)))
    for lid in range(1, num_l):
        area = int(stats[lid, cv2.CC_STAT_AREA])
        if area < min_block:
            continue
        x, y, bw, bh, _ = stats[lid]
        roi = (labels[y : y + bh, x : x + bw] == lid).astype(np.uint8) * 255
        cnts, hier = cv2.findContours(roi, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        hole_count = sum(1 for h_row in (hier[0] if hier is not None else []) if h_row[3] != -1)
        if hole_count >= 5 and (area / max(1, bw * bh)) < 0.55:
            continue
        clean_shadows[y : y + bh, x : x + bw][roi > 0] = 255

    subj_px = max(1, int(np.count_nonzero(subj_valid)))
    if int(np.count_nonzero(clean_shadows)) / subj_px > 0.25:
        clean_shadows = (
            subj_valid & (l_cel <= min(138.0, p75_l - 54.0)) & (shadow_drop >= 38.0)
        ).astype(np.uint8) * 255
        clean_shadows = cv2.morphologyEx(
            clean_shadows,
            cv2.MORPH_OPEN,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_small, k_small)),
        )
        clean_shadows = cv2.bitwise_and(clean_shadows, safe_mask)

    return clean_shadows


def _extract_dark_field_typography(
    rgb: np.ndarray,
    deep_dark: np.ndarray,
    strong_ink: np.ndarray,
    subject_mask: np.ndarray,
    safe_mask: np.ndarray,
    *,
    min_feature_mm: float,
    ppmm: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Preserve crisp bright typography inside graphic dark backdrops (NEVER inside clothing!)."""
    h, w = safe_mask.shape
    total_safe = max(1, int(np.count_nonzero(safe_mask)))
    raw_gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    sharp_gray = _unsharp_gray(raw_gray, sigma=1.0, amount=0.55)

    k_solid = max(5, int(round(0.45 * ppmm)) | 1)
    solid_dark = cv2.morphologyEx(
        deep_dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_solid, k_solid))
    )
    num_d, d_labels, d_stats, _ = cv2.connectedComponentsWithStats(solid_dark, connectivity=8)

    dark_halo = cv2.dilate(
        solid_dark, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13))
    )

    compact_badge_mask = np.zeros_like(safe_mask)
    for did in range(1, num_d):
        d_area = int(d_stats[did, cv2.CC_STAT_AREA])
        dx, dy, dbw, dbh, _ = d_stats[did]
        area_ratio = d_area / total_safe
        near_edge = dx < w * 0.12 or (dx + dbw) > w * 0.88 or dy < h * 0.12 or (dy + dbh) > h * 0.88
        rect_fill = d_area / max(1, dbw * dbh)
        if area_ratio < 0.045 and near_edge and rect_fill >= 0.45:
            compact_badge_mask[d_labels == did] = 255
    compact_badge_halo = cv2.dilate(
        compact_badge_mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13))
    )

    dark_cavity_zone = np.zeros_like(safe_mask)
    dark_field_gold = np.zeros_like(safe_mask)
    dark_field_white = np.zeros_like(safe_mask)

    # Physical DFM floor: ignore unprintable microscopic copyright dust (< 0.25mm height!).
    min_glyph_area = max(8, int(round((min_feature_mm * ppmm) ** 2 * 0.45)))
    min_glyph_dim_px = max(4, int(round(0.32 * ppmm)))
    max_cavity_area = int(total_safe * 0.085)

    def _scan_barrier(
        barrier: np.ndarray,
        *,
        min_area: int,
        min_touch: float,
        min_bright_p85: float,
        direct_raw_thresh: bool,
    ) -> None:
        bright_raw = cv2.bitwise_and(safe_mask, cv2.bitwise_not(barrier))
        num_c, c_labels, c_stats, _ = cv2.connectedComponentsWithStats(bright_raw, connectivity=8)

        for cid in range(1, num_c):
            area = int(c_stats[cid, cv2.CC_STAT_AREA])
            if not (min_area <= area <= max_cavity_area):
                continue
            x, y, bw, bh, _ = c_stats[cid]
            if max(bw, bh) < min_glyph_dim_px:
                continue
            # Reject board-edge / bottom leg-gap pockets (never genuine enclosed typography!)
            if x <= 4 or y <= 4 or (x + bw) >= w - 4 or (y + bh) >= int(h * 0.93):
                continue
            # Reject giant amorphous cavities (e.g. gap between skirt and tail) that aren't text
            if area > int(total_safe * 0.024) and (area / max(1, bw * bh)) > 0.52:
                continue

            comp_roi = (c_labels[y : y + bh, x : x + bw] == cid).astype(np.uint8) * 255
            # Reject skin/lace gaps sitting heavily inside the character's dark clothing!
            subj_overlap = float(
                np.count_nonzero(cv2.bitwise_and(comp_roi, subject_mask[y : y + bh, x : x + bw]))
            ) / max(1, area)
            if subj_overlap > 0.72:
                continue

            border = cv2.subtract(cv2.dilate(comp_roi, np.ones((3, 3), np.uint8)), comp_roi)
            bpx = int(np.count_nonzero(border))
            if bpx == 0:
                continue

            halo_roi = dark_halo[y : y + bh, x : x + bw]
            dark_touch = int(np.count_nonzero(cv2.bitwise_and(border, halo_roi)))
            if dark_touch / bpx < min_touch:
                continue

            pad = max(3, int(round(0.16 * ppmm)))
            x0, y0 = max(0, x - pad), max(0, y - pad)
            x1, y1 = min(w, x + bw + pad), min(h, y + bh + pad)

            comp_padded = np.zeros((y1 - y0, x1 - x0), dtype=np.uint8)
            comp_padded[y - y0 : y - y0 + bh, x - x0 : x - x0 + bw] = comp_roi
            cavity_dil = cv2.dilate(
                comp_padded,
                cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (pad * 2 + 1, pad * 2 + 1)),
            )

            patch_gray = sharp_gray[y0:y1, x0:x1]
            comp_vals = patch_gray[comp_padded > 0]
            if comp_vals.size < 4:
                continue

            patch_vals = patch_gray[cavity_dil > 0]
            lo_v = float(np.percentile(patch_vals, 15))
            p85_comp = float(np.percentile(comp_vals, 85))
            hi_v = max(p85_comp, float(np.percentile(patch_vals, 94)))
            contrast = p85_comp - lo_v
            if p85_comp < min_bright_p85 or contrast < 68.0:
                continue

            if hi_v >= 225.0 and area >= int(round((0.8 * ppmm) ** 2)):
                factor = 0.62
            elif direct_raw_thresh and area < int(round((0.8 * ppmm) ** 2)):
                factor = 0.36
            else:
                factor = 0.48
            local_t = max(86.0, min(200.0, lo_v + (hi_v - lo_v) * factor))
            crisp_glyph = ((patch_gray >= local_t) & (cavity_dil > 0)).astype(np.uint8) * 255

            allowed = cv2.bitwise_or(
                cv2.dilate(comp_padded, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))),
                deep_dark[y0:y1, x0:x1],
            )
            crisp_glyph = cv2.bitwise_and(crisp_glyph, allowed)

            dark_cavity_zone[y0:y1, x0:x1] = cv2.bitwise_or(
                dark_cavity_zone[y0:y1, x0:x1],
                cv2.bitwise_and(cavity_dil, allowed),
            )

            badge_roi = compact_badge_halo[y : y + bh, x : x + bw]
            badge_touch = int(np.count_nonzero(cv2.bitwise_and(border, badge_roi)))
            if badge_touch / bpx >= 0.45:
                dark_field_white[y0:y1, x0:x1] = cv2.bitwise_or(
                    dark_field_white[y0:y1, x0:x1], crisp_glyph
                )
            else:
                dark_field_gold[y0:y1, x0:x1] = cv2.bitwise_or(
                    dark_field_gold[y0:y1, x0:x1], crisp_glyph
                )

    text_barrier = cv2.bitwise_and(deep_dark, (sharp_gray < 104).astype(np.uint8) * 255)
    _scan_barrier(
        text_barrier,
        min_area=min_glyph_area,
        min_touch=0.72,
        min_bright_p85=122.0,
        direct_raw_thresh=True,
    )

    hero_min_area = max(180, int(round((1.0 * ppmm) ** 2)))
    _scan_barrier(
        cv2.bitwise_or(deep_dark, strong_ink),
        min_area=hero_min_area,
        min_touch=0.56,
        min_bright_p85=165.0,
        direct_raw_thresh=False,
    )

    if int(np.count_nonzero(dark_field_gold)) / total_safe > 0.22:
        dark_field_gold[:] = 0
    return dark_cavity_zone, dark_field_gold, dark_field_white


def _promote_enclosed_dark_field_accents(
    bright_mask: np.ndarray,
    solid_dark_blocks: np.ndarray,
    safe_mask: np.ndarray,
    *,
    width_px: int,
    height_px: int,
    min_area_px: int,
    max_ratio: float = 0.08,
) -> np.ndarray:
    """Promote crisp bright typography/emblems enclosed inside solid dark blocks to ENIG gold."""
    gold_mask = np.zeros_like(safe_mask)
    total_safe = max(1, int(np.count_nonzero(safe_mask)))
    max_accent_area = int(total_safe * max_ratio)

    dark_halo = cv2.dilate(
        solid_dark_blocks, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
    )
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(bright_mask, connectivity=8)

    for lid in range(1, num_labels):
        area = int(stats[lid, cv2.CC_STAT_AREA])
        if not (min_area_px <= area <= max_accent_area):
            continue
        x, y, bw, bh, _ = stats[lid]
        if x <= 2 or y <= 2 or (x + bw) >= width_px - 2 or (y + bh) >= height_px - 2:
            continue
        comp_roi = (labels[y : y + bh, x : x + bw] == lid).astype(np.uint8) * 255
        border = cv2.subtract(cv2.dilate(comp_roi, np.ones((3, 3), np.uint8)), comp_roi)
        bpx = int(np.count_nonzero(border))
        if bpx == 0:
            continue
        halo_roi = dark_halo[y : y + bh, x : x + bw]
        dark_touch = int(np.count_nonzero(cv2.bitwise_and(border, halo_roi)))
        if dark_touch / bpx >= 0.78:
            gold_mask[y : y + bh, x : x + bw][comp_roi > 0] = 255

    if int(np.count_nonzero(gold_mask)) / total_safe > 0.22:
        gold_mask[:] = 0
    return gold_mask


def _extract_semantic_gold_accents(
    rgb: np.ndarray,
    subject_mask: np.ndarray,
    deep_dark: np.ndarray,
    black_mask: np.ndarray,
    dark_field_gold: np.ndarray,
    safe_mask: np.ndarray,
    *,
    min_feature_mm: float,
    ppmm: float,
) -> tuple[np.ndarray, int]:
    """Restrained luxury ENIG gold: dark-field typography + anime eyes + small warm metallic trim.

    NEVER floods background corners, pink hair, clothing, or large midtone slabs with gold.
    """
    from lceda_art2pcb.pipeline.semantic_gold import extract_anime_eye_gold_mask

    total_safe = max(1, int(np.count_nonzero(safe_mask)))
    smooth = cv2.bilateralFilter(rgb, d=5, sigmaColor=24, sigmaSpace=16)
    hsv = cv2.cvtColor(smooth, cv2.COLOR_RGB2HSV)
    lab = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB).astype(np.float32)

    l_chan = lab[:, :, 0]
    sat = hsv[:, :, 1].astype(np.float32) / 255.0
    val = hsv[:, :, 2].astype(np.float32) / 255.0
    hue = hsv[:, :, 0]

    # 1) Keep crisp typography/emblems enclosed inside solid dark backdrops (cap <= 14%)
    gold_raw = (
        dark_field_gold.copy()
        if int(np.count_nonzero(dark_field_gold)) / total_safe <= 0.14
        else np.zeros_like(safe_mask)
    )

    # 2) Anime character iris/pupil gold highlight (classic restrained anime ENIG PCB look!)
    eye_gold = extract_anime_eye_gold_mask(rgb, black_mask, safe_mask, ppmm=ppmm)
    if 0 < int(np.count_nonzero(eye_gold)) / total_safe <= 0.045:
        gold_raw = cv2.bitwise_or(gold_raw, eye_gold)

    # 3) Tiny genuine warm metallic gold/amber ornaments (strictly <= 3% of board!)
    warm_gold_ornaments = (
        (subject_mask > 0)
        & (black_mask == 0)
        & (hue >= 15)
        & (hue <= 30)
        & (sat >= 0.58)
        & (val >= 0.60)
        & (l_chan >= 140.0)
    ).astype(np.uint8) * 255
    min_orn_area = max(16, int(round((0.35 * ppmm) ** 2)))
    warm_gold_ornaments, _ = _remove_small_components(warm_gold_ornaments, min_orn_area)
    if int(np.count_nonzero(warm_gold_ornaments)) / total_safe <= 0.030:
        gold_raw = cv2.bitwise_or(gold_raw, warm_gold_ornaments)

    gold_raw = cv2.bitwise_and(gold_raw, cv2.bitwise_and(safe_mask, cv2.bitwise_not(black_mask)))
    min_gold_area = max(6, int(round((min_feature_mm * ppmm) ** 2 * 0.40)))
    return _remove_small_components(gold_raw, min_gold_area)


def _split_woodcut_black_gold_enig(
    art: PreparedArtwork,
    safe_mask: np.ndarray,
    min_feature_mm: float,
) -> CraftMasks:
    """1:1 Ultra-sharp B&W woodcut mode: unsharp-guided Otsu + Rust vtracer splines."""
    raw_gray = cv2.cvtColor(art.rgb, cv2.COLOR_RGB2GRAY)
    sharp_gray = _unsharp_gray(raw_gray, sigma=1.1, amount=0.55)

    _, white_raw = cv2.threshold(sharp_gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    white_raw = cv2.bitwise_and(white_raw, safe_mask)
    black_raw = cv2.bitwise_and(cv2.bitwise_not(white_raw), safe_mask)

    black_clean, ink_removed = _remove_small_components(black_raw, 2)

    k_blk = max(11, int(round(0.36 * art.ppmm)) | 1)
    black_blocks = cv2.morphologyEx(
        black_clean,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_blk, k_blk)),
    )
    gold_mask = _promote_enclosed_dark_field_accents(
        white_raw,
        black_blocks,
        safe_mask,
        width_px=art.width_px,
        height_px=art.height_px,
        min_area_px=4,
    )

    silk_raw = cv2.bitwise_and(
        safe_mask, cv2.bitwise_not(cv2.bitwise_or(black_clean, gold_mask))
    )
    silk_final, silk_removed = _remove_small_components(silk_raw, 2)

    total_safe = max(1, int(np.count_nonzero(safe_mask)))
    return CraftMasks(
        preset_id=CraftPresetId.BLACK_GOLD_ENIG,
        copper_mask=safe_mask.copy(),
        solder_mask_open=gold_mask,
        silkscreen_mask=silk_final,
        color_silk_rgb=None,
        dfm_stats=DfmCleanupStats(
            min_feature_mm=min_feature_mm,
            detected_input_style="monochrome_woodcut",
            lineart_backend="direct:unsharp_otsu_1to1",
            speckles_removed_ink=ink_removed,
            speckles_removed_silk=silk_removed,
            black_ratio=round(float(np.count_nonzero(black_clean)) / total_safe, 4),
            gold_ratio=round(float(np.count_nonzero(gold_mask)) / total_safe, 4),
            white_ratio=round(float(np.count_nonzero(silk_final)) / total_safe, 4),
        ),
    )


def _split_black_gold_enig(
    art: PreparedArtwork,
    safe_mask: np.ndarray,
    min_feature_mm: float,
    *,
    shadow_depth: int = 68,
    line_weight: float = 1.0,
) -> CraftMasks:
    """Dispatch black-gold ENIG splitting across 3-tone master, B&W woodcut, or color fallback."""
    if _detect_tritone_pcb_art(art.rgb, safe_mask):
        return _split_tritone_black_gold_enig(art, safe_mask, min_feature_mm)
    if _detect_monochrome_woodcut(art.rgb, safe_mask):
        return _split_woodcut_black_gold_enig(art, safe_mask, min_feature_mm)

    total_safe = max(1, int(np.count_nonzero(safe_mask)))

    neural_ink, strong_ink, lineart_backend = _get_cached_neural_lineart(art.rgb, art.ppmm)
    # Apply user line_weight control (0.6 = ultra-fine, 1.0 = default, 1.4..2.0 = bold engraving)
    if line_weight <= 0.82:
        neural_ink = strong_ink.copy()
    elif line_weight >= 1.25:
        k_lw = 3 if line_weight < 1.65 else 5
        neural_ink = cv2.dilate(
            neural_ink, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_lw, k_lw))
        )
    subject_mask = _get_cached_subject_mask(art.rgb)

    smooth = cv2.bilateralFilter(art.rgb, d=5, sigmaColor=28, sigmaSpace=18)
    l_chan = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB)[:, :, 0]
    hsv = cv2.cvtColor(smooth, cv2.COLOR_RGB2HSV)
    sat = hsv[:, :, 1].astype(np.float32) / 255.0
    val = hsv[:, :, 2]

    eff_shadow = max(0, min(120, int(shadow_depth)))
    if eff_shadow <= 4:
        deep_dark = np.zeros_like(safe_mask)
    else:
        deep_dark = (
            ((l_chan <= eff_shadow) | (val <= max(12, eff_shadow - 4)))
            & ~((sat >= 0.55) & (val >= 145))
        ).astype(np.uint8) * 255
        k_sh = max(3, int(round(0.16 * art.ppmm)) | 1)
        deep_dark = cv2.morphologyEx(
            deep_dark, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_sh, k_sh))
        )
        deep_dark = cv2.morphologyEx(
            deep_dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_sh, k_sh))
        )
        deep_dark = cv2.bitwise_and(deep_dark, safe_mask)

    dark_cavity_zone, dark_field_gold, dark_field_white = _extract_dark_field_typography(
        art.rgb,
        deep_dark,
        strong_ink,
        subject_mask,
        safe_mask,
        min_feature_mm=min_feature_mm,
        ppmm=art.ppmm,
    )

    neural_ink_clean = cv2.bitwise_and(neural_ink, cv2.bitwise_not(dark_cavity_zone))
    # Only engage cast cel-shadows when user asks for heavy shadows (>= 82); prevents muddy skirts!
    if eff_shadow >= 82:
        char_shadows = _extract_cel_cast_shadows(
            art.rgb, subject_mask, deep_dark, safe_mask, art.ppmm
        )
    else:
        char_shadows = np.zeros_like(safe_mask)

    dark_text_union = cv2.bitwise_or(dark_field_gold, dark_field_white)
    solid_dark_blocks = cv2.bitwise_or(deep_dark, char_shadows)
    black_raw = cv2.bitwise_or(neural_ink_clean, solid_dark_blocks)
    black_raw = cv2.bitwise_or(
        black_raw, cv2.bitwise_and(dark_cavity_zone, cv2.bitwise_not(dark_text_union))
    )
    black_raw = cv2.bitwise_and(black_raw, cv2.bitwise_not(dark_text_union))
    black_raw = cv2.bitwise_and(black_raw, safe_mask)

    min_dust = max(4, int(round((min_feature_mm * art.ppmm) ** 2 * 0.25)))
    black_clean, ink_removed = _remove_small_components(black_raw, min_dust)

    gold_clean, gold_removed = _extract_semantic_gold_accents(
        art.rgb,
        subject_mask,
        deep_dark,
        black_clean,
        dark_field_gold,
        safe_mask,
        min_feature_mm=min_feature_mm,
        ppmm=art.ppmm,
    )

    gold_interior = cv2.erode(gold_clean, np.ones((3, 3), np.uint8))
    black_clean = cv2.bitwise_and(black_clean, cv2.bitwise_not(gold_interior))

    silk_raw = cv2.bitwise_and(
        safe_mask, cv2.bitwise_not(cv2.bitwise_or(black_clean, gold_clean))
    )
    silk_raw = cv2.bitwise_or(silk_raw, cv2.bitwise_and(dark_field_white, safe_mask))
    silk_final, silk_removed = _remove_small_components(silk_raw, min_dust)

    return CraftMasks(
        preset_id=CraftPresetId.BLACK_GOLD_ENIG,
        copper_mask=safe_mask.copy(),
        solder_mask_open=gold_clean,
        silkscreen_mask=silk_final,
        color_silk_rgb=None,
        dfm_stats=DfmCleanupStats(
            min_feature_mm=min_feature_mm,
            detected_input_style="color_illustration",
            lineart_backend=lineart_backend,
            speckles_removed_gold=gold_removed,
            speckles_removed_silk=silk_removed,
            speckles_removed_ink=ink_removed,
            black_ratio=round(float(np.count_nonzero(black_clean)) / total_safe, 4),
            gold_ratio=round(float(np.count_nonzero(gold_clean)) / total_safe, 4),
            white_ratio=round(float(np.count_nonzero(silk_final)) / total_safe, 4),
        ),
    )


def _split_halftone_retro(
    art: PreparedArtwork,
    safe_mask: np.ndarray,
    min_feature_mm: float,
) -> CraftMasks:
    """Pop-art halftone PCB: fine brushed-gold hex dots + razor-sharp carved neural lineart."""
    total_safe = max(1, int(np.count_nonzero(safe_mask)))

    ink_lines, strong_ink, lineart_backend = _get_cached_neural_lineart(art.rgb, art.ppmm)
    ink_lines = cv2.bitwise_and(ink_lines, safe_mask)

    gray = cv2.cvtColor(art.rgb, cv2.COLOR_RGB2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
    luma = clahe.apply(gray).astype(np.float32) / 255.0
    valid_l = luma[safe_mask > 0]
    if valid_l.size > 0:
        lo = float(np.percentile(valid_l, 5))
        hi = max(lo + 0.15, float(np.percentile(valid_l, 96)))
        luma = np.clip((luma - lo) / (hi - lo), 0.0, 1.0)
    luma = np.power(luma, 1.15)

    min_gap_mm = max(0.20, min_feature_mm)
    pitch_mm = max(1.15, min_feature_mm * 5.8)
    max_r_mm = (pitch_mm - min_gap_mm) / 2.0
    min_r_mm = max(0.14, min_feature_mm * 0.65)

    pitch_px = pitch_mm * art.ppmm
    dy_px = pitch_px * math.sqrt(3.0) / 2.0
    sample_r = max(1, int(round(pitch_px * 0.40)))

    gold_mask = np.zeros_like(safe_mask)
    dots_kept = 0
    dots_dropped = 0

    h, w = safe_mask.shape
    row = 0
    y = dy_px * 0.60
    while y < h - dy_px * 0.40:
        x_offset = (pitch_px * 0.5) if (row % 2 == 1) else 0.0
        x = pitch_px * 0.55 + x_offset
        while x < w - pitch_px * 0.45:
            ix, iy = int(round(x)), int(round(y))
            if 0 <= ix < w and 0 <= iy < h and safe_mask[iy, ix] > 0:
                y0, y1 = max(0, iy - sample_r), min(h, iy + sample_r + 1)
                x0, x1 = max(0, ix - sample_r), min(w, ix + sample_r + 1)
                val = float(np.mean(luma[y0:y1, x0:x1]))
                r_mm = math.sqrt(max(0.0, min(1.0, val))) * max_r_mm
                if r_mm >= min_r_mm:
                    r_px = max(2, int(round(r_mm * art.ppmm)))
                    cv2.circle(gold_mask, (ix, iy), r_px, 255, thickness=-1, lineType=cv2.LINE_8)
                    dots_kept += 1
                elif val > 0.05:
                    dots_dropped += 1
            x += pitch_px
        y += dy_px
        row += 1

    ink_carve = cv2.dilate(strong_ink, np.ones((3, 3), np.uint8))
    gold_mask = cv2.bitwise_and(gold_mask, cv2.bitwise_not(ink_carve))
    gold_mask = cv2.bitwise_and(gold_mask, safe_mask)

    border_outer = art.safe_copper_polygon_mm
    border_inner = border_outer.buffer(-0.35, quad_segs=14)
    silk_mask = np.zeros_like(safe_mask)
    if not border_inner.is_empty:
        frame_poly = border_outer.difference(border_inner)
        silk_mask = _rasterize_polygon(frame_poly, w, h, art.ppmm)

    gold_guard = cv2.dilate(gold_mask, np.ones((3, 3), np.uint8))
    # Use confident `strong_ink` ONLY (prevents faint CNN dark-corner grid noise from becoming
    # thousands of unwanted white silkscreen dots on dark-background photos!).
    white_keylines = cv2.bitwise_and(strong_ink, cv2.bitwise_not(gold_guard))
    min_line_px = max(24, int(round((0.32 * art.ppmm) ** 2)))
    white_keylines, _ = _remove_small_components(white_keylines, min_line_px)
    silk_mask = cv2.bitwise_or(silk_mask, white_keylines)
    silk_mask = cv2.bitwise_and(silk_mask, cv2.bitwise_not(gold_mask))

    return CraftMasks(
        preset_id=CraftPresetId.HALFTONE_RETRO,
        copper_mask=safe_mask.copy(),
        solder_mask_open=gold_mask,
        silkscreen_mask=silk_mask,
        color_silk_rgb=None,
        dfm_stats=DfmCleanupStats(
            min_feature_mm=min_feature_mm,
            detected_input_style="halftone_engraving",
            lineart_backend=lineart_backend,
            halftone_dots_kept=dots_kept,
            halftone_dots_dropped_too_small=dots_dropped,
            gold_ratio=round(float(np.count_nonzero(gold_mask)) / total_safe, 4),
            white_ratio=round(float(np.count_nonzero(silk_mask)) / total_safe, 4),
            black_ratio=round(
                1.0 - float(np.count_nonzero(cv2.bitwise_or(gold_mask, silk_mask))) / total_safe, 4
            ),
        ),
    )


def _split_white_color_silk(
    art: PreparedArtwork,
    safe_mask: np.ndarray,
    min_feature_mm: float,
) -> CraftMasks:
    """Pure white solder mask + edge-to-edge vibrant UV color silkscreen (HASL, zero gold rim)."""
    color_rgb = np.full_like(art.rgb, 255)
    color_rgb[art.board_mask > 0] = art.rgb[art.board_mask > 0]
    total_safe = max(1, int(np.count_nonzero(safe_mask)))

    return CraftMasks(
        preset_id=CraftPresetId.WHITE_COLOR_SILK,
        copper_mask=safe_mask.copy(),
        solder_mask_open=np.zeros_like(safe_mask),
        silkscreen_mask=np.zeros_like(safe_mask),
        color_silk_rgb=color_rgb,
        dfm_stats=DfmCleanupStats(
            min_feature_mm=min_feature_mm,
            detected_input_style="color_silkscreen",
            lineart_backend="direct:color_rgb",
            gold_ratio=0.0,
            white_ratio=round(float(np.count_nonzero(art.board_mask)) / total_safe, 4),
        ),
    )


def _split_cyber_translucent(
    art: PreparedArtwork,
    safe_mask: np.ndarray,
    min_feature_mm: float,
) -> CraftMasks:
    """Cyber FR-4 backlit art: dual-side copper removal + dual-side solder mask opening.

    Bright artwork zones become translucent bare FR-4 windows (no copper, no solder mask) so
    backlight shines cleanly through 0.8mm FR-4, while dark regions keep solid copper + black
    solder mask for 100% opaque contrast.
    """
    total_safe = max(1, int(np.count_nonzero(safe_mask)))
    gray = cv2.cvtColor(art.rgb, cv2.COLOR_RGB2GRAY)
    sharp = _unsharp_gray(gray, sigma=1.0, amount=0.45)

    # Brightest graphic regions become glowing translucent FR-4 windows.
    valid_vals = sharp[safe_mask > 0]
    thresh = float(np.percentile(valid_vals, 58)) if valid_vals.size > 0 else 145.0
    thresh = max(115.0, min(195.0, thresh))
    window_raw = ((sharp >= thresh) & (safe_mask > 0)).astype(np.uint8) * 255

    # Protect thin copper opaque bridges (`>= min_feature_mm`) so board stays mechanically strong.
    k_dfm = max(3, int(round(max(0.20, min_feature_mm) * art.ppmm)) | 1)
    window_clean = cv2.morphologyEx(
        window_raw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_dfm, k_dfm))
    )
    window_clean = cv2.morphologyEx(
        window_clean, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_dfm, k_dfm))
    )
    # Keep a solid opaque copper outer frame (1.2 mm) around the board perimeter!
    inner_poly = art.safe_copper_polygon_mm.buffer(-1.2, quad_segs=14)
    inner_mask = (
        _rasterize_polygon(inner_poly, art.width_px, art.height_px, art.ppmm)
        if not inner_poly.is_empty
        else safe_mask
    )
    window_clean = cv2.bitwise_and(window_clean, inner_mask)
    min_win_px = max(12, int(round((max(0.22, min_feature_mm) * art.ppmm) ** 2)))
    window_clean, dropped_win = _remove_small_components(window_clean, min_win_px)

    # Copper covers everything EXCEPT translucent backlit windows!
    copper_mask = cv2.bitwise_and(safe_mask, cv2.bitwise_not(window_clean))

    # Crisp thin white silkscreen outer frame accents on the opaque perimeter.
    frame_inner = art.safe_copper_polygon_mm.buffer(-0.45, quad_segs=14)
    silk_mask = np.zeros_like(safe_mask)
    if not frame_inner.is_empty:
        frame_poly = art.safe_copper_polygon_mm.difference(frame_inner)
        silk_mask = _rasterize_polygon(frame_poly, art.width_px, art.height_px, art.ppmm)
        silk_mask = cv2.bitwise_and(silk_mask, cv2.bitwise_not(window_clean))

    win_ratio = float(np.count_nonzero(window_clean)) / total_safe
    silk_ratio = float(np.count_nonzero(silk_mask)) / total_safe
    return CraftMasks(
        preset_id=CraftPresetId.CYBER_TRANSLUCENT,
        copper_mask=copper_mask,
        solder_mask_open=window_clean,
        silkscreen_mask=silk_mask,
        color_silk_rgb=None,
        dfm_stats=DfmCleanupStats(
            min_feature_mm=min_feature_mm,
            detected_input_style="cyber_translucent_backlit",
            lineart_backend="direct:fr4_backlit_windows",
            speckles_removed_gold=dropped_win,
            gold_ratio=round(win_ratio, 4),
            white_ratio=round(silk_ratio, 4),
            black_ratio=round(max(0.0, 1.0 - win_ratio - silk_ratio), 4),
        ),
    )


def _build_industrial_corner_frame_gold(
    art: PreparedArtwork,
    safe_mask: np.ndarray,
) -> np.ndarray:
    """Synthesize a crisp industrial corner-bracket ENIG gold frame (Arknights/Endfield vibe)."""
    h, w = safe_mask.shape
    frame = np.zeros((h, w), dtype=np.uint8)
    ys, xs = np.where(safe_mask > 0)
    if len(xs) < 20 or len(ys) < 20:
        return frame
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    bw, bh = x1 - x0, y1 - y0
    arm = max(12, int(round(min(bw, bh) * 0.14)))
    thick = max(4, int(round(0.85 * art.ppmm)))
    inset = max(3, int(round(0.65 * art.ppmm)))

    # 4 precision L-shaped corner brackets
    corners = [
        ((x0 + inset, y0 + inset), (1, 1)),
        ((x1 - inset, y0 + inset), (-1, 1)),
        ((x0 + inset, y1 - inset), (1, -1)),
        ((x1 - inset, y1 - inset), (-1, -1)),
    ]
    for (cx, cy), (dx, dy) in corners:
        hx0, hx1 = sorted((cx, cx + dx * arm))
        hy0, hy1 = sorted((cy, cy + dy * thick))
        cv2.rectangle(frame, (hx0, hy0), (hx1, hy1), 255, thickness=-1)
        vx0, vx1 = sorted((cx, cx + dx * thick))
        vy0, vy1 = sorted((cy, cy + dy * arm))
        cv2.rectangle(frame, (vx0, vy0), (vx1, vy1), 255, thickness=-1)

    # 2 subtle side calibration ticks at vertical midpoint
    mid_y = (y0 + y1) // 2
    tick_len = max(6, int(round(2.4 * art.ppmm)))
    tick_h = max(3, int(round(0.55 * art.ppmm)))
    cv2.rectangle(
        frame,
        (x0 + inset, mid_y - tick_h // 2),
        (x0 + inset + tick_len, mid_y + tick_h // 2),
        255,
        -1,
    )
    cv2.rectangle(
        frame,
        (x1 - inset - tick_len, mid_y - tick_h // 2),
        (x1 - inset, mid_y + tick_h // 2),
        255,
        -1,
    )
    return cv2.bitwise_and(frame, safe_mask)


def _extract_hero_chroma_gold(
    rgb: np.ndarray,
    black_mask: np.ndarray,
    safe_mask: np.ndarray,
    *,
    min_feature_mm: float,
    ppmm: float,
) -> np.ndarray:
    """Map the image's highest-chroma non-skin focal accent color cleanly to ENIG gold."""
    total_safe = max(1, int(np.count_nonzero(safe_mask)))
    smooth = cv2.bilateralFilter(rgb, d=7, sigmaColor=30, sigmaSpace=20)
    hsv = cv2.cvtColor(smooth, cv2.COLOR_RGB2HSV)
    lab = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB).astype(np.float32)

    hue = hsv[:, :, 0].astype(np.float32)
    sat = hsv[:, :, 1].astype(np.float32) / 255.0
    val = hsv[:, :, 2].astype(np.float32) / 255.0
    l_ch = lab[:, :, 0]
    chroma = np.hypot(lab[:, :, 1] - 128.0, lab[:, :, 2] - 128.0)

    # Strict skin-tone guard (never plate anime faces/skin in mirror gold!)
    is_skin = (
        ((hue <= 19.0) | (hue >= 173.0))
        & (sat >= 0.08)
        & (sat <= 0.44)
        & (l_ch >= 152.0)
        & (val >= 0.62)
    )
    eligible = (
        (safe_mask > 0)
        & (black_mask == 0)
        & ~is_skin
        & (val >= 0.36)
        & (sat >= 0.36)
        & (chroma >= 28.0)
    )
    if int(np.count_nonzero(eligible)) < 80:
        return np.zeros_like(safe_mask)

    # Find dominant focal accent hue peak via weighted hue histogram (top saturation wins!)
    h_vals = hue[eligible].astype(np.int32)
    weights = (sat[eligible] ** 2) * np.clip(chroma[eligible] / 40.0, 0.5, 3.0)
    hist, _ = np.histogram(h_vals, bins=36, range=(0, 180), weights=weights)
    peak_bin = int(np.argmax(hist))
    peak_hue = peak_bin * 5.0 + 2.5

    # Circular hue distance in OpenCV [0, 180)
    dh = np.abs(hue - peak_hue)
    dh = np.minimum(dh, 180.0 - dh)
    cand = (eligible & (dh <= 18.0) & (sat >= 0.40)).astype(np.uint8) * 255

    # If overly wide (>22% of board), tighten to the brightest focal highlights
    if int(np.count_nonzero(cand)) / total_safe > 0.22:
        sat_thresh = float(np.percentile(sat[cand > 0], 55))
        cand = (eligible & (dh <= 14.0) & (sat >= max(0.48, sat_thresh))).astype(np.uint8) * 255

    k_c = max(3, int(round(0.16 * ppmm)) | 1)
    cand = cv2.morphologyEx(
        cand, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_c, k_c))
    )
    cand = cv2.bitwise_and(cand, cv2.bitwise_and(safe_mask, cv2.bitwise_not(black_mask)))
    min_area = max(12, int(round((min_feature_mm * ppmm) ** 2 * 0.65)))
    clean, _ = _remove_small_components(cand, min_area)
    return clean


def _extract_eyedropper_gold(
    rgb: np.ndarray,
    black_mask: np.ndarray,
    safe_mask: np.ndarray,
    target_rgb: tuple[int, int, int],
    *,
    tolerance: float,
    min_feature_mm: float,
    ppmm: float,
) -> np.ndarray:
    """Select pixels perceptually close to user-picked (R, G, B) in CIE Lab space."""
    smooth = cv2.bilateralFilter(rgb, d=7, sigmaColor=24, sigmaSpace=16)
    lab = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB).astype(np.float32)
    swatch = np.array([[list(target_rgb)]], dtype=np.uint8)
    t_lab = cv2.cvtColor(swatch, cv2.COLOR_RGB2LAB).astype(np.float32)[0, 0]

    # Weight chroma (a*, b*) higher than lightness so shaded parts of the picked item match cleanly
    dl = (lab[:, :, 0] - t_lab[0]) * 0.65
    da = (lab[:, :, 1] - t_lab[1]) * 1.25
    db = (lab[:, :, 2] - t_lab[2]) * 1.25
    dist = np.sqrt(dl * dl + da * da + db * db)

    raw = ((dist <= tolerance) & (safe_mask > 0) & (black_mask == 0)).astype(np.uint8) * 255
    k_c = max(3, int(round(0.16 * ppmm)) | 1)
    raw = cv2.morphologyEx(
        raw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_c, k_c))
    )
    raw = cv2.bitwise_and(raw, cv2.bitwise_and(safe_mask, cv2.bitwise_not(black_mask)))
    min_area = max(10, int(round((min_feature_mm * ppmm) ** 2 * 0.50)))
    clean, _ = _remove_small_components(raw, min_area)
    return clean


def _apply_gold_strategy_and_overrides(
    art: PreparedArtwork,
    masks: CraftMasks,
    safe_mask: np.ndarray,
    *,
    min_feature_mm: float,
    gold_strategy: GoldStrategy,
    gold_target_rgb: tuple[int, int, int] | None,
    gold_tolerance: float,
    gold_add_mask: np.ndarray | None,
    gold_erase_mask: np.ndarray | None,
) -> CraftMasks:
    """Apply user-selected gold placement strategy, eyedropper target, and 2D brush/eraser masks."""
    total_safe = max(1, int(np.count_nonzero(safe_mask)))
    h, w = safe_mask.shape
    black_mask = cv2.bitwise_and(
        safe_mask, cv2.bitwise_not(cv2.bitwise_or(masks.solder_mask_open, masks.silkscreen_mask))
    )

    if gold_target_rgb is not None:
        gold = _extract_eyedropper_gold(
            art.rgb,
            black_mask,
            safe_mask,
            gold_target_rgb,
            tolerance=gold_tolerance,
            min_feature_mm=min_feature_mm,
            ppmm=art.ppmm,
        )
    elif gold_strategy == GoldStrategy.NONE:
        gold = np.zeros_like(safe_mask)
    elif gold_strategy == GoldStrategy.EYES_ONLY:
        from lceda_art2pcb.pipeline.semantic_gold import extract_anime_eye_gold_mask

        gold = extract_anime_eye_gold_mask(art.rgb, black_mask, safe_mask, ppmm=art.ppmm)
    elif gold_strategy == GoldStrategy.TEXT_AND_FRAME:
        frame = _build_industrial_corner_frame_gold(art, safe_mask)
        # Keep dark-field typography + industrial corner brackets (zero gold on character)
        from lceda_art2pcb.pipeline.semantic_gold import extract_anime_eye_gold_mask

        eyes = extract_anime_eye_gold_mask(art.rgb, black_mask, safe_mask, ppmm=art.ppmm)
        typo_only = cv2.bitwise_and(masks.solder_mask_open, cv2.bitwise_not(eyes))
        gold = cv2.bitwise_or(typo_only, frame)
    elif gold_strategy == GoldStrategy.FRAME_ONLY:
        gold = _build_industrial_corner_frame_gold(art, safe_mask)
    elif gold_strategy == GoldStrategy.HERO_CHROMA:
        gold = _extract_hero_chroma_gold(
            art.rgb, black_mask, safe_mask, min_feature_mm=min_feature_mm, ppmm=art.ppmm
        )
    else:
        gold = masks.solder_mask_open.copy()

    # Apply interactive 2D brush / MobileSAM additions (ensuring copper+open for real ENIG gold!)
    if gold_add_mask is not None and np.any(gold_add_mask > 0):
        add_r = cv2.resize(gold_add_mask, (w, h), interpolation=cv2.INTER_NEAREST)
        add_bin = ((add_r > 127) & (safe_mask > 0)).astype(np.uint8) * 255
        add_ink_aware = cv2.bitwise_and(add_bin, cv2.bitwise_not(black_mask))
        # If user intentionally selected a solid black object (e.g. MobileSAM), plate it gold
        if int(np.count_nonzero(add_ink_aware)) < int(np.count_nonzero(add_bin)) * 0.25:
            gold = cv2.bitwise_or(gold, add_bin)
            masks.copper_mask = cv2.bitwise_or(masks.copper_mask, add_bin)
            black_mask = cv2.bitwise_and(black_mask, cv2.bitwise_not(add_bin))
        else:
            gold = cv2.bitwise_or(gold, add_ink_aware)
            masks.copper_mask = cv2.bitwise_or(masks.copper_mask, add_ink_aware)

    # Apply interactive 2D eraser / MobileSAM subtractions
    if gold_erase_mask is not None and np.any(gold_erase_mask > 0):
        er_r = cv2.resize(gold_erase_mask, (w, h), interpolation=cv2.INTER_NEAREST)
        er_bin = (er_r > 127).astype(np.uint8) * 255
        gold = cv2.bitwise_and(gold, cv2.bitwise_not(er_bin))

    # Keep industrial frame clean if FRAME_ONLY or TEXT_AND_FRAME was chosen
    if gold_strategy in (GoldStrategy.FRAME_ONLY, GoldStrategy.TEXT_AND_FRAME):
        frame_only = _build_industrial_corner_frame_gold(art, safe_mask)
        black_mask = cv2.bitwise_and(black_mask, cv2.bitwise_not(frame_only))
        masks.copper_mask = cv2.bitwise_or(masks.copper_mask, frame_only)

    gold = cv2.bitwise_and(gold, safe_mask)
    silk = cv2.bitwise_and(safe_mask, cv2.bitwise_not(cv2.bitwise_or(black_mask, gold)))
    min_dust = max(4, int(round((min_feature_mm * art.ppmm) ** 2 * 0.25)))
    silk, _ = _remove_small_components(silk, min_dust)

    masks.solder_mask_open = gold
    masks.silkscreen_mask = silk
    exposed_gold = cv2.bitwise_and(masks.copper_mask, gold)
    masks.dfm_stats.gold_ratio = round(float(np.count_nonzero(exposed_gold)) / total_safe, 4)
    masks.dfm_stats.white_ratio = round(float(np.count_nonzero(silk)) / total_safe, 4)
    masks.dfm_stats.black_ratio = round(
        max(0.0, 1.0 - masks.dfm_stats.gold_ratio - masks.dfm_stats.white_ratio), 4
    )
    return masks


def _split_palette_or_five_tone(
    art: PreparedArtwork,
    safe_mask: np.ndarray,
    *,
    gold_strategy: GoldStrategy,
    min_feature_mm: float,
    palette_k: int,
    palette_map: list[str] | None,
    tone_thresholds: list[int] | None,
    preserve_lineart: bool,
    gold_add_mask: np.ndarray | None,
    gold_erase_mask: np.ndarray | None,
) -> CraftMasks:
    """Fast deterministic Lab palette remapper or img2pcb 5-tone physical stackup."""
    from lceda_art2pcb.pipeline.palette_quantizer import (
        split_by_five_tone_luminance,
        split_by_palette_map,
    )

    total_safe = max(1, int(np.count_nonzero(safe_mask)))
    h, w = safe_mask.shape
    neural_ink = None
    backend = "palette:cie_lab_kmeans"
    if preserve_lineart:
        neural_ink, _, ink_backend = _get_cached_neural_lineart(art.rgb, art.ppmm)
        backend = f"{gold_strategy.value}+{ink_backend}"
    else:
        backend = f"{gold_strategy.value}:pure"

    if gold_strategy == GoldStrategy.PALETTE_MAP:
        copper, solder_open, silk, _ = split_by_palette_map(
            art,
            safe_mask,
            palette_k=palette_k,
            palette_map=palette_map,
            min_feature_mm=min_feature_mm,
            neural_ink=neural_ink,
            preserve_lineart=preserve_lineart,
        )
        style_tag = "palette_material_map"
    else:
        copper, solder_open, silk = split_by_five_tone_luminance(
            art,
            safe_mask,
            tone_thresholds=tone_thresholds,
            min_feature_mm=min_feature_mm,
            neural_ink=neural_ink,
            preserve_lineart=preserve_lineart,
        )
        style_tag = "five_tone_physical_pcb"

    # Support MobileSAM click-to-segment and 2D brush/eraser overrides seamlessly!
    if gold_add_mask is not None and np.any(gold_add_mask > 0):
        add_r = cv2.resize(gold_add_mask, (w, h), interpolation=cv2.INTER_NEAREST)
        add_bin = ((add_r > 127) & (safe_mask > 0)).astype(np.uint8) * 255
        if preserve_lineart and neural_ink is not None:
            ink_aware = cv2.bitwise_and(add_bin, cv2.bitwise_not(neural_ink))
            eff_add = (
                ink_aware
                if int(np.count_nonzero(ink_aware)) >= int(np.count_nonzero(add_bin)) * 0.25
                else add_bin
            )
        else:
            eff_add = add_bin
        copper = cv2.bitwise_or(copper, eff_add)
        solder_open = cv2.bitwise_or(solder_open, eff_add)
        silk = cv2.bitwise_and(silk, cv2.bitwise_not(eff_add))

    if gold_erase_mask is not None and np.any(gold_erase_mask > 0):
        er_r = cv2.resize(gold_erase_mask, (w, h), interpolation=cv2.INTER_NEAREST)
        er_bin = ((er_r > 127) & (safe_mask > 0)).astype(np.uint8) * 255
        solder_open = cv2.bitwise_and(solder_open, cv2.bitwise_not(er_bin))

    exposed_gold = cv2.bitwise_and(copper, solder_open)
    gold_ratio = round(float(np.count_nonzero(exposed_gold)) / total_safe, 4)
    white_ratio = round(float(np.count_nonzero(silk)) / total_safe, 4)
    return CraftMasks(
        preset_id=CraftPresetId.BLACK_GOLD_ENIG,
        copper_mask=copper,
        solder_mask_open=solder_open,
        silkscreen_mask=silk,
        color_silk_rgb=None,
        dfm_stats=DfmCleanupStats(
            min_feature_mm=min_feature_mm,
            detected_input_style=style_tag,
            lineart_backend=backend,
            gold_ratio=gold_ratio,
            white_ratio=white_ratio,
            black_ratio=round(max(0.0, 1.0 - gold_ratio - white_ratio), 4),
        ),
    )


def _load_bold_cjk_font(size_px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load crisp system CJK/Latin bold TrueType font for physical PCB typography."""
    candidates = [
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    ]
    for path in candidates:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size=max(10, int(size_px)))
            except Exception:
                continue
    return ImageFont.load_default()


def _apply_tri_material_and_text_layers(
    art: PreparedArtwork,
    masks: CraftMasks,
    safe_mask: np.ndarray,
    *,
    min_feature_mm: float,
    invert_bw: bool = False,
    black_add_mask: np.ndarray | None = None,
    white_add_mask: np.ndarray | None = None,
    text_overlays: list[TextOverlayItem] | None = None,
) -> CraftMasks:
    """Apply B&W inversion, tri-material manual masks (black/white), and draggable typography."""
    h, w = safe_mask.shape
    total_safe = max(1, int(np.count_nonzero(safe_mask)))
    copper = masks.copper_mask.copy()
    solder_open = masks.solder_mask_open.copy()
    silk = masks.silkscreen_mask.copy()

    if invert_bw:
        # Swap matte-black & white silkscreen cleanly while preserving ENIG gold openings untouched!
        non_open = cv2.bitwise_and(safe_mask, cv2.bitwise_not(solder_open))
        silk = cv2.bitwise_and(non_open, cv2.bitwise_not(silk))

    # Tri-material manual override: force selected regions to pure matte black solder mask
    if black_add_mask is not None and np.any(black_add_mask > 0):
        blk_r = cv2.resize(black_add_mask, (w, h), interpolation=cv2.INTER_NEAREST)
        blk_bin = ((blk_r > 127) & (safe_mask > 0)).astype(np.uint8) * 255
        solder_open = cv2.bitwise_and(solder_open, cv2.bitwise_not(blk_bin))
        silk = cv2.bitwise_and(silk, cv2.bitwise_not(blk_bin))

    # Tri-material manual override: rescue dark regions into white silkscreen (keeping crisp ink!)
    if white_add_mask is not None and np.any(white_add_mask > 0):
        wht_r = cv2.resize(white_add_mask, (w, h), interpolation=cv2.INTER_NEAREST)
        wht_bin = ((wht_r > 127) & (safe_mask > 0)).astype(np.uint8) * 255
        neural_ink, _, _ = _get_cached_neural_lineart(art.rgb, art.ppmm)
        wht_ink_aware = cv2.bitwise_and(wht_bin, cv2.bitwise_not(neural_ink))
        eff_wht = (
            wht_ink_aware
            if int(np.count_nonzero(wht_ink_aware)) >= int(np.count_nonzero(wht_bin)) * 0.20
            else wht_bin
        )
        solder_open = cv2.bitwise_and(solder_open, cv2.bitwise_not(eff_wht))
        silk = cv2.bitwise_or(silk, eff_wht)
        copper = cv2.bitwise_or(copper, eff_wht)

    # Render draggable custom typography / badge overlays natively onto physical PCB layers!
    if text_overlays:
        for item in text_overlays:
            txt = item.text.strip()
            if not txt:
                continue
            font_px = max(12, int(round(item.font_size_mm * art.ppmm)))
            font = _load_bold_cjk_font(font_px)
            canvas = Image.new("L", (w, h), 0)
            draw = ImageDraw.Draw(canvas)
            cx = int(round(item.x_norm * w))
            cy = int(round(item.y_norm * h))

            if item.vertical:
                chars = list(txt)
                line_h = int(round(font_px * 1.12))
                total_h = line_h * len(chars)
                start_y = cy - total_h // 2
                for idx, ch in enumerate(chars):
                    bbox = draw.textbbox((0, 0), ch, font=font)
                    cw = bbox[2] - bbox[0]
                    ch_h = bbox[3] - bbox[1]
                    draw.text(
                        (cx - cw // 2, start_y + idx * line_h + (line_h - ch_h) // 2 - bbox[1]),
                        ch,
                        fill=255,
                        font=font,
                    )
            else:
                bbox = draw.textbbox((0, 0), txt, font=font)
                tw = bbox[2] - bbox[0]
                th = bbox[3] - bbox[1]
                draw.text(
                    (cx - tw // 2 - bbox[0], cy - th // 2 - bbox[1]), txt, fill=255, font=font
                )

            txt_bin = (np.asarray(canvas) >= 120).astype(np.uint8) * 255
            txt_mask = cv2.bitwise_and(txt_bin, safe_mask)
            if not np.any(txt_mask > 0):
                continue

            # Subtle dark breathing halo around gold/white text so it stays razor-readable
            halo_k = max(3, int(round(0.35 * art.ppmm)) | 1)
            halo = cv2.dilate(
                txt_mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (halo_k, halo_k))
            )
            if item.material == "gold":
                silk = cv2.bitwise_and(silk, cv2.bitwise_not(halo))
                solder_open = cv2.bitwise_or(solder_open, txt_mask)
                copper = cv2.bitwise_or(copper, txt_mask)
            elif item.material == "white":
                solder_open = cv2.bitwise_and(solder_open, cv2.bitwise_not(halo))
                silk = cv2.bitwise_or(silk, txt_mask)
                copper = cv2.bitwise_or(copper, txt_mask)
            else:
                solder_open = cv2.bitwise_and(solder_open, cv2.bitwise_not(txt_mask))
                silk = cv2.bitwise_and(silk, cv2.bitwise_not(txt_mask))

    silk = cv2.bitwise_and(silk, cv2.bitwise_not(solder_open))
    min_dust = max(4, int(round((min_feature_mm * art.ppmm) ** 2 * 0.25)))
    silk, _ = _remove_small_components(silk, min_dust)

    masks.copper_mask = copper
    masks.solder_mask_open = solder_open
    masks.silkscreen_mask = silk
    exposed_gold = cv2.bitwise_and(copper, solder_open)
    masks.dfm_stats.gold_ratio = round(float(np.count_nonzero(exposed_gold)) / total_safe, 4)
    masks.dfm_stats.white_ratio = round(float(np.count_nonzero(silk)) / total_safe, 4)
    masks.dfm_stats.black_ratio = round(
        max(0.0, 1.0 - masks.dfm_stats.gold_ratio - masks.dfm_stats.white_ratio), 4
    )
    return masks


def split_craft_layers(
    art: PreparedArtwork,
    preset_id: CraftPresetId,
    *,
    min_feature_mm: float = 0.18,
    gold_strategy: GoldStrategy = GoldStrategy.AUTO_GOLD,
    gold_target_rgb: tuple[int, int, int] | None = None,
    gold_tolerance: float = 28.0,
    gold_add_mask: np.ndarray | None = None,
    gold_erase_mask: np.ndarray | None = None,
    black_add_mask: np.ndarray | None = None,
    white_add_mask: np.ndarray | None = None,
    palette_k: int = 7,
    palette_map: list[str] | None = None,
    tone_thresholds: list[int] | None = None,
    preserve_lineart: bool = True,
    shadow_depth: int = 68,
    line_weight: float = 1.0,
    invert_bw: bool = False,
    text_overlays: list[TextOverlayItem] | None = None,
) -> CraftMasks:
    """Dispatch artwork to the selected v7 physical-DFM PCB layer-splitting engine."""
    safe_mask = _rasterize_polygon(
        art.safe_copper_polygon_mm, art.width_px, art.height_px, art.ppmm
    )
    if preset_id == CraftPresetId.BLACK_GOLD_ENIG:
        if gold_strategy in (GoldStrategy.PALETTE_MAP, GoldStrategy.TONE_5_LEVEL):
            out = _split_palette_or_five_tone(
                art,
                safe_mask,
                gold_strategy=gold_strategy,
                min_feature_mm=min_feature_mm,
                palette_k=palette_k,
                palette_map=palette_map,
                tone_thresholds=tone_thresholds,
                preserve_lineart=preserve_lineart,
                gold_add_mask=gold_add_mask,
                gold_erase_mask=gold_erase_mask,
            )
        else:
            base = _split_black_gold_enig(
                art,
                safe_mask,
                min_feature_mm,
                shadow_depth=shadow_depth,
                line_weight=line_weight,
            )
            has_custom = (
                gold_strategy != GoldStrategy.AUTO_GOLD
                or gold_target_rgb is not None
                or gold_add_mask is not None
                or gold_erase_mask is not None
            )
            out = (
                _apply_gold_strategy_and_overrides(
                    art,
                    base,
                    safe_mask,
                    min_feature_mm=min_feature_mm,
                    gold_strategy=gold_strategy,
                    gold_target_rgb=gold_target_rgb,
                    gold_tolerance=gold_tolerance,
                    gold_add_mask=gold_add_mask,
                    gold_erase_mask=gold_erase_mask,
                )
                if has_custom
                else base
            )
        if invert_bw or black_add_mask is not None or white_add_mask is not None or text_overlays:
            out = _apply_tri_material_and_text_layers(
                art,
                out,
                safe_mask,
                min_feature_mm=min_feature_mm,
                invert_bw=invert_bw,
                black_add_mask=black_add_mask,
                white_add_mask=white_add_mask,
                text_overlays=text_overlays,
            )
        return out
    if preset_id == CraftPresetId.HALFTONE_RETRO:
        return _split_halftone_retro(art, safe_mask, min_feature_mm)
    if preset_id == CraftPresetId.WHITE_COLOR_SILK:
        return _split_white_color_silk(art, safe_mask, min_feature_mm)
    if preset_id == CraftPresetId.CYBER_TRANSLUCENT:
        return _split_cyber_translucent(art, safe_mask, min_feature_mm)
    return _split_black_gold_enig(art, safe_mask, min_feature_mm)
