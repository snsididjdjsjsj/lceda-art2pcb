"""High-craft PCB art layer splitting: Multi-channel XDoG ink, chroma ENIG gold, hex halftone."""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from lceda_art2pcb.domain.models import CraftPresetId
from lceda_art2pcb.pipeline.preprocess import PreparedArtwork, _rasterize_polygon


@dataclass
class DfmCleanupStats:
    """Quantified DFM cleanup and craft composition metrics."""

    min_feature_mm: float
    detected_input_style: str = "color_illustration"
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


def _xdog_single_channel(
    channel: np.ndarray,
    *,
    sigma: float = 0.9,
    k: float = 1.65,
    tau: float = 0.985,
    eps: float = -0.015,
    phi: float = 28.0,
) -> np.ndarray:
    """Extended Difference of Gaussians (Winnemoller 2012) returning crisp ink mask (0..255)."""
    f = channel.astype(np.float32) / 255.0
    g1 = cv2.GaussianBlur(f, (0, 0), sigmaX=sigma, sigmaY=sigma)
    g2 = cv2.GaussianBlur(f, (0, 0), sigmaX=sigma * k, sigmaY=sigma * k)
    diff = g1 - tau * g2
    # Soft-threshold dark ridges (diff < eps -> black ink line).
    response = np.where(diff >= eps, 1.0, 1.0 + np.tanh(phi * (diff - eps)))
    ink = ((1.0 - np.clip(response, 0.0, 1.0)) * 255.0).astype(np.uint8)
    return (ink >= 120).astype(np.uint8) * 255


def _extract_multichannel_xdog_ink(rgb: np.ndarray, ppmm: float) -> np.ndarray:
    """Extract crisp comic/anime ink lineart across Lab L*, RGB min-channel, and adaptive ink."""
    smooth = cv2.bilateralFilter(rgb, d=5, sigmaColor=28, sigmaSpace=28)
    lab = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB)
    l_chan = lab[:, :, 0]
    min_rgb = np.min(smooth, axis=2)

    sigma = max(0.85, min(1.6, ppmm / 22.0))
    # XDoG tuned to pick up delicate anime eyelashes, hair strands, feathers, and folds cleanly.
    ink_l = _xdog_single_channel(l_chan, sigma=sigma, k=1.6, tau=0.992, eps=-0.004, phi=38.0)
    ink_c = _xdog_single_channel(min_rgb, sigma=sigma, k=1.6, tau=0.990, eps=-0.008, phi=34.0)

    # Also add local adaptive dark-line detector (catches bold anime contours cleanly).
    block = max(11, int(round(0.65 * ppmm)) | 1)
    adapt = cv2.adaptiveThreshold(
        l_chan, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, block, 11
    )
    # Gate adaptive lines by Sobel gradient magnitude so flat areas stay 100% spotless white!
    gx = cv2.Sobel(l_chan, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(l_chan, cv2.CV_32F, 0, 1, ksize=3)
    grad = cv2.magnitude(gx, gy)
    grad_gate = (grad >= 26.0).astype(np.uint8) * 255
    adapt_clean = cv2.bitwise_and(adapt, grad_gate)

    ink = cv2.bitwise_or(cv2.bitwise_or(ink_l, ink_c), adapt_clean)
    # Gentle 1px closing bridges micro-gaps in hair lines without thickening or muddying.
    ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    return ink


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


def _extract_salient_gold_accents(
    rgb: np.ndarray,
    black_mask: np.ndarray,
    safe_mask: np.ndarray,
    *,
    min_feature_mm: float,
    ppmm: float,
) -> tuple[np.ndarray, int]:
    """Extract restrained (5-20% area), high-chroma focal ENIG gold regions (never skin/white!)."""
    smooth = cv2.bilateralFilter(rgb, d=7, sigmaColor=40, sigmaSpace=40)
    hsv = cv2.cvtColor(smooth, cv2.COLOR_RGB2HSV)
    lab = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB).astype(np.float32)

    sat = hsv[:, :, 1].astype(np.float32) / 255.0
    val = hsv[:, :, 2].astype(np.float32) / 255.0
    chroma = np.hypot(lab[:, :, 1] - 128.0, lab[:, :, 2] - 128.0)

    # Exclude neutral/pale tones (white wings, light gray walls, soft peach skin).
    # Vivid magenta/red/gold/amber typography & ornaments sit well above S>=0.46 & chroma>=36.
    valid = (safe_mask > 0) & (black_mask == 0)
    total_valid = max(1, int(np.count_nonzero(valid)))

    # Adaptive chroma threshold targeting clean bold focal accents (target 6%..18% of board).
    salient_score = sat * (chroma / 60.0) * np.clip((val - 0.25) / 0.5, 0.0, 1.0)
    valid_scores = salient_score[valid]

    gold_raw = np.zeros_like(safe_mask)
    if valid_scores.size > 0 and float(np.percentile(valid_scores, 98)) > 0.28:
        # Pick top high-chroma threshold, never letting gold flood more than 20% of the canvas.
        thresh = max(0.32, float(np.percentile(valid_scores, 84)))
        cand = ((salient_score >= thresh) & valid & (sat >= 0.38) & (val >= 0.32)).astype(
            np.uint8
        ) * 255

        # Smooth gold accent shapes cleanly into bold graphic blocks (e.g. bold letters & hairpins).
        k_close = max(3, int(round(0.22 * ppmm)) | 1)
        k_open = max(3, int(round(max(min_feature_mm, 0.18) * ppmm)) | 1)
        cand = cv2.morphologyEx(
            cand, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_close, k_close))
        )
        cand = cv2.morphologyEx(
            cand, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_open, k_open))
        )
        cand = cv2.bitwise_and(cand, cv2.bitwise_and(safe_mask, cv2.bitwise_not(black_mask)))

        # If gold ratio is still too large (>22%), tighten threshold so gold stays restrained.
        if float(np.count_nonzero(cand)) / total_valid > 0.22:
            tight_t = float(np.percentile(valid_scores, 88))
            cand = ((salient_score >= tight_t) & (cand > 0)).astype(np.uint8) * 255

        gold_raw = cand

    min_gold_area = max(12, int(round((min_feature_mm * ppmm) ** 2 * 2.5)))
    return _remove_small_components(gold_raw, min_gold_area)


