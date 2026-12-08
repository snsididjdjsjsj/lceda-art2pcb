"""JLC free-coupon & DFM preflight rules engine with deterministic auto-fix."""

from __future__ import annotations

from lceda_art2pcb.domain.models import (
    CheckItem,
    CheckSeverity,
    DesignSpec,
    PreflightReport,
)
from lceda_art2pcb.domain.presets import get_preset

FREE_COUPON_MAX_MM = 100.0


def evaluate_preflight(spec: DesignSpec) -> PreflightReport:
    """Validate a DesignSpec against JLC free-coupon limits and craft DFM rules."""
    preset = get_preset(spec.preset_id)
    checks: list[CheckItem] = []

    # 1. Free-coupon board size redline (<= 100.0 x 100.0 mm)
    if spec.board.free_coupon_mode:
        if spec.board.width_mm <= FREE_COUPON_MAX_MM and spec.board.height_mm <= FREE_COUPON_MAX_MM:
            checks.append(
                CheckItem(
                    code="COUPON_SIZE",
                    title="免费券尺寸红线 (≤100×100mm)",
                    severity=CheckSeverity.PASS,
                    message=(
                        f"板框尺寸 {spec.board.width_mm:.2f} × {spec.board.height_mm:.2f} mm "
                        f"在 {FREE_COUPON_MAX_MM:.0f} × {FREE_COUPON_MAX_MM:.0f} mm 免费范围内。"
                    ),
                )
            )
        else:
            checks.append(
                CheckItem(
                    code="COUPON_SIZE",
                    title="免费券尺寸红线 (≤100×100mm)",
                    severity=CheckSeverity.ERROR,
                    message=(
                        f"当前尺寸 {spec.board.width_mm:.2f} × {spec.board.height_mm:.2f} mm "
                        f"超出免费打样/EDA专用券上限 "
                        f"{FREE_COUPON_MAX_MM:.0f} × {FREE_COUPON_MAX_MM:.0f} mm。"
                    ),
                    auto_fixable=True,
                    fix_hint="按原宽高比等比缩放到长边 <= 100.0 mm。",
                )
            )

    # 2. Layer count check
    if spec.board.layers == preset.copper_layers:
        checks.append(
            CheckItem(
                code="COUPON_LAYERS",
                title="铜层数量匹配",
                severity=CheckSeverity.PASS,
                message=f"层数 {spec.board.layers} 层符合预设「{preset.name_zh}」要求。",
            )
        )
    else:
        checks.append(
            CheckItem(
                code="COUPON_LAYERS",
                title="铜层数量匹配",
                severity=CheckSeverity.ERROR,
                message=(
                    f"当前层数 {spec.board.layers} 与预设要求 {preset.copper_layers} 层不一致。"
                ),
                auto_fixable=True,
                fix_hint=f"调整层数为 {preset.copper_layers} 层。",
            )
        )

    # 3. Minimum feature width DFM protection
    min_req = max(preset.min_copper_feature_mm, preset.min_silk_feature_mm)
    if spec.min_feature_mm >= min_req:
        checks.append(
            CheckItem(
                code="DFM_MIN_FEATURE",
                title="制板最小特征线宽保护",
                severity=CheckSeverity.PASS,
                message=f"最小特征宽度 {spec.min_feature_mm:.2f} mm ≥ 工艺下限 {min_req:.2f} mm。",
            )
        )
    else:
        checks.append(
            CheckItem(
                code="DFM_MIN_FEATURE",
                title="制板最小特征线宽保护",
                severity=CheckSeverity.ERROR,
                message=(
                    f"最小特征宽度 {spec.min_feature_mm:.2f} mm 低于工艺下限 {min_req:.2f} mm，"
                    "可能导致露铜/丝印断线或脱落。"
                ),
                auto_fixable=True,
                fix_hint=f"将 min_feature_mm 提升至 {min_req:.2f} mm 并启用形态学细线保护。",
            )
        )

    # 4. Corner radius sanity check
    max_radius = min(spec.board.width_mm, spec.board.height_mm) / 4.0
    if spec.board.corner_radius_mm <= max_radius:
        checks.append(
            CheckItem(
                code="GEOM_CORNER_RADIUS",
                title="板框圆角半径合理性",
                severity=CheckSeverity.PASS,
                message=f"圆角半径 {spec.board.corner_radius_mm:.2f} mm 合理。",
            )
        )
    else:
        checks.append(
            CheckItem(
                code="GEOM_CORNER_RADIUS",
                title="板框圆角半径合理性",
                severity=CheckSeverity.ERROR,
                message=(
                    f"圆角半径 {spec.board.corner_radius_mm:.2f} mm 过大"
                    f"（建议 ≤ {max_radius:.2f} mm）。"
                ),
                auto_fixable=True,
                fix_hint=f"将圆角半径收窄至 {min(2.0, max_radius):.2f} mm。",
            )
        )

    # 5. Back-side single mirror check
    if spec.back_image is not None and not spec.mirror_back_once:
        checks.append(
            CheckItem(
                code="DFM_BACK_MIRROR",
                title="底面生产方向单次镜像",
                severity=CheckSeverity.ERROR,
                message="检测到双面艺术画，但未开启底面单次镜像，实物背面文字与图案将会左右颠倒。",
                auto_fixable=True,
                fix_hint="开启 mirror_back_once=True，并在交付说明中标注“请勿二次镜像”。",
            )
        )
    else:
        checks.append(
            CheckItem(
                code="DFM_BACK_MIRROR",
                title="底面生产方向单次镜像",
                severity=CheckSeverity.PASS,
                message="底面镜像策略正常。",
            )
        )

    # 6. Lanyard hole diameter check
    if spec.board.add_lanyard_hole:
        if 2.0 <= spec.board.hole_diameter_mm <= 6.0:
            checks.append(
                CheckItem(
                    code="GEOM_LANYARD_HOLE",
                    title="挂件孔径强度检查",
                    severity=CheckSeverity.PASS,
                    message=f"挂孔直径 {spec.board.hole_diameter_mm:.2f} mm 适合常见挂绳/钥匙圈。",
                )
            )
        else:
            checks.append(
                CheckItem(
                    code="GEOM_LANYARD_HOLE",
                    title="挂件孔径强度检查",
                    severity=CheckSeverity.WARN,
                    message=(
                        f"挂孔直径 {spec.board.hole_diameter_mm:.2f} mm 偏极端，"
                        "推荐 2.5–4.0 mm。"
                    ),
                    auto_fixable=True,
                    fix_hint="将挂孔直径设为 3.0 mm。",
                )
            )

    passed = all(c.severity != CheckSeverity.ERROR for c in checks)
    return PreflightReport(passed=passed, checks=checks)


