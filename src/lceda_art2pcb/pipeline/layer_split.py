"""v4.1 Studio-grade PCB art layer splitting.

Combines proven open-source CV/AI building blocks:
- `dghs-imgutils` ControlNet `lineart_anime` ONNX + `scikit-image` hysteresis thresholding
  for unbroken, variable-weight calligraphic ink linework;
- `rembg` (`isnet-anime` ONNX) for semantic foreground/background separation;
- OpenCV `pyrMeanShiftFiltering` + Lab cast-shadow analysis for smooth woodcut/comic shadow blocks;
- Two-pass dark-field cavity text preservation (keeps tiny white-on-black text razor-sharp);
- Surgical ENIG gold placement with zero bleed into dark wings, hair, or skin.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image
from skimage.filters import apply_hysteresis_threshold

from lceda_art2pcb.domain.models import CraftPresetId
from lceda_art2pcb.pipeline.preprocess import (
    PreparedArtwork,
    _extract_subject_alpha,
    _rasterize_polygon,
)

# Silence noisy Windows HuggingFace symlink warning for clean CLI/MCP logs.
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


@dataclass
class DfmCleanupStats:
    """Quantified DFM cleanup and craft composition metrics."""

    min_feature_mm: float
    detected_input_style: str = "color_illustration"
    lineart_backend: str = "neural:lineart_anime+hysteresis"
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


def _xdog_fallback_ink(rgb: np.ndarray, ppmm: float) -> tuple[np.ndarray, np.ndarray]:
    """Offline fallback lineart extractor if neural ONNX model is unavailable."""
    smooth = cv2.bilateralFilter(rgb, d=5, sigmaColor=28, sigmaSpace=28)
    gray = cv2.cvtColor(smooth, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
    sigma = max(0.85, min(1.5, ppmm / 22.0))
    g1 = cv2.GaussianBlur(gray, (0, 0), sigmaX=sigma, sigmaY=sigma)
    g2 = cv2.GaussianBlur(gray, (0, 0), sigmaX=sigma * 1.6, sigmaY=sigma * 1.6)
    diff = g1 - 0.99 * g2
    resp = np.where(diff >= -0.005, 1.0, 1.0 + np.tanh(35.0 * (diff + 0.005)))
    ink = ((1.0 - np.clip(resp, 0.0, 1.0)) * 255.0).astype(np.uint8)
    full = apply_hysteresis_threshold(ink, 40, 115).astype(np.uint8) * 255
    strong = (ink >= 120).astype(np.uint8) * 255
    return full, strong


def _extract_neural_lineart(
    rgb: np.ndarray,
    ppmm: float,
) -> tuple[np.ndarray, np.ndarray, str]:
    """Run ControlNet `lineart_anime` ONNX + hysteresis thresholding for calligraphic ink.

    Returns (calligraphic_ink_0_255, strong_structural_ink_0_255, backend_name).
    """
    h, w = rgb.shape[:2]
    try:
        from imgutils.edge import edge_image_with_lineart_anime

        max_side = 1536
        scale = min(1.0, max_side / max(h, w))
        if scale < 1.0:
            infer_img = Image.fromarray(
                cv2.resize(
                    rgb,
                    (max(64, int(round(w * scale))), max(64, int(round(h * scale)))),
                    interpolation=cv2.INTER_AREA,
                )
            )
        else:
            infer_img = Image.fromarray(rgb)

        line_pil = edge_image_with_lineart_anime(
            infer_img, backcolor="white", forecolor="black"
        )
        line_gray = np.asarray(line_pil.convert("L"))
        if line_gray.shape[:2] != (h, w):
            line_gray = cv2.resize(line_gray, (w, h), interpolation=cv2.INTER_CUBIC)

        ink_strength = (255 - line_gray).astype(np.float32)

        # Hysteresis thresholding recovers continuous delicate strokes (feathers, eyelashes,
        # fine hair strands) connected to confident strokes — eliminating dashed/broken lines.
        fine_connected = apply_hysteresis_threshold(ink_strength, 20.0, 62.0).astype(np.uint8) * 255

        # Variable-weight calligraphic brush boldening (G-pen taper):
        mid_ink = (ink_strength >= 82.0).astype(np.uint8) * 255
        bold_ink = (ink_strength >= 138.0).astype(np.uint8) * 255

        k_mid = max(3, int(round(0.13 * ppmm)) | 1)
        k_bold = max(3, int(round(0.21 * ppmm)) | 1)
        mid_dil = cv2.dilate(
            mid_ink, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_mid, k_mid))
        )
        bold_dil = cv2.dilate(
            bold_ink, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_bold, k_bold))
        )

        combined = cv2.bitwise_or(bold_dil, cv2.bitwise_or(mid_dil, fine_connected))
        combined = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        return combined, mid_dil, "neural:lineart_anime+hysteresis"
    except Exception:
        full, strong = _xdog_fallback_ink(rgb, ppmm)
        return full, strong, "fallback:xdog+hysteresis"


def _detect_monochrome_woodcut(rgb: np.ndarray, safe_mask: np.ndarray) -> bool:
    """Detect whether the input is already a high-contrast B&W woodcut/engraving."""
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    valid = safe_mask > 0
    if not np.any(valid):
        return False
    mean_sat = float(np.mean(hsv[:, :, 1][valid]))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)[valid]
    mid_ratio = float(np.mean((gray > 45) & (gray < 210)))
    return mean_sat < 18.0 and mid_ratio < 0.16


def _extract_cel_cast_shadows(
    rgb: np.ndarray,
    subject_mask: np.ndarray,
    deep_dark: np.ndarray,
    safe_mask: np.ndarray,
    ppmm: float,
) -> np.ndarray:
    """Extract smooth comic/woodcut cast-shadow blocks via Mean-Shift cel flattening."""
    h, w = safe_mask.shape
    subj_valid = (subject_mask > 0) & (safe_mask > 0) & (deep_dark == 0)
    if int(np.count_nonzero(subj_valid)) < 400:
        return np.zeros_like(safe_mask)

    # Edge-preserving Mean-Shift cel-flattening at ~760px max side for crisp cel planes.
    max_side = 760
    scale = min(1.0, max_side / max(h, w))
    if scale < 1.0:
        sw, sh = max(64, int(round(w * scale))), max(64, int(round(h * scale)))
        small_bgr = cv2.resize(
            cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), (sw, sh), interpolation=cv2.INTER_AREA
        )
        cel_small = cv2.pyrMeanShiftFiltering(small_bgr, sp=10, sr=24)
        cel_rgb = cv2.resize(
            cv2.cvtColor(cel_small, cv2.COLOR_BGR2RGB), (w, h), interpolation=cv2.INTER_LINEAR
        )
    else:
        cel_bgr = cv2.pyrMeanShiftFiltering(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), sp=10, sr=24)
        cel_rgb = cv2.cvtColor(cel_bgr, cv2.COLOR_BGR2RGB)

    l_cel = cv2.cvtColor(cel_rgb, cv2.COLOR_RGB2LAB)[:, :, 0].astype(np.float32)

    # Broad local lit reference captures genuine cast shadows under hair, wings, and clothes.
    sigma_ref = max(24.0, max(h, w) * 0.055)
    l_ref = cv2.GaussianBlur(l_cel, (0, 0), sigmaX=sigma_ref, sigmaY=sigma_ref)
    shadow_drop = l_ref - l_cel

    subj_l = l_cel[subj_valid]
    p75_l = float(np.percentile(subj_l, 75))
    p20_l = float(np.percentile(subj_l, 20))

    if (p75_l - p20_l) < 28.0:
        return np.zeros_like(safe_mask)

    # Genuine cast shadow planes: significantly darker than local lit neighbors & subject tone.
    cand = (
        subj_valid
        & (
            ((l_cel <= min(168.0, p75_l - 34.0)) & (shadow_drop >= 30.0))
            | ((l_cel <= min(148.0, p75_l - 48.0)) & (shadow_drop >= 18.0))
        )
    ).astype(np.uint8) * 255

    # Silky hand-inked contour smoothing: eliminate Swiss-cheese micro-holes & speckles.
    k_close = max(3, int(round(0.28 * ppmm)) | 1)
    k_open = max(3, int(round(0.36 * ppmm)) | 1)
    cand = cv2.morphologyEx(
        cand, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_close, k_close))
    )
    cand = cv2.morphologyEx(
        cand, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_open, k_open))
    )
    blur_k = max(3, int(round(0.22 * ppmm)) | 1)
    cand = (cv2.GaussianBlur(cand, (blur_k, blur_k), 0) >= 134).astype(np.uint8) * 255
    cand = cv2.bitwise_and(cand, safe_mask)

    subj_px = max(1, int(np.count_nonzero(subj_valid)))
    if int(np.count_nonzero(cand)) / subj_px > 0.28:
        cand = (
            subj_valid & (l_cel <= min(145.0, p75_l - 50.0)) & (shadow_drop >= 34.0)
        ).astype(np.uint8) * 255
        cand = cv2.morphologyEx(
            cand, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_open, k_open))
        )
        cand = (cv2.GaussianBlur(cand, (blur_k, blur_k), 0) >= 134).astype(np.uint8) * 255
        cand = cv2.bitwise_and(cand, safe_mask)

    min_block = max(25, int(round((0.55 * ppmm) ** 2)))
    cand, _ = _remove_small_components(cand, min_block)
    return cand


def _extract_dark_field_typography(
    rgb: np.ndarray,
    deep_dark: np.ndarray,
    strong_ink: np.ndarray,
    safe_mask: np.ndarray,
    *,
    min_feature_mm: float,
    ppmm: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Preserve razor-sharp bright typography & emblems inside solid dark fields.

    Uses a two-pass strategy:
      - Pass 1 scans raw `deep_dark` (BEFORE `strong_ink`) so tiny white-on-black text
        (`Remielle Dan`, `绝·区·零`, `EZ STUDIO`) is never swallowed by neural double-outlines.
      - Pass 2 scans `deep_dark | strong_ink` for larger hero glyphs (`T` in `TANGO`) that kiss
        an adjacent character ink outline.

    Returns `(dark_cavity_zone, dark_field_gold, dark_field_white)`.
    """
    h, w = safe_mask.shape
    total_safe = max(1, int(np.count_nonzero(safe_mask)))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)

    k_solid = max(5, int(round(0.45 * ppmm)) | 1)
    solid_dark = cv2.morphologyEx(
        deep_dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_solid, k_solid))
    )
    num_d, d_labels, d_stats, _ = cv2.connectedComponentsWithStats(solid_dark, connectivity=8)

    dark_halo = cv2.dilate(
        solid_dark, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
    )

    # Pre-classify compact corner dark badges (e.g. `EZ STUDIO | 绝·区·零`) vs centerpiece fields.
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
        compact_badge_mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
    )

    dark_cavity_zone = np.zeros_like(safe_mask)
    dark_field_gold = np.zeros_like(safe_mask)
    dark_field_white = np.zeros_like(safe_mask)

    min_glyph_area = max(3, int(round((min_feature_mm * ppmm) ** 2 * 0.16)))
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
            if x <= 2 or y <= 2 or (x + bw) >= w - 2 or (y + bh) >= h - 2:
                continue

            comp_roi = (c_labels[y : y + bh, x : x + bw] == cid).astype(np.uint8) * 255
            border = cv2.subtract(cv2.dilate(comp_roi, np.ones((3, 3), np.uint8)), comp_roi)
            bpx = int(np.count_nonzero(border))
            if bpx == 0:
                continue

            halo_roi = dark_halo[y : y + bh, x : x + bw]
            dark_touch = int(np.count_nonzero(cv2.bitwise_and(border, halo_roi)))
            if dark_touch / bpx < min_touch:
                continue

            pad = max(2, int(round(0.16 * ppmm)))
            x0, y0 = max(0, x - pad), max(0, y - pad)
            x1, y1 = min(w, x + bw + pad), min(h, y + bh + pad)

            comp_padded = np.zeros((y1 - y0, x1 - x0), dtype=np.uint8)
            comp_padded[y - y0 : y - y0 + bh, x - x0 : x - x0 + bw] = comp_roi
            cavity_dil = cv2.dilate(
                comp_padded,
                cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (pad * 2 + 1, pad * 2 + 1)),
            )

            patch_gray = gray[y0:y1, x0:x1]
            comp_vals = patch_gray[comp_padded > 0]
            if comp_vals.size < 3:
                continue

            # Reject low-contrast sheer fabric / skin highlights inside dark outfits, while keeping
            # crisp subtle-gray typography on jet-black fields (e.g. `Remielle Dan` on dark circle).
            patch_vals = patch_gray[cavity_dil > 0]
            lo_v = float(np.percentile(patch_vals, 15))
            p85_comp = float(np.percentile(comp_vals, 85))
            contrast = p85_comp - lo_v
            if p85_comp < min_bright_p85 or contrast < 62.0:
                continue

            # Preserve crisp strokes using local midpoint between dark backdrop and bright peak.
            hi_v = max(p85_comp, float(np.percentile(patch_vals, 92)))
            factor = 0.36 if direct_raw_thresh and area < 220 else 0.46
            local_t = max(86.0, min(190.0, lo_v + (hi_v - lo_v) * factor))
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

            # Compact corner dark badges -> crisp white silk; centerpiece dark fields -> ENIG gold.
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

    # Pass 1: Direct raw `deep_dark` cavities (tiny white/silver text: `Remielle Dan`, `绝·区·零`).
    # Reopen any crisp bright stroke (`gray >= 104`) buried inside solid_dark.
    text_barrier = cv2.bitwise_and(deep_dark, (gray < 104).astype(np.uint8) * 255)
    _scan_barrier(
        text_barrier,
        min_area=min_glyph_area,
        min_touch=0.72,
        min_bright_p85=118.0,
        direct_raw_thresh=True,
    )

    # Pass 2: Large hero glyphs sealed by `deep_dark | strong_ink` (e.g. `T` in `TANGO`).
    hero_min_area = max(160, int(round((1.0 * ppmm) ** 2)))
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
        solid_dark_blocks, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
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
    """Place ENIG gold on luminous background typography + centerpiece dark-field titles.

    Never bleeds into dark purple wings, dark sleeves, character hair, skin, or white wings.
    """
    total_safe = max(1, int(np.count_nonzero(safe_mask)))
    smooth = cv2.bilateralFilter(rgb, d=7, sigmaColor=36, sigmaSpace=36)
    hsv = cv2.cvtColor(smooth, cv2.COLOR_RGB2HSV)
    lab = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB).astype(np.float32)

    l_chan = lab[:, :, 0]
    sat = hsv[:, :, 1].astype(np.float32) / 255.0
    val = hsv[:, :, 2].astype(np.float32) / 255.0
    chroma = np.hypot(lab[:, :, 1] - 128.0, lab[:, :, 2] - 128.0)

    subj_guard = cv2.dilate(
        subject_mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    )
    bg_mask = cv2.bitwise_and(safe_mask, cv2.bitwise_not(subj_guard))
    has_meaningful_split = 0.08 < (float(np.count_nonzero(subject_mask)) / total_safe) < 0.94

    gold_raw = dark_field_gold.copy()

    # 1. Luminous vivid background typography & graphic shapes (e.g. bright pink `NT...FD`).
    if has_meaningful_split:
        bg_vivid = (
            (bg_mask > 0)
            & (deep_dark == 0)
            & (l_chan >= 122.0)
            & (val >= 0.58)
            & (sat >= 0.34)
            & (chroma >= 28.0)
        ).astype(np.uint8) * 255
        if int(np.count_nonzero(bg_vivid)) / total_safe >= 0.008:
            k_c = max(3, int(round(0.20 * ppmm)) | 1)
            bg_vivid = cv2.morphologyEx(
                bg_vivid, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_c, k_c))
            )
            bg_vivid = cv2.morphologyEx(
                bg_vivid, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_c, k_c))
            )
            bg_vivid = cv2.bitwise_and(bg_vivid, bg_mask)
            if int(np.count_nonzero(bg_vivid)) / total_safe <= 0.28:
                gold_raw = cv2.bitwise_or(gold_raw, bg_vivid)

    # 2. Genuine bright metallic warm-gold ornaments on subject (gold chains/crowns/stars ONLY).
    hue = hsv[:, :, 0]
    warm_gold_ornaments = (
        (subject_mask > 0)
        & (black_mask == 0)
        & (hue >= 15)
        & (hue <= 32)
        & (sat >= 0.56)
        & (val >= 0.58)
        & (l_chan >= 135.0)
    ).astype(np.uint8) * 255
    min_orn_area = max(14, int(round((0.35 * ppmm) ** 2)))
    warm_gold_ornaments, _ = _remove_small_components(warm_gold_ornaments, min_orn_area)
    if int(np.count_nonzero(warm_gold_ornaments)) / total_safe <= 0.035:
        gold_raw = cv2.bitwise_or(gold_raw, warm_gold_ornaments)

    # 3. Focal vivid emblem fallback (for standalone logos/badges on plain neutral backgrounds
    #    where neither background typography nor dark-field titles exist).
    if int(np.count_nonzero(gold_raw)) / total_safe < 0.004:
        valid = (safe_mask > 0) & (black_mask == 0) & (l_chan >= 118.0) & (val >= 0.55)
        vivid_focal = (valid & (sat >= 0.54) & (chroma >= 46.0)).astype(np.uint8) * 255
        k_c = max(3, int(round(0.20 * ppmm)) | 1)
        vivid_focal = cv2.morphologyEx(
            vivid_focal, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_c, k_c))
        )
        vivid_focal = cv2.morphologyEx(
            vivid_focal, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_c, k_c))
        )
        ratio = int(np.count_nonzero(vivid_focal)) / total_safe
        if 0.005 <= ratio <= 0.24:
            gold_raw = cv2.bitwise_or(gold_raw, vivid_focal)

    gold_raw = cv2.bitwise_and(gold_raw, cv2.bitwise_and(safe_mask, cv2.bitwise_not(black_mask)))
    min_gold_area = max(4, int(round((min_feature_mm * ppmm) ** 2 * 0.28)))
    return _remove_small_components(gold_raw, min_gold_area)


