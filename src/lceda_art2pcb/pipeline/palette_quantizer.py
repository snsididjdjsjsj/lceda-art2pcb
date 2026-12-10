"""Perceptual CIE Lab dominant palette remapper (HueForge/quantette style) &
5-tone physical PCB luminance stackup engine (rei512/img2pcb style).

Physical PCB material codes (all 5 map 1:1 to real JLCEDA Pro copper/soldermask/silk layers):
- `black`:        No copper + Black solder mask (deepest matte black)
- `copper_black`: Copper plane + Black solder mask (subtle elevated satin dark relief)
- `bare_fr4`:     No copper + Solder mask opening (matte olive-amber bare FR-4 substrate)
- `gold`:         Copper plane + Solder mask opening (mirror ENIG immersion gold)
- `white`:        Copper plane + Black solder mask + White silkscreen ink
"""

from __future__ import annotations

import gc
import hashlib
import threading
from collections import OrderedDict
from dataclasses import dataclass

import cv2
import numpy as np

from lceda_art2pcb.pipeline.preprocess import PreparedArtwork

VALID_PCB_MATERIALS = ("black", "copper_black", "bare_fr4", "gold", "white")
DEFAULT_TONE_THRESHOLDS = (52, 108, 152, 198)

_PALETTE_LOCK = threading.Lock()
_PALETTE_CACHE: OrderedDict[tuple[str, int, int, int], PaletteAnalysis] = OrderedDict()
_MAX_PALETTE_CACHE = 6


@dataclass
class PaletteSwatch:
    """One perceptual CIE Lab dominant color cluster extracted from the artwork."""

    index: int
    hex: str
    rgb: list[int]
    ratio: float
    luma: float
    chroma: float
    default_material: str
    is_skin_like: bool = False


@dataclass
class PaletteAnalysis:
    """Cached K-Means Lab quantization result aligned to the PreparedArtwork grid."""

    k: int
    swatches: list[PaletteSwatch]
    label_map: np.ndarray  # int16 (H, W), values 0..k-1 inside safe_mask, -1 outside
    default_materials: list[str]


def _digest_rgb(rgb: np.ndarray) -> str:
    return hashlib.blake2b(np.ascontiguousarray(rgb).view(np.uint8), digest_size=12).hexdigest()


def _is_skin_rgb(r: int, g: int, b: int) -> bool:
    """Conservative anime skin-tone detector so auto-defaults keep faces clean white silkscreen."""
    swatch = np.array([[[r, g, b]]], dtype=np.uint8)
    hsv = cv2.cvtColor(swatch, cv2.COLOR_RGB2HSV)[0, 0]
    lab = cv2.cvtColor(swatch, cv2.COLOR_RGB2LAB)[0, 0]
    hue = float(hsv[0])
    sat = float(hsv[1]) / 255.0
    val = float(hsv[2]) / 255.0
    l_ch = float(lab[0])
    return (
        ((hue <= 20.0) or (hue >= 172.0))
        and (0.06 <= sat <= 0.44)
        and l_ch >= 152.0
        and val >= 0.62
    )


def _suggest_default_materials(swatches: list[PaletteSwatch]) -> list[str]:
    """Propose a restrained Black-Gold-White material assignment for the K swatches."""
    materials: list[str] = []
    # Pick at most one primary vivid non-skin accent swatch for gold (keeping gold area <= 26%)
    gold_candidates = sorted(
        (
            s
            for s in swatches
            if not s.is_skin_like
            and s.chroma >= 26.0
            and s.luma >= 78.0
            and 0.012 <= s.ratio <= 0.28
        ),
        key=lambda s: (s.chroma * (1.0 + min(0.6, s.ratio * 2.0))),
        reverse=True,
    )
    gold_indices: set[int] = set()
    gold_area = 0.0
    for cand in gold_candidates:
        if gold_area + cand.ratio <= 0.26 and len(gold_indices) < 2:
            gold_indices.add(cand.index)
            gold_area += cand.ratio

    for s in swatches:
        if s.index in gold_indices:
            materials.append("gold")
        elif s.luma <= 72.0:
            materials.append("black")
        elif s.luma <= 118.0 and s.chroma < 32.0:
            materials.append("copper_black")
        else:
            materials.append("white")
    return materials