def _split_woodcut_black_gold_enig(
    art: PreparedArtwork,
    safe_mask: np.ndarray,
    min_feature_mm: float,
) -> CraftMasks:
    """Preserve B&W woodcut lineart 1:1 and promote enclosed dark-field typography to ENIG gold."""
    gray = cv2.cvtColor(art.rgb, cv2.COLOR_RGB2GRAY)
    # Clean Otsu threshold preserves razor-sharp black ink vs white canvas without blurring.
    _, white_raw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    white_raw = cv2.bitwise_and(white_raw, safe_mask)
    black_raw = cv2.bitwise_and(cv2.bitwise_not(white_raw), safe_mask)

    # Remove only tiny disconnected dust specks (never erode continuous black ink strokes!).
    min_dust = max(4, int(round((min_feature_mm * art.ppmm) ** 2 * 0.6)))
    black_clean, ink_removed = _remove_small_components(black_raw, min_dust)

    # Identify clean bright components fully surrounded by solid dark regions (e.g. titles/emblems)
    # and promote them to luxury ENIG gold accents!
    gold_mask = np.zeros_like(safe_mask)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(white_raw, connectivity=8)
    total_safe = max(1, int(np.count_nonzero(safe_mask)))
    max_accent_area = int(total_safe * 0.08)
    min_accent_area = max(10, int(round((min_feature_mm * art.ppmm) ** 2 * 1.2)))

    # Dilate solid black areas slightly to test whether a white component sits inside a dark field.
    black_blocks = cv2.morphologyEx(
        black_clean,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)),
    )
    dark_halo = cv2.dilate(
        black_blocks, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    )

    for lid in range(1, num_labels):
        area = int(stats[lid, cv2.CC_STAT_AREA])
        if not (min_accent_area <= area <= max_accent_area):
            continue
        x, y, bw, bh, _ = stats[lid]
        # Skip components touching the outer border (usually main white background).
        if x <= 2 or y <= 2 or (x + bw) >= art.width_px - 2 or (y + bh) >= art.height_px - 2:
            continue
        comp_roi = (labels[y : y + bh, x : x + bw] == lid).astype(np.uint8) * 255
        border = cv2.subtract(
            cv2.dilate(comp_roi, np.ones((3, 3), np.uint8)),
            comp_roi,
        )
        border_px = int(np.count_nonzero(border))
        if border_px == 0:
            continue
        halo_roi = dark_halo[y : y + bh, x : x + bw]
        dark_touch = int(np.count_nonzero(cv2.bitwise_and(border, halo_roi)))
        if dark_touch / border_px >= 0.85:
            gold_mask[y : y + bh, x : x + bw][comp_roi > 0] = 255

    # Ensure gold ratio stays restrained (<= 18% of board).
    if int(np.count_nonzero(gold_mask)) / total_safe > 0.18:
        gold_mask[:] = 0

    # Pure unbroken white silkscreen is everything inside safe_mask that is not black or gold.
    gold_guard = cv2.dilate(gold_mask, np.ones((3, 3), np.uint8))
    silk_raw = cv2.bitwise_and(
        safe_mask, cv2.bitwise_not(cv2.bitwise_or(black_clean, gold_guard))
    )
    silk_final, silk_removed = _remove_small_components(silk_raw, min_dust)

    black_ratio = float(np.count_nonzero(black_clean)) / total_safe
    gold_ratio = float(np.count_nonzero(gold_mask)) / total_safe
    white_ratio = float(np.count_nonzero(silk_final)) / total_safe

    return CraftMasks(
        preset_id=CraftPresetId.BLACK_GOLD_ENIG,
        copper_mask=safe_mask.copy(),
        solder_mask_open=gold_mask,
        silkscreen_mask=silk_final,
        color_silk_rgb=None,
        dfm_stats=DfmCleanupStats(
            min_feature_mm=min_feature_mm,
            detected_input_style="monochrome_woodcut",
            speckles_removed_ink=ink_removed,
            speckles_removed_silk=silk_removed,
            black_ratio=round(black_ratio, 4),
            gold_ratio=round(gold_ratio, 4),
            white_ratio=round(white_ratio, 4),
        ),
    )


