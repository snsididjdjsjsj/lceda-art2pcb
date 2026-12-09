"""v6 Ruthless physical-DFM quality audit & input complexity router for PCB artwork."""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from lceda_art2pcb.domain.models import CraftPresetId
from lceda_art2pcb.pipeline.layer_split import (
    CraftMasks,
    _detect_monochrome_woodcut,
    _detect_tritone_pcb_art,
)
from lceda_art2pcb.pipeline.preprocess import PreparedArtwork
from lceda_art2pcb.pipeline.vectorize import BoardVectorGeometry


@dataclass
class InputComplexityReport:
    """Pre-split diagnosis recommending optimal route for busy/complex user images."""

    input_kind: str  # "tritone_pcb_master" | "monochrome_woodcut" | "clean_graphic" | "busy_color"
    complexity_score: float  # 0..100 (higher = busier / harder for raw CV black-gold)
    edge_density: float
    color_entropy: float
    recommend_ai_stylize: bool
    recommended_action: str


@dataclass
class QualityAuditReport:
    """Honest physical manufacturability + visual quality score for generated PCB artwork."""

    passed: bool
    score: float  # 0..100
    edge_preservation: float  # 0..1
    thin_black_ratio: float  # % of black mask pixels thinner than physical DFM threshold
    thin_silk_ratio: float  # % of white silk pixels thinner than physical DFM threshold
    speckle_density_per_cm2: float  # tiny disconnected components (<0.15mm²) per cm²
    black_ratio: float
    gold_ratio: float
    white_ratio: float
    contour_fill_ratio: float
    total_vertices: int
    warnings: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)


def analyze_image_complexity(
    rgb: np.ndarray,
    board_mask: np.ndarray,
    preset_id: CraftPresetId,
) -> InputComplexityReport:
    """Diagnose whether input is ready for zero-loss vectorization or needs AI decluttering."""
    if _detect_tritone_pcb_art(rgb, board_mask):
        return InputComplexityReport(
            input_kind="tritone_pcb_master",
            complexity_score=12.0,
            edge_density=0.0,
            color_entropy=0.0,
            recommend_ai_stylize=False,
            recommended_action="检测到黑/白/金三色版画稿，直接进入零损分色与贝塞尔矢量化。",
        )
    if _detect_monochrome_woodcut(rgb, board_mask):
        return InputComplexityReport(
            input_kind="monochrome_woodcut",
            complexity_score=18.0,
            edge_density=0.0,
            color_entropy=0.0,
            recommend_ai_stylize=False,
            recommended_action="检测到高反差黑白版画稿，直接进入 1:1 锐化分色与沉金点缀。",
        )

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    edges = cv2.bitwise_and(cv2.Canny(gray, 60, 150), board_mask)
    valid_px = max(1, int(np.count_nonzero(board_mask)))
    edge_density = float(np.count_nonzero(edges)) / valid_px

    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    valid = board_mask > 0
    sat_mean = float(np.mean(hsv[:, :, 1][valid])) / 255.0
    grad_mid = float(np.mean((gray[valid] > 50) & (gray[valid] < 210)))

    # High midtone gradient + high edge clutter + rich saturation = busy illustration.
    complexity = min(100.0, round(edge_density * 480.0 + grad_mid * 45.0 + sat_mean * 35.0, 1))
    is_busy = complexity >= 42.0 or grad_mid >= 0.45

    if preset_id == CraftPresetId.BLACK_GOLD_ENIG and is_busy:
        return InputComplexityReport(
            input_kind="busy_color",
            complexity_score=complexity,
            edge_density=round(edge_density, 4),
            color_entropy=round(grad_mid, 4),
            recommend_ai_stylize=True,
            recommended_action=(
                "输入原图层次与纹理较繁碎，直接纯算法转黑金沉金易产生细碎噪点与误镀金；"
                "强烈建议先经 AI 三色版画语义减法重绘（如 Nano Banana 3 / Gemini / ComfyUI），"
                "或改用白油高清彩色丝印工艺。"
            ),
        )

    return InputComplexityReport(
        input_kind="clean_graphic" if not is_busy else "busy_color",
        complexity_score=complexity,
        edge_density=round(edge_density, 4),
        color_entropy=round(grad_mid, 4),
        recommend_ai_stylize=False,
        recommended_action="图像结构清晰，可直接进入物理分层与矢量化。",
    )