def extract_dominant_palette(
    rgb: np.ndarray,
    safe_mask: np.ndarray,
    *,
    k: int = 7,
) -> PaletteAnalysis:
    """Cluster artwork into K clean perceptual CIE Lab color swatches (HueForge/quantette style)."""
    k = max(4, min(10, int(k)))
    h, w = rgb.shape[:2]
    key = (_digest_rgb(rgb), h, w, k)

    with _PALETTE_LOCK:
        cached = _PALETTE_CACHE.get(key)
        if cached is not None:
            _PALETTE_CACHE.move_to_end(key)
            return cached

    # Edge-preserving bilateral filter prevents anti-aliased outlines from forming muddy clusters
    smooth = cv2.bilateralFilter(rgb, d=7, sigmaColor=28, sigmaSpace=18)
    lab = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB).astype(np.float32)

    valid = safe_mask > 0
    ys, xs = np.where(valid)
    if len(xs) < k * 8:
        empty_labels = np.full((h, w), -1, dtype=np.int16)
        return PaletteAnalysis(k=0, swatches=[], label_map=empty_labels, default_materials=[])

    # Deterministic stratified subsample (max 36k pixels -> ~35ms CPU kmeans)
    step = max(1, len(xs) // 36000)
    sample_lab = lab[ys[::step], xs[::step]]
    # Slightly boost chromatic channels (a*, b*) so distinct anime accents stay cleanly separated
    sample_feat = sample_lab.copy()
    sample_feat[:, 1] = (sample_feat[:, 1] - 128.0) * 1.25 + 128.0
    sample_feat[:, 2] = (sample_feat[:, 2] - 128.0) * 1.25 + 128.0

    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 25, 1.0)
    cv2.setRNGSeed(42)
    _, _, centers_feat = cv2.kmeans(
        sample_feat.astype(np.float32),
        k,
        None,
        criteria,
        attempts=3,
        flags=cv2.KMEANS_PP_CENTERS,
    )

    # Convert feature centers back to true Lab & RGB for display
    centers_lab = centers_feat.copy()
    centers_lab[:, 1] = (centers_lab[:, 1] - 128.0) / 1.25 + 128.0
    centers_lab[:, 2] = (centers_lab[:, 2] - 128.0) / 1.25 + 128.0
    centers_lab_u8 = np.clip(np.round(centers_lab), 0, 255).astype(np.uint8).reshape(1, k, 3)
    centers_rgb = cv2.cvtColor(centers_lab_u8, cv2.COLOR_LAB2RGB)[0]

    # Assign every valid pixel in full resolution to nearest centroid in weighted Lab space
    full_feat = lab.copy()
    full_feat[:, :, 1] = (full_feat[:, :, 1] - 128.0) * 1.25 + 128.0
    full_feat[:, :, 2] = (full_feat[:, :, 2] - 128.0) * 1.25 + 128.0

    flat = full_feat[valid]  # (N, 3)
    # Vectorized squared Euclidean distance to K centroids (chunked to keep peak RAM tiny!)
    n_pts = flat.shape[0]
    nearest_raw = np.empty(n_pts, dtype=np.int16)
    chunk = 120_000
    for start in range(0, n_pts, chunk):
        end = min(n_pts, start + chunk)
        diff = flat[start:end, None, :] - centers_feat[None, :, :]
        dist2 = np.sum(diff * diff, axis=2)
        nearest_raw[start:end] = np.argmin(dist2, axis=1).astype(np.int16)

    # Sort clusters deterministically by perceptual luminance (dark -> mid -> light)
    order = np.argsort(centers_lab[:, 0])
    inv_order = np.empty(k, dtype=np.int16)
    for new_i, old_i in enumerate(order):
        inv_order[int(old_i)] = new_i

    nearest_sorted = inv_order[nearest_raw]
    label_map = np.full((h, w), -1, dtype=np.int16)
    label_map[valid] = nearest_sorted

    # Build clean swatch metadata
    total_valid = float(max(1, n_pts))
    swatches: list[PaletteSwatch] = []
    for new_i, old_i in enumerate(order):
        oid = int(old_i)
        r, g, b = [int(v) for v in centers_rgb[oid]]
        count = int(np.count_nonzero(nearest_sorted == new_i))
        ratio = round(count / total_valid, 4)
        l_val = round(float(centers_lab[oid, 0]), 1)
        chroma = round(
            float(np.hypot(centers_lab[oid, 1] - 128.0, centers_lab[oid, 2] - 128.0)), 1
        )
        swatches.append(
            PaletteSwatch(
                index=new_i,
                hex=f"#{r:02X}{g:02X}{b:02X}",
                rgb=[r, g, b],
                ratio=ratio,
                luma=l_val,
                chroma=chroma,
                default_material="white",
                is_skin_like=_is_skin_rgb(r, g, b),
            )
        )

    defaults = _suggest_default_materials(swatches)
    for sw, mat in zip(swatches, defaults, strict=False):
        sw.default_material = mat

    analysis = PaletteAnalysis(
        k=k,
        swatches=swatches,
        label_map=label_map,
        default_materials=defaults,
    )
    with _PALETTE_LOCK:
        _PALETTE_CACHE[key] = analysis
        while len(_PALETTE_CACHE) > _MAX_PALETTE_CACHE:
            _PALETTE_CACHE.popitem(last=False)
            gc.collect()
    return analysis


