"""Multi-craft PCB layer splitting, hex-grid halftoning, and DFM morphological cleanup."""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from lceda_art2pcb.domain.models import CraftPresetId
from lceda_art2pcb.pipeline.preprocess import PreparedArtwork, _rasterize_polygon


@dataclass
class DfmCleanupStats:
    """Quantified DFM cleanup metrics for verification and exception auto-fix reports."""

    min_feature_mm: float
    speckles_removed_gold: int = 0
    speckles_removed_silk: int = 0
    silk_over_gold_removed_px: int = 0
    halftone_dots_kept: int = 0
    halftone_dots_dropped_too_small: int = 0


@dataclass
class CraftMasks:
    """Binary physical layer masks aligned to the PreparedArtwork pixel grid."""

    preset_id: CraftPresetId
    copper_mask: np.ndarray  # Top/Bottom copper fill mask (0/255)
    solder_mask_open: np.ndarray  # Solder mask opening mask -> exposed ENIG gold (0/255)
    silkscreen_mask: np.ndarray  # Monochrome silkscreen ink mask (0/255)
    color_silk_rgb: np.ndarray | None  # RGB image for white_color_silk preset
    dfm_stats: DfmCleanupStats


def _remove_small_components(mask: np.ndarray, min_area_px: int) -> tuple[np.ndarray, int]:
    """Remove isolated speckles smaller than min_area_px and return (cleaned, removed_count)."""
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


def _dfm_purify_mask(
    mask: np.ndarray,
    safe_mask: np.ndarray,
    min_feature_mm: float,
    ppmm: float,
) -> tuple[np.ndarray, int]:
    """Apply minimum-feature morphological opening/closing + isolated speckle removal."""
    clipped = cv2.bitwise_and(mask, safe_mask)
    k_px = max(3, int(round(min_feature_mm * ppmm)))
    if k_px % 2 == 0:
        k_px += 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_px, k_px))

    # Closing fills tiny pinholes; opening removes hairline slivers narrower than min_feature_mm.
    purified = cv2.morphologyEx(clipped, cv2.MORPH_CLOSE, kernel)
    purified = cv2.morphologyEx(purified, cv2.MORPH_OPEN, kernel)
    purified = cv2.bitwise_and(purified, safe_mask)

    # Drop tiny isolated islands below ~1.2 * circle(min_feature_mm) area.
    min_area_px = max(6, int(round(math.pi * ((min_feature_mm * ppmm) / 2.0) ** 2 * 1.2)))
    return _remove_small_components(purified, min_area_px)