def _split_woodcut_black_gold_enig(
    art: PreparedArtwork,
    safe_mask: np.ndarray,
    min_feature_mm: float,
) -> CraftMasks:
    """Preserve B&W woodcut lineart & small Chinese text 1:1 and gild dark-field titles."""
    gray = cv2.cvtColor(art.rgb, cv2.COLOR_RGB2GRAY)
    _, white_raw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    white_raw = cv2.bitwise_and(white_raw, safe_mask)
    black_raw = cv2.bitwise_and(cv2.bitwise_not(white_raw), safe_mask)

    min_dust = max(3, int(round((min_feature_mm * art.ppmm) ** 2 * 0.18)))
    black_clean, ink_removed = _remove_small_components(black_raw, min_dust)

    black_blocks = cv2.morphologyEx(
        black_clean,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)),
    )
    gold_mask = _promote_enclosed_dark_field_accents(
        white_raw,
        black_blocks,
        safe_mask,
        width_px=art.width_px,
        height_px=art.height_px,
        min_area_px=max(5, min_dust),
    )

    silk_raw = cv2.bitwise_and(
        safe_mask, cv2.bitwise_not(cv2.bitwise_or(black_clean, gold_mask))
    )
    silk_final, silk_removed = _remove_small_components(silk_raw, min_dust)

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
            lineart_backend="direct:otsu_1to1",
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
) -> CraftMasks:
    """Studio engraving: Calligraphic neural ink + Mean-Shift cel shadows + razor-sharp text."""
    if _detect_monochrome_woodcut(art.rgb, safe_mask):
        return _split_woodcut_black_gold_enig(art, safe_mask, min_feature_mm)

    total_safe = max(1, int(np.count_nonzero(safe_mask)))

    # 1. Calligraphic unbroken neural lineart (`lineart_anime` ONNX + hysteresis thresholding).
    neural_ink, strong_ink, lineart_backend = _extract_neural_lineart(art.rgb, art.ppmm)

    # 2. Semantic foreground/background segmentation (`rembg:isnet-anime` ONNX).
    subject_mask, _ = _extract_subject_alpha(Image.fromarray(art.rgb), need_cutout=True)

    # 3. True solid dark fabrics, bat wings, gothic outfits, dark emblem circles & badges.
    smooth = cv2.bilateralFilter(art.rgb, d=7, sigmaColor=34, sigmaSpace=34)
    l_chan = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB)[:, :, 0]
    hsv = cv2.cvtColor(smooth, cv2.COLOR_RGB2HSV)
    sat = hsv[:, :, 1].astype(np.float32) / 255.0
    val = hsv[:, :, 2]

    deep_dark = (
        ((l_chan <= 104) | (val <= 102)) & ~((sat >= 0.55) & (val >= 145))
    ).astype(np.uint8) * 255
    k_sh = max(3, int(round(0.22 * art.ppmm)) | 1)
    deep_dark = cv2.morphologyEx(
        deep_dark, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_sh, k_sh))
    )
    deep_dark = cv2.morphologyEx(
        deep_dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_sh, k_sh))
    )
    deep_dark = cv2.bitwise_and(deep_dark, safe_mask)

    # 4. Extract razor-sharp bright typography/emblems inside dark fields BEFORE neural ink
    #    can double-outline or swallow tiny white text (`Remielle Dan`, `绝·区·零`, `TANGO`).
    dark_cavity_zone, dark_field_gold, dark_field_white = _extract_dark_field_typography(
        art.rgb,
        deep_dark,
        strong_ink,
        safe_mask,
        min_feature_mm=min_feature_mm,
        ppmm=art.ppmm,
    )

    neural_ink_clean = cv2.bitwise_and(neural_ink, cv2.bitwise_not(dark_cavity_zone))

    # 5. Smooth comic/woodcut cast-shadow blocking inside lit character (`pyrMeanShiftFiltering`).
    char_shadows = _extract_cel_cast_shadows(
        art.rgb, subject_mask, deep_dark, safe_mask, art.ppmm
    )

    # Combine calligraphic ink + deep dark fabrics + smooth comic cast shadows.
    dark_text_union = cv2.bitwise_or(dark_field_gold, dark_field_white)
    solid_dark_blocks = cv2.bitwise_or(deep_dark, char_shadows)
    black_raw = cv2.bitwise_or(neural_ink_clean, solid_dark_blocks)
    black_raw = cv2.bitwise_or(
        black_raw, cv2.bitwise_and(dark_cavity_zone, cv2.bitwise_not(dark_text_union))
    )
    black_raw = cv2.bitwise_and(black_raw, cv2.bitwise_not(dark_text_union))
    black_raw = cv2.bitwise_and(black_raw, safe_mask)

    min_dust = max(3, int(round((min_feature_mm * art.ppmm) ** 2 * 0.22)))
    black_clean, ink_removed = _remove_small_components(black_raw, min_dust)

    # 6. Surgical ENIG Gold placement (luminous bg typography + centerpiece dark-field titles).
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

    # Keep solid gold background typography clean inside (strip thin residual neural border jitter).
    gold_interior = cv2.erode(gold_clean, np.ones((3, 3), np.uint8))
    black_clean = cv2.bitwise_and(black_clean, cv2.bitwise_not(gold_interior))

    # 7. Crisp warm-white silkscreen fills the bright character, wings, canvas, and corner badges.
    silk_raw = cv2.bitwise_and(
        safe_mask, cv2.bitwise_not(cv2.bitwise_or(black_clean, gold_clean))
    )
    silk_raw = cv2.bitwise_or(silk_raw, cv2.bitwise_and(dark_field_white, safe_mask))
    silk_final, silk_removed = _remove_small_components(silk_raw, max(2, min_dust - 1))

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

    # 1. Unbroken neural lineart carves crisp matte-black contours & facial details.
    ink_lines, strong_ink, lineart_backend = _extract_neural_lineart(art.rgb, art.ppmm)
    ink_lines = cv2.bitwise_and(ink_lines, safe_mask)

    # 2. High-contrast CLAHE luminance for silky smooth dot gradation across highlights & midtones.
    gray = cv2.cvtColor(art.rgb, cv2.COLOR_RGB2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
    luma = clahe.apply(gray).astype(np.float32) / 255.0
    valid_l = luma[safe_mask > 0]
    if valid_l.size > 0:
        lo = float(np.percentile(valid_l, 5))
        hi = max(lo + 0.15, float(np.percentile(valid_l, 96)))
        luma = np.clip((luma - lo) / (hi - lo), 0.0, 1.0)
    luma = np.power(luma, 1.15)

    # Sleek fine-pitch hex grid (0.85 mm pitch, >=0.18 mm gap -> crisp gallery halftone & DFM safe).
    min_gap_mm = max(0.18, min_feature_mm)
    pitch_mm = max(0.85, min_feature_mm * 4.5)
    max_r_mm = (pitch_mm - min_gap_mm) / 2.0
    min_r_mm = max(0.11, min_feature_mm * 0.58)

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

    # Carve crisp matte-black neural contours cleanly through the gold halftone field.
    ink_carve = cv2.dilate(strong_ink, np.ones((3, 3), np.uint8))
    gold_mask = cv2.bitwise_and(gold_mask, cv2.bitwise_not(ink_carve))
    gold_mask = cv2.bitwise_and(gold_mask, safe_mask)

    # Crisp white silkscreen outer frame + fine key structural contour accents (zero gold overlap).
    border_outer = art.safe_copper_polygon_mm
    border_inner = border_outer.buffer(-0.35, quad_segs=14)
    silk_mask = np.zeros_like(safe_mask)
    if not border_inner.is_empty:
        frame_poly = border_outer.difference(border_inner)
        silk_mask = _rasterize_polygon(frame_poly, w, h, art.ppmm)

    gold_guard = cv2.dilate(gold_mask, np.ones((3, 3), np.uint8))
    white_keylines = cv2.bitwise_and(ink_lines, cv2.bitwise_not(gold_guard))
    min_line_px = max(8, int(round((min_feature_mm * art.ppmm) ** 2 * 0.6)))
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
    """White solder mask + vibrant RGB color silkscreen + crisp ENIG gold accent rim."""
    h, w = safe_mask.shape
    rim_outer = art.safe_copper_polygon_mm
    rim_inner = rim_outer.buffer(-0.9, quad_segs=14)

    gold_rim = np.zeros_like(safe_mask)
    if not rim_inner.is_empty:
        rim_poly = rim_outer.difference(rim_inner)
        gold_rim = _rasterize_polygon(rim_poly, w, h, art.ppmm)

    color_rgb = np.full_like(art.rgb, 255)
    inner_mask = (
        _rasterize_polygon(rim_inner, w, h, art.ppmm) if not rim_inner.is_empty else safe_mask
    )
    color_rgb[inner_mask > 0] = art.rgb[inner_mask > 0]
    total_safe = max(1, int(np.count_nonzero(safe_mask)))

    return CraftMasks(
        preset_id=CraftPresetId.WHITE_COLOR_SILK,
        copper_mask=safe_mask.copy(),
        solder_mask_open=gold_rim,
        silkscreen_mask=np.zeros_like(safe_mask),
        color_silk_rgb=color_rgb,
        dfm_stats=DfmCleanupStats(
            min_feature_mm=min_feature_mm,
            detected_input_style="color_silkscreen",
            lineart_backend="direct:color_rgb",
            gold_ratio=round(float(np.count_nonzero(gold_rim)) / total_safe, 4),
            white_ratio=round(float(np.count_nonzero(inner_mask)) / total_safe, 4),
        ),
    )


def split_craft_layers(
    art: PreparedArtwork,
    preset_id: CraftPresetId,
    *,
    min_feature_mm: float = 0.18,
) -> CraftMasks:
    """Dispatch artwork to the selected v4.1 studio-grade PCB layer-splitting engine."""
    safe_mask = _rasterize_polygon(
        art.safe_copper_polygon_mm, art.width_px, art.height_px, art.ppmm
    )
    if preset_id == CraftPresetId.BLACK_GOLD_ENIG:
        return _split_black_gold_enig(art, safe_mask, min_feature_mm)
    if preset_id == CraftPresetId.HALFTONE_RETRO:
        return _split_halftone_retro(art, safe_mask, min_feature_mm)
    if preset_id == CraftPresetId.WHITE_COLOR_SILK:
        return _split_white_color_silk(art, safe_mask, min_feature_mm)
    return _split_black_gold_enig(art, safe_mask, min_feature_mm)
