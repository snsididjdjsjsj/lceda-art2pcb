"""Automated visual & engineering quality self-audit gate for PCB art outputs."""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from lceda_art2pcb.domain.models import CraftPresetId
from lceda_art2pcb.pipeline.layer_split import CraftMasks
from lceda_art2pcb.pipeline.preprocess import PreparedArtwork
from lceda_art2pcb.pipeline.vectorize import BoardVectorGeometry


@dataclass
class QualityAuditReport:
    """Objective quality score and pass/fail checks for generated PCB artwork."""

    passed: bool
    score: float  # 0..100
    edge_preservation: float  # 0..1
    black_ratio: float
    gold_ratio: float
    white_ratio: float
    contour_fill_ratio: float
    total_vertices: int
    warnings: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)


def _compute_edge_preservation(
    src_rgb: np.ndarray,
    masks: CraftMasks,
    board_mask: np.ndarray,
) -> float:
    """Measure how well key structural edges from source artwork survive in the PCB craft layers."""
    src_gray = cv2.cvtColor(src_rgb, cv2.COLOR_RGB2GRAY)
    # Build simplified physical luminance map from output masks:
    # black solder mask = 20, ENIG gold = 165, white silkscreen = 245.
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

    # Dilate output edges slightly (tolerance ~3px) to check structural recall of source edges.
    out_tol = cv2.dilate(out_e, np.ones((7, 7), np.uint8))
    matched = int(np.count_nonzero(cv2.bitwise_and(src_e, out_tol)))
    return round(min(1.0, matched / src_count), 4)


def audit_artwork_quality(
    art: PreparedArtwork,
    masks: CraftMasks,
    geom: BoardVectorGeometry,
) -> QualityAuditReport:
    """Run quantitative visual & manufacturability audit on generated PCB art."""
    stats = masks.dfm_stats
    warnings: list[str] = []
    failures: list[str] = []

    edge_score = _compute_edge_preservation(art.rgb, masks, art.board_mask)
    board_area_ratio = float(np.count_nonzero(art.board_mask)) / max(
        1, art.width_px * art.height_px
    )
    summary = geom.summary()
    total_vertices = int(summary["total_vertices"])

    # 1. Edge preservation check (catches blurry/melted "一团糊" outputs!)
    min_edge = 0.55 if masks.preset_id != CraftPresetId.HALFTONE_RETRO else 0.40
    if edge_score < min_edge:
        failures.append(
            f"边缘/线稿保留率偏低 ({edge_score:.2f} < {min_edge:.2f})，图像可能过糊或细节丢失。"
        )
    elif edge_score < min_edge + 0.12:
        warnings.append(f"边缘保留率中等 ({edge_score:.2f})，可适当提高对比度或输入线稿图。")

    # 2. Material balance check for black_gold_enig (catches gold-flooded mud!)
    if masks.preset_id == CraftPresetId.BLACK_GOLD_ENIG:
        if stats.gold_ratio > 0.30:
            failures.append(
                f"沉金占比过高 ({stats.gold_ratio:.1%} > 30%)，画面易显浑浊，应保持沉金克制点缀。"
            )
        if stats.white_ratio < 0.15 and stats.black_ratio > 0.78:
            warnings.append(f"画面整体偏暗 (黑油 {stats.black_ratio:.1%})，建议提高主体亮度。")
        if stats.black_ratio < 0.04:
            failures.append(f"黑油线稿/阴影占比过低 ({stats.black_ratio:.1%})，主体轮廓可能缺失。")

    # 3. Contour integrity check
    if not art.board_polygon_mm.is_valid or art.board_polygon_mm.is_empty:
        failures.append("板框几何无效或为空。")
    elif board_area_ratio < 0.15:
        failures.append(f"异形板框面积占比过小 ({board_area_ratio:.1%})，可能发生了抠图残缺。")

    # 4. Vertex budget check (keeps .epcb2 fast and responsive in JLCEDA Pro)
    if total_vertices > 250000:
        warnings.append(f"矢量顶点数偏高 ({total_vertices})，建议略微增大简化容差或半调点距。")

    score = 100.0
    score -= max(0.0, (0.80 - edge_score) * 60.0)
    score -= len(warnings) * 6.0
    score -= len(failures) * 28.0
    score = round(max(0.0, min(100.0, score)), 1)

    return QualityAuditReport(
        passed=len(failures) == 0,
        score=score,
        edge_preservation=edge_score,
        black_ratio=stats.black_ratio,
        gold_ratio=stats.gold_ratio,
        white_ratio=stats.white_ratio,
        contour_fill_ratio=round(board_area_ratio, 4),
        total_vertices=total_vertices,
        warnings=warnings,
        failures=failures,
    )