def _split_black_gold_enig(
    art: PreparedArtwork,
    safe_mask: np.ndarray,
    min_feature_mm: float,
) -> CraftMasks:
    """Museum-grade Black Solder Mask (Ink+Shadows) + Crisp White Silkscreen + Focal ENIG Gold."""
    if _detect_monochrome_woodcut(art.rgb, safe_mask):
        return _split_woodcut_black_gold_enig(art, safe_mask, min_feature_mm)

    total_safe = max(1, int(np.count_nonzero(safe_mask)))

    # 1. Crisp multi-channel XDoG ink lineart (catches eyes, hair strands, feathers, colored lines).
    xdog_ink = _extract_multichannel_xdog_ink(art.rgb, art.ppmm)

    # 2. Clean solid graphic shadows ONLY for genuinely dark regions (clothes, badges, shadows).
    smooth = cv2.bilateralFilter(art.rgb, d=7, sigmaColor=36, sigmaSpace=36)
    l_chan = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB)[:, :, 0]
    valid_l = l_chan[safe_mask > 0]
    shadow_thresh = min(98, max(58, int(np.percentile(valid_l, 14)))) if valid_l.size > 0 else 76
    deep_shadows = (l_chan <= shadow_thresh).astype(np.uint8) * 255
    k_sh = max(3, int(round(0.18 * art.ppmm)) | 1)
    deep_shadows = cv2.morphologyEx(
        deep_shadows,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_sh, k_sh)),
    )
    deep_shadows = cv2.morphologyEx(
        deep_shadows,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_sh, k_sh)),
    )

    # Combine crisp XDoG ink + deep graphic shadows -> Black Solder Mask.
    black_raw = cv2.bitwise_and(cv2.bitwise_or(xdog_ink, deep_shadows), safe_mask)
    # Remove only tiny dust specks; preserve every continuous line!
    min_dust_px = max(5, int(round((min_feature_mm * art.ppmm) ** 2 * 0.75)))
    black_clean, ink_removed = _remove_small_components(black_raw, min_dust_px)

    # 3. Restrained high-chroma ENIG Gold focal accents (bold colored typography / ornaments).
    gold_clean, gold_removed = _extract_salient_gold_accents(
        art.rgb, black_clean, safe_mask, min_feature_mm=min_feature_mm, ppmm=art.ppmm
    )

    # Also promote bright crisp text/shapes enclosed inside solid dark shadow blocks to ENIG gold!
    white_in_dark = cv2.bitwise_and(
        cv2.bitwise_not(black_clean),
        cv2.dilate(deep_shadows, np.ones((5, 5), np.uint8)),
    )
    num_l, lbls, st, _ = cv2.connectedComponentsWithStats(white_in_dark, connectivity=8)
    for lid in range(1, num_l):
        area = int(st[lid, cv2.CC_STAT_AREA])
        if min_dust_px * 2 <= area <= int(total_safe * 0.03):
            x, y, bw, bh, _ = st[lid]
            if x > 2 and y > 2 and (x + bw) < art.width_px - 2 and (y + bh) < art.height_px - 2:
                comp = (lbls[y : y + bh, x : x + bw] == lid).astype(np.uint8) * 255
                border = cv2.subtract(cv2.dilate(comp, np.ones((3, 3), np.uint8)), comp)
                bpx = int(np.count_nonzero(border))
                if bpx > 0:
                    dt = int(
                        np.count_nonzero(
                            cv2.bitwise_and(border, deep_shadows[y : y + bh, x : x + bw])
                        )
                    )
                    if dt / bpx >= 0.85:
                        gold_clean[y : y + bh, x : x + bw][comp > 0] = 255

    # 4. Crisp, clean White Silkscreen fills the remaining bright subject & canvas!
    clearance_px = max(1, int(round(0.10 * art.ppmm)))
    gold_guard = cv2.dilate(
        gold_clean,
        cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, (clearance_px * 2 + 1, clearance_px * 2 + 1)
        ),
    )
    silk_raw = cv2.bitwise_and(
        safe_mask, cv2.bitwise_not(cv2.bitwise_or(black_clean, gold_guard))
    )
    overlap_px = int(np.count_nonzero(cv2.bitwise_and(gold_guard, cv2.bitwise_not(black_clean))))
    silk_final, silk_removed = _remove_small_components(silk_raw, min_dust_px)

    return CraftMasks(
        preset_id=CraftPresetId.BLACK_GOLD_ENIG,
        copper_mask=safe_mask.copy(),
        solder_mask_open=gold_clean,
        silkscreen_mask=silk_final,
        color_silk_rgb=None,
        dfm_stats=DfmCleanupStats(
            min_feature_mm=min_feature_mm,
            detected_input_style="color_illustration",
            speckles_removed_gold=gold_removed,
            speckles_removed_silk=silk_removed,
            speckles_removed_ink=ink_removed,
            silk_over_gold_removed_px=overlap_px,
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
    """Lineart-guided hex-grid ENIG gold halftone (sharp ink contours + airy metallic shading)."""
    total_safe = max(1, int(np.count_nonzero(safe_mask)))

    # 1. Extract crisp XDoG ink lineart so eyes, hair, and outlines NEVER dissolve into dot mush!
    ink_lines = _extract_multichannel_xdog_ink(art.rgb, art.ppmm)
    ink_lines = cv2.bitwise_and(ink_lines, safe_mask)

    # 2. High-contrast S-curve luminance so dark shadows drop to rich matte black.
    gray = cv2.cvtColor(art.rgb, cv2.COLOR_RGB2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.6, tileGridSize=(8, 8))
    luma = clahe.apply(gray).astype(np.float32) / 255.0
    # Stretch percentiles [p10..p92] -> [0..1] and apply gentle gamma for punchy metallic contrast.
    valid_l = luma[safe_mask > 0]
    if valid_l.size > 0:
        lo = float(np.percentile(valid_l, 10))
        hi = max(lo + 0.15, float(np.percentile(valid_l, 94)))
        luma = np.clip((luma - lo) / (hi - lo), 0.0, 1.0)
    luma = np.power(luma, 1.15)

    # Airy 1.15 mm hex pitch: crisp luxury metallic look + ~3,500 polygons (light for .eprj3!).
    min_gap_mm = max(0.20, min_feature_mm)
    pitch_mm = max(1.15, min_feature_mm * 5.2)
    max_r_mm = (pitch_mm - min_gap_mm) / 2.0
    min_r_mm = max(0.14, min_feature_mm / 2.0)

    pitch_px = pitch_mm * art.ppmm
    dy_px = pitch_px * math.sqrt(3.0) / 2.0
    sample_r = max(1, int(round(pitch_px * 0.42)))

    gold_mask = np.zeros_like(safe_mask)
    dots_kept = 0
    dots_dropped = 0

    h, w = safe_mask.shape
    row = 0
    y = dy_px * 0.65
    while y < h - dy_px * 0.45:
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

    # Carve crisp black ink lines cleanly through the gold halftone dots!
    ink_carve = cv2.dilate(ink_lines, np.ones((3, 3), np.uint8))
    gold_mask = cv2.bitwise_and(gold_mask, safe_mask)
    gold_mask = cv2.bitwise_and(gold_mask, cv2.bitwise_not(ink_carve))

    # Crisp thin white silkscreen outer framing border.
    border_outer = art.safe_copper_polygon_mm
    border_inner = border_outer.buffer(-0.35, quad_segs=14)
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
            detected_input_style="halftone_engraving",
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
    """Dispatch artwork to the selected high-craft PCB layer-splitting engine."""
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