def _measure_thin_feature_ratio(
    mask: np.ndarray,
    *,
    ppmm: float,
    min_width_mm: float,
) -> float:
    """Estimate fraction of foreground pixels belonging to strokes thinner than `min_width_mm`.

    Uses Euclidean Distance Transform on a fast normalized grid (~12 px/mm) where stroke
    local diameter ~= 2 * max_local_distance_to_boundary.
    """
    fg_count = int(np.count_nonzero(mask))
    if fg_count < 64:
        return 0.0

    # Use >=24 px/mm so a 0.14mm stroke (r=0.07mm -> 1.68px) is accurately resolved above 1px!
    target_ppmm = max(24.0, 2.6 / max(min_width_mm, 0.05))
    scale = min(1.0, target_ppmm / max(ppmm, 1.0))
    if scale < 1.0:
        h, w = mask.shape
        work = cv2.resize(
            mask,
            (max(32, int(round(w * scale))), max(32, int(round(h * scale)))),
            interpolation=cv2.INTER_NEAREST,
        )
        eff_ppmm = ppmm * scale
    else:
        work = mask
        eff_ppmm = ppmm

    bin_m = (work > 0).astype(np.uint8)
    dist = cv2.distanceTransform(bin_m, cv2.DIST_L2, 5)
    # Local stroke width ~= 2 * local maximum of distance transform inside a small window.
    k = max(3, int(round(min_width_mm * eff_ppmm)) | 1)
    local_max_r = cv2.dilate(dist, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    min_r_px = (min_width_mm * eff_ppmm) / 2.0

    fg = bin_m > 0
    thin = fg & (local_max_r < min_r_px)
    return round(float(np.count_nonzero(thin)) / max(1, int(np.count_nonzero(fg))), 4)


def _measure_speckle_density(
    mask: np.ndarray,
    *,
    ppmm: float,
    area_cm2: float,
    max_speckle_mm2: float = 0.16,
) -> float:
    """Count tiny disconnected islands (<0.16mm²) per cm² to catch Dalmatian lace/text clutter."""
    if area_cm2 <= 1e-4 or int(np.count_nonzero(mask)) == 0:
        return 0.0
    max_px = max(4.0, max_speckle_mm2 * ppmm * ppmm)
    num_l, _, stats, _ = cv2.connectedComponentsWithStats(
        (mask > 0).astype(np.uint8), connectivity=8
    )
    tiny = sum(1 for lid in range(1, num_l) if int(stats[lid, cv2.CC_STAT_AREA]) <= max_px)
    return round(tiny / area_cm2, 2)


def _compute_edge_preservation(
    src_rgb: np.ndarray,
    masks: CraftMasks,
    board_mask: np.ndarray,
) -> float:
    """Measure structural edge recall between source artwork and final physical craft layers."""
    src_gray = cv2.cvtColor(src_rgb, cv2.COLOR_RGB2GRAY)
    if masks.color_silk_rgb is not None:
        out_gray = cv2.cvtColor(masks.color_silk_rgb, cv2.COLOR_RGB2GRAY)
    else:
        out_gray = np.full_like(src_gray, 20)
        out_gray[masks.solder_mask_open > 0] = 165
        out_gray[masks.silkscreen_mask > 0] = 245

    src_e = cv2.Canny(src_gray, 70, 160)
    out_e = cv2.Canny(out_gray, 50, 130)

    src_e = cv2.bitwise_and(src_e, board_mask)
    out_e = cv2.bitwise_and(out_e, board_mask)

    src_count = int(np.count_nonzero(src_e))
    if src_count == 0:
        return 1.0

    out_tol = cv2.dilate(out_e, np.ones((7, 7), np.uint8))
    matched = int(np.count_nonzero(cv2.bitwise_and(src_e, out_tol)))
    return round(min(1.0, matched / src_count), 4)


def audit_artwork_quality(
    art: PreparedArtwork,
    masks: CraftMasks,
    geom: BoardVectorGeometry,
) -> QualityAuditReport:
    """Run honest physical-DFM & visual quality audit on generated PCB art."""
    stats = masks.dfm_stats
    warnings: list[str] = []
    failures: list[str] = []

    edge_score = _compute_edge_preservation(art.rgb, masks, art.board_mask)
    board_area_ratio = float(np.count_nonzero(art.board_mask)) / max(
        1, art.width_px * art.height_px
    )
    board_area_cm2 = max(0.1, (art.width_mm * art.height_mm * board_area_ratio) / 100.0)
    summary = geom.summary()
    total_vertices = int(summary["total_vertices"])

    # Real physical thickness & speckle clutter measurement on binary masks.
    black_mask = cv2.bitwise_and(
        art.board_mask,
        cv2.bitwise_not(cv2.bitwise_or(masks.solder_mask_open, masks.silkscreen_mask)),
    )
    dfm_floor_mm = 0.14
    if masks.preset_id == CraftPresetId.BLACK_GOLD_ENIG:
        thin_black = _measure_thin_feature_ratio(
            black_mask, ppmm=art.ppmm, min_width_mm=dfm_floor_mm
        )
        thin_silk = _measure_thin_feature_ratio(
            masks.silkscreen_mask, ppmm=art.ppmm, min_width_mm=dfm_floor_mm
        )
        speckles_cm2 = round(
            _measure_speckle_density(black_mask, ppmm=art.ppmm, area_cm2=board_area_cm2)
            + _measure_speckle_density(
                masks.solder_mask_open, ppmm=art.ppmm, area_cm2=board_area_cm2
            ),
            2,
        )
    else:
        thin_black = 0.0
        thin_silk = 0.0
        speckles_cm2 = 0.0

    # 1. Edge preservation check
    min_edge = 0.55 if masks.preset_id != CraftPresetId.HALFTONE_RETRO else 0.40
    if edge_score < min_edge:
        failures.append(
            f"边缘/线稿保留率偏低 ({edge_score:.2f} < {min_edge:.2f})，图像可能过糊或细节丢失。"
        )
    elif edge_score < min_edge + 0.12:
        warnings.append(
            f"边缘保留率中等 ({edge_score:.2f})，建议提高对比度或先走 AI 版画重绘。"
        )

    # 2. Honest physical manufacturability checks for black_gold_enig
    if masks.preset_id == CraftPresetId.BLACK_GOLD_ENIG:
        if stats.gold_ratio > 0.30:
            failures.append(
                f"沉金占比过高 ({stats.gold_ratio:.1%} > 30%)，画面易显浑浊，应保持沉金克制点缀。"
            )
        if stats.black_ratio < 0.04:
            failures.append(f"黑油线稿/阴影占比过低 ({stats.black_ratio:.1%})，主体轮廓可能缺失。")
        if thin_black > 0.38:
            failures.append(
                f"过细黑油线条占比过高 ({thin_black:.1%} < 0.14mm)，实物白油丝印极易糊线；"
                "建议先用 AI 三色版画重绘加粗笔触。"
            )
        elif thin_black > 0.22:
            warnings.append(
                f"存在较多极细黑油线条 ({thin_black:.1%} < 0.14mm)，实物 10cm 板上细节易变淡。"
            )
        if speckles_cm2 > 16.0:
            failures.append(
                f"碎斑/微碎杂点密度过高 ({speckles_cm2:.1f}/cm²)，画面过于繁碎不适合实物制板。"
            )
        elif speckles_cm2 > 8.0:
            warnings.append(
                f"检测到一定量碎斑/微碎字 ({speckles_cm2:.1f}/cm²)，建议先做 AI 语义减法清理。"
            )

    # 3. Contour integrity check
    if not art.board_polygon_mm.is_valid or art.board_polygon_mm.is_empty:
        failures.append("板框几何无效或为空。")
    elif board_area_ratio < 0.15:
        failures.append(f"异形板框面积占比过小 ({board_area_ratio:.1%})，可能发生了抠图残缺。")

    # 4. Vertex budget check
    if total_vertices > 250000:
        warnings.append(f"矢量顶点数偏高 ({total_vertices})，建议略微增大简化容差或半调点距。")

    score = 100.0
    score -= max(0.0, (0.80 - edge_score) * 55.0)
    score -= max(0.0, (thin_black - 0.12) * 55.0)
    score -= max(0.0, (speckles_cm2 - 5.0) * 1.4)
    score -= len(warnings) * 5.0
    score -= len(failures) * 24.0
    score = round(max(0.0, min(100.0, score)), 1)

    return QualityAuditReport(
        passed=len(failures) == 0,
        score=score,
        edge_preservation=edge_score,
        thin_black_ratio=thin_black,
        thin_silk_ratio=thin_silk,
        speckle_density_per_cm2=speckles_cm2,
        black_ratio=stats.black_ratio,
        gold_ratio=stats.gold_ratio,
        white_ratio=stats.white_ratio,
        contour_fill_ratio=round(board_area_ratio, 4),
        total_vertices=total_vertices,
        warnings=warnings,
        failures=failures,
    )