def _split_black_gold_enig(
    art: PreparedArtwork,
    safe_mask: np.ndarray,
    min_feature_mm: float,
) -> CraftMasks:
    """Split artwork into Matte Black Solder Mask + ENIG Gold Opening + White Silkscreen."""
    gray = cv2.cvtColor(art.rgb, cv2.COLOR_RGB2GRAY)

    # Enhance local contrast so subtle midtones translate cleanly to ENIG gold vs black mask.
    clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    valid_pixels = enhanced[safe_mask > 0]

    if valid_pixels.size == 0:
        empty = np.zeros_like(safe_mask)
        return CraftMasks(
            preset_id=CraftPresetId.BLACK_GOLD_ENIG,
            copper_mask=safe_mask.copy(),
            solder_mask_open=empty,
            silkscreen_mask=empty,
            color_silk_rgb=None,
            dfm_stats=DfmCleanupStats(min_feature_mm=min_feature_mm),
        )

    # Detect whether input is already high-contrast lineart/woodcut vs continuous-tone artwork.
    mid_ratio = float(np.mean((valid_pixels > 45) & (valid_pixels < 210)))
    if mid_ratio < 0.15:
        # High-contrast engraving/woodcut: crisp bright strokes -> white silk,
        # broad bright zones -> ENIG gold.
        bright = (enhanced >= 145).astype(np.uint8) * 255
        # Thin crisp lines go to white silkscreen; broader filled bright regions go to ENIG gold.
        broad_k = max(5, int(round(0.55 * art.ppmm)) | 1)
        broad_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (broad_k, broad_k))
        gold_raw = cv2.morphologyEx(bright, cv2.MORPH_OPEN, broad_kernel)
        silk_raw = cv2.subtract(bright, gold_raw)
    else:
        # Continuous-tone illustration: 3-level adaptive split.
        t_gold = max(115, int(np.percentile(valid_pixels, 56)))
        t_silk = max(t_gold + 32, int(np.percentile(valid_pixels, 84)))
        t_silk = min(245, t_silk)

        # Edge highlights help preserve crisp facial/subject contours in white silkscreen.
        edges = cv2.Canny(enhanced, 80, 180)
        edge_k = max(3, int(round(min_feature_mm * art.ppmm)) | 1)
        edges_thick = cv2.dilate(
            edges, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (edge_k, edge_k))
        )

        silk_raw = cv2.bitwise_or(
            (enhanced >= t_silk).astype(np.uint8) * 255,
            cv2.bitwise_and(edges_thick, (enhanced >= t_gold).astype(np.uint8) * 255),
        )
        gold_raw = ((enhanced >= t_gold) & (enhanced < t_silk)).astype(np.uint8) * 255

    gold_clean, gold_removed = _dfm_purify_mask(gold_raw, safe_mask, min_feature_mm, art.ppmm)
    silk_clean, silk_removed = _dfm_purify_mask(silk_raw, safe_mask, min_feature_mm, art.ppmm)

    # Factory rule: silkscreen cannot print on top of exposed solder-mask opening.
    clearance_px = max(1, int(round(0.12 * art.ppmm)))
    gold_guard = cv2.dilate(
        gold_clean,
        cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, (clearance_px * 2 + 1, clearance_px * 2 + 1)
        ),
    )
    overlap_px = int(np.count_nonzero(cv2.bitwise_and(silk_clean, gold_guard)))
    silk_final = cv2.bitwise_and(silk_clean, cv2.bitwise_not(gold_guard))
    silk_final, extra_silk_removed = _remove_small_components(
        silk_final, max(6, int(round(math.pi * ((min_feature_mm * art.ppmm) / 2.0) ** 2)))
    )

    return CraftMasks(
        preset_id=CraftPresetId.BLACK_GOLD_ENIG,
        copper_mask=safe_mask.copy(),
        solder_mask_open=gold_clean,
        silkscreen_mask=silk_final,
        color_silk_rgb=None,
        dfm_stats=DfmCleanupStats(
            min_feature_mm=min_feature_mm,
            speckles_removed_gold=gold_removed,
            speckles_removed_silk=silk_removed + extra_silk_removed,
            silk_over_gold_removed_px=overlap_px,
        ),
    )