def auto_fix_spec(spec: DesignSpec) -> tuple[DesignSpec, PreflightReport]:
    """Deterministically repair auto-fixable violations and re-run preflight."""
    fixed = spec.model_copy(deep=True)
    preset = get_preset(fixed.preset_id)
    applied: list[str] = []

    if fixed.board.free_coupon_mode:
        max_dim = max(fixed.board.width_mm, fixed.board.height_mm)
        if max_dim > FREE_COUPON_MAX_MM:
            scale = FREE_COUPON_MAX_MM / max_dim
            old_w, old_h = fixed.board.width_mm, fixed.board.height_mm
            fixed.board.width_mm = round(old_w * scale, 2)
            fixed.board.height_mm = round(old_h * scale, 2)
            applied.append(
                f"COUPON_SIZE: 等比缩放板框 {old_w:.2f}×{old_h:.2f}mm -> "
                f"{fixed.board.width_mm:.2f}×{fixed.board.height_mm:.2f}mm"
            )

    if fixed.board.layers != preset.copper_layers:
        old_l = fixed.board.layers
        fixed.board.layers = preset.copper_layers
        applied.append(f"COUPON_LAYERS: 层数 {old_l} -> {fixed.board.layers}")

    min_req = max(preset.min_copper_feature_mm, preset.min_silk_feature_mm)
    if fixed.min_feature_mm < min_req:
        old_m = fixed.min_feature_mm
        fixed.min_feature_mm = min_req
        applied.append(f"DFM_MIN_FEATURE: 最小特征宽度 {old_m:.2f}mm -> {min_req:.2f}mm")

    max_radius = min(fixed.board.width_mm, fixed.board.height_mm) / 4.0
    if fixed.board.corner_radius_mm > max_radius:
        old_r = fixed.board.corner_radius_mm
        fixed.board.corner_radius_mm = round(min(2.0, max_radius), 2)
        applied.append(
            f"GEOM_CORNER_RADIUS: 圆角半径 {old_r:.2f}mm -> {fixed.board.corner_radius_mm:.2f}mm"
        )

    if fixed.back_image is not None and not fixed.mirror_back_once:
        fixed.mirror_back_once = True
        applied.append("DFM_BACK_MIRROR: 已强制启用底面单次生产镜像")

    report = evaluate_preflight(fixed)
    report.applied_fixes = applied
    return fixed, report