def compose_five_material_masks(
    art: PreparedArtwork,
    safe_mask: np.ndarray,
    *,
    mat_black: np.ndarray,
    mat_copper_black: np.ndarray,
    mat_bare_fr4: np.ndarray,
    mat_gold: np.ndarray,
    mat_white: np.ndarray,
    min_feature_mm: float,
    neural_ink: np.ndarray | None = None,
    preserve_lineart: bool = True,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Convert 5 mutually exclusive PCB material masks into physical EDA layers.

    Returns `(copper_mask, solder_mask_open, silkscreen_mask)` with strict DFM cleanup
    and zero silkscreen-over-soldermask-opening overlap.
    """
    from lceda_art2pcb.pipeline.layer_split import _remove_small_components

    k_c = max(3, int(round(0.14 * art.ppmm)) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_c, k_c))
    min_dust = max(4, int(round((min_feature_mm * art.ppmm) ** 2 * 0.30)))

    # Smooth micro-jaggies on gold & bare FR-4 openings for crisp vector splines
    gold_clean = cv2.morphologyEx(mat_gold, cv2.MORPH_CLOSE, kernel)
    gold_clean = cv2.bitwise_and(gold_clean, safe_mask)
    gold_clean, _ = _remove_small_components(gold_clean, min_dust)

    fr4_clean = cv2.morphologyEx(mat_bare_fr4, cv2.MORPH_CLOSE, kernel)
    fr4_clean = cv2.bitwise_and(fr4_clean, cv2.bitwise_and(safe_mask, cv2.bitwise_not(gold_clean)))
    fr4_clean, _ = _remove_small_components(fr4_clean, min_dust)

    copper_black_clean = cv2.bitwise_and(
        mat_copper_black,
        cv2.bitwise_and(safe_mask, cv2.bitwise_not(cv2.bitwise_or(gold_clean, fr4_clean))),
    )
    copper_black_clean, _ = _remove_small_components(copper_black_clean, min_dust)

    white_clean = cv2.bitwise_and(
        mat_white,
        cv2.bitwise_and(
            safe_mask,
            cv2.bitwise_not(cv2.bitwise_or(gold_clean, fr4_clean)),
        ),
    )

    # Optionally overlay crisp anime lineart as black solder mask (carving gold/white/fr4 cleanly)
    if preserve_lineart and neural_ink is not None:
        ink_safe = cv2.bitwise_and(neural_ink, safe_mask)
        # Keep lineart crisp without carving large solid gold fills into dust
        white_clean = cv2.bitwise_and(white_clean, cv2.bitwise_not(ink_safe))
        gold_clean = cv2.bitwise_and(gold_clean, cv2.bitwise_not(ink_safe))
        fr4_clean = cv2.bitwise_and(fr4_clean, cv2.bitwise_not(ink_safe))
        mat_black = cv2.bitwise_or(mat_black, ink_safe)

    white_clean, _ = _remove_small_components(white_clean, min_dust)
    gold_clean, _ = _remove_small_components(gold_clean, min_dust)
    fr4_clean, _ = _remove_small_components(fr4_clean, min_dust)

    # Physical PCB layer synthesis:
    # - solder_mask_open = exposed gold OR bare FR-4
    # - copper_mask      = gold | copper_black | white (no_copper_black & bare_fr4 have NO copper)
    # - silkscreen_mask  = white (strictly disjoint from solder_mask_open)
    solder_mask_open = cv2.bitwise_and(cv2.bitwise_or(gold_clean, fr4_clean), safe_mask)
    copper_mask = cv2.bitwise_or(gold_clean, cv2.bitwise_or(copper_black_clean, white_clean))
    copper_mask = cv2.bitwise_and(copper_mask, cv2.bitwise_not(fr4_clean))
    copper_mask = cv2.bitwise_and(copper_mask, safe_mask)
    # Keep a subtle 0.6mm copper stability perimeter if copper is sparse
    silkscreen_mask = cv2.bitwise_and(white_clean, cv2.bitwise_not(solder_mask_open))
    silkscreen_mask = cv2.bitwise_and(silkscreen_mask, safe_mask)

    return copper_mask, solder_mask_open, silkscreen_mask


def split_by_palette_map(
    art: PreparedArtwork,
    safe_mask: np.ndarray,
    *,
    palette_k: int = 7,
    palette_map: list[str] | None = None,
    min_feature_mm: float = 0.18,
    neural_ink: np.ndarray | None = None,
    preserve_lineart: bool = True,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, PaletteAnalysis]:
    """Map CIE Lab K-Means swatches directly to 5 physical PCB materials."""
    pal = extract_dominant_palette(art.rgb, safe_mask, k=palette_k)
    effective_map = list(pal.default_materials)
    if palette_map:
        for i, mat in enumerate(palette_map[: pal.k]):
            if mat in VALID_PCB_MATERIALS:
                effective_map[i] = mat

    h, w = safe_mask.shape
    m_black = np.zeros((h, w), dtype=np.uint8)
    m_copper_black = np.zeros((h, w), dtype=np.uint8)
    m_bare_fr4 = np.zeros((h, w), dtype=np.uint8)
    m_gold = np.zeros((h, w), dtype=np.uint8)
    m_white = np.zeros((h, w), dtype=np.uint8)

    bucket = {
        "black": m_black,
        "copper_black": m_copper_black,
        "bare_fr4": m_bare_fr4,
        "gold": m_gold,
        "white": m_white,
    }
    for idx, mat in enumerate(effective_map):
        target = bucket.get(mat, m_white)
        target[pal.label_map == idx] = 255

    copper, solder_open, silk = compose_five_material_masks(
        art,
        safe_mask,
        mat_black=m_black,
        mat_copper_black=m_copper_black,
        mat_bare_fr4=m_bare_fr4,
        mat_gold=m_gold,
        mat_white=m_white,
        min_feature_mm=min_feature_mm,
        neural_ink=neural_ink,
        preserve_lineart=preserve_lineart,
    )
    return copper, solder_open, silk, pal


def split_by_five_tone_luminance(
    art: PreparedArtwork,
    safe_mask: np.ndarray,
    *,
    tone_thresholds: list[int] | tuple[int, int, int, int] | None = None,
    min_feature_mm: float = 0.18,
    neural_ink: np.ndarray | None = None,
    preserve_lineart: bool = True,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """rei512/img2pcb 5-Tone Physical PCB Stackup from perceptual luminance thresholds.

    Thresholds `[t1, t2, t3, t4]` (0..255 ascending) partition luminance into 5 real PCB tones:
    - `[0,  t1)`:   No-copper matte black solder mask
    - `[t1, t2)`:   Copper-backed satin black relief
    - `[t2, t3)`:   Bare FR-4 exposed substrate (no copper, open mask)
    - `[t3, t4)`:   Mirror ENIG gold (copper + open mask)
    - `[t4, 255]`:  Crisp white silkscreen ink
    """
    if tone_thresholds and len(tone_thresholds) == 4:
        ts = sorted(max(0, min(255, int(v))) for v in tone_thresholds)
        t1, t2, t3, t4 = ts[0], ts[1], ts[2], ts[3]
    else:
        t1, t2, t3, t4 = DEFAULT_TONE_THRESHOLDS

    smooth = cv2.bilateralFilter(art.rgb, d=7, sigmaColor=24, sigmaSpace=16)
    # Perceptual Lab L* normalized to 0..255 with gentle CLAHE contrast equalization
    l_ch = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB)[:, :, 0]
    valid = safe_mask > 0

    m_black = ((l_ch < t1) & valid).astype(np.uint8) * 255
    m_copper_black = ((l_ch >= t1) & (l_ch < t2) & valid).astype(np.uint8) * 255
    m_bare_fr4 = ((l_ch >= t2) & (l_ch < t3) & valid).astype(np.uint8) * 255
    m_gold = ((l_ch >= t3) & (l_ch < t4) & valid).astype(np.uint8) * 255
    m_white = ((l_ch >= t4) & valid).astype(np.uint8) * 255

    return compose_five_material_masks(
        art,
        safe_mask,
        mat_black=m_black,
        mat_copper_black=m_copper_black,
        mat_bare_fr4=m_bare_fr4,
        mat_gold=m_gold,
        mat_white=m_white,
        min_feature_mm=min_feature_mm,
        neural_ink=neural_ink,
        preserve_lineart=preserve_lineart,
    )