def _split_halftone_retro(
    art: PreparedArtwork,
    safe_mask: np.ndarray,
    min_feature_mm: float,
) -> CraftMasks:
    """Hex-grid DRC-clamped halftone dot matrix onto ENIG gold (inspired by gerbolyze)."""
    gray = cv2.cvtColor(art.rgb, cv2.COLOR_RGB2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray).astype(np.float32) / 255.0

    # Pitch guarantees minimum gap >= min_feature_mm even at maximum dot radius.
    min_gap_mm = max(0.18, min_feature_mm)
    pitch_mm = max(0.85, min_feature_mm * 3.8)
    max_r_mm = (pitch_mm - min_gap_mm) / 2.0
    min_r_mm = min_feature_mm / 2.0

    pitch_px = pitch_mm * art.ppmm
    dy_px = pitch_px * math.sqrt(3.0) / 2.0
    sample_r = max(1, int(round(pitch_px * 0.45)))

    gold_mask = np.zeros_like(safe_mask)
    dots_kept = 0
    dots_dropped = 0

    h, w = safe_mask.shape
    row = 0
    y = dy_px * 0.6
    while y < h - dy_px * 0.4:
        x_offset = (pitch_px * 0.5) if (row % 2 == 1) else 0.0
        x = pitch_px * 0.5 + x_offset
        while x < w - pitch_px * 0.4:
            ix, iy = int(round(x)), int(round(y))
            if 0 <= ix < w and 0 <= iy < h and safe_mask[iy, ix] > 0:
                y0, y1 = max(0, iy - sample_r), min(h, iy + sample_r + 1)
                x0, x1 = max(0, ix - sample_r), min(w, ix + sample_r + 1)
                luma = float(np.mean(enhanced[y0:y1, x0:x1]))
                r_mm = math.sqrt(max(0.0, min(1.0, luma))) * max_r_mm
                if r_mm >= min_r_mm:
                    r_px = max(2, int(round(r_mm * art.ppmm)))
                    cv2.circle(gold_mask, (ix, iy), r_px, 255, thickness=-1, lineType=cv2.LINE_8)
                    dots_kept += 1
                elif luma > 0.05:
                    dots_dropped += 1
            x += pitch_px
        y += dy_px
        row += 1

    gold_mask = cv2.bitwise_and(gold_mask, safe_mask)

    # Add a subtle crisp white silkscreen inner frame around the artwork for badge elegance.
    border_outer = art.safe_copper_polygon_mm
    border_inner = border_outer.buffer(-0.35, quad_segs=12)
    silk_mask = np.zeros_like(safe_mask)
    if not border_inner.is_empty:
        frame_poly = border_outer.difference(border_inner)
        silk_mask = _rasterize_polygon(frame_poly, w, h, art.ppmm)
        silk_mask = cv2.bitwise_and(silk_mask, cv2.bitwise_not(gold_mask))

    return CraftMasks(
        preset_id=CraftPresetId.HALFTONE_RETRO,
        copper_mask=safe_mask.copy(),
        solder_mask_open=gold_mask,
        silkscreen_mask=silk_mask,
        color_silk_rgb=None,
        dfm_stats=DfmCleanupStats(
            min_feature_mm=min_feature_mm,
            halftone_dots_kept=dots_kept,
            halftone_dots_dropped_too_small=dots_dropped,
        ),
    )


def _split_white_color_silk(
    art: PreparedArtwork,
    safe_mask: np.ndarray,
    min_feature_mm: float,
) -> CraftMasks:
    """White solder mask + vibrant RGB color silkscreen + optional ENIG gold rim accent."""
    h, w = safe_mask.shape
    rim_outer = art.safe_copper_polygon_mm
    rim_inner = rim_outer.buffer(-0.8, quad_segs=12)

    gold_rim = np.zeros_like(safe_mask)
    if not rim_inner.is_empty:
        rim_poly = rim_outer.difference(rim_inner)
        gold_rim = _rasterize_polygon(rim_poly, w, h, art.ppmm)

    # Clip RGB color silkscreen cleanly inside the inner safe region (away from gold rim).
    color_rgb = np.full_like(art.rgb, 255)
    inner_mask = (
        _rasterize_polygon(rim_inner, w, h, art.ppmm) if not rim_inner.is_empty else safe_mask
    )
    color_rgb[inner_mask > 0] = art.rgb[inner_mask > 0]

    return CraftMasks(
        preset_id=CraftPresetId.WHITE_COLOR_SILK,
        copper_mask=safe_mask.copy(),
        solder_mask_open=gold_rim,
        silkscreen_mask=np.zeros_like(safe_mask),
        color_silk_rgb=color_rgb,
        dfm_stats=DfmCleanupStats(min_feature_mm=min_feature_mm),
    )


def split_craft_layers(
    art: PreparedArtwork,
    preset_id: CraftPresetId,
    *,
    min_feature_mm: float = 0.18,
) -> CraftMasks:
    """Dispatch artwork to the selected PCB craft layer-splitting algorithm."""
    safe_mask = _rasterize_polygon(
        art.safe_copper_polygon_mm, art.width_px, art.height_px, art.ppmm
    )
    if preset_id == CraftPresetId.BLACK_GOLD_ENIG:
        return _split_black_gold_enig(art, safe_mask, min_feature_mm)
    if preset_id == CraftPresetId.HALFTONE_RETRO:
        return _split_halftone_retro(art, safe_mask, min_feature_mm)
    if preset_id == CraftPresetId.WHITE_COLOR_SILK:
        return _split_white_color_silk(art, safe_mask, min_feature_mm)
    # Default fallback for translucent or future presets
    return _split_black_gold_enig(art, safe_mask, min_feature_mm)
