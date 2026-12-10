"""End-to-end build & incremental modify orchestrator shared by CLI, MCP, and WebUI."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lceda_art2pcb.bridge.cli_runner import LcedaCliRunner
from lceda_art2pcb.bridge.project_builder import (
    BuildOutputs,
    build_native_eprj3,
    verify_existing_eprj3,
)
from lceda_art2pcb.domain.models import (
    BoardShape,
    CraftPresetId,
    DesignSpec,
    PreflightReport,
    VerificationReport,
)
from lceda_art2pcb.pipeline import (
    InputComplexityReport,
    QualityAuditReport,
    analyze_image_complexity,
    audit_artwork_quality,
    prepare_artwork,
    render_physical_preview,
    split_craft_layers,
    vectorize_artwork,
)
from lceda_art2pcb.pipeline.vectorize import BoardVectorGeometry
from lceda_art2pcb.rules.coupon_rules import auto_fix_spec, evaluate_preflight


@dataclass
class FullBuildResult:
    """Complete structured output from an end-to-end build or incremental modify run."""

    spec: DesignSpec
    preflight: PreflightReport
    complexity_front: InputComplexityReport
    complexity_back: InputComplexityReport | None
    audit_front: QualityAuditReport
    audit_back: QualityAuditReport | None
    geometry: BoardVectorGeometry
    previews: dict[str, Path]
    build_outputs: BuildOutputs


def run_build_pipeline(
    spec: DesignSpec,
    output_dir: str | Path,
    *,
    runner: LcedaCliRunner | None = None,
    lceda_bin: Path | None = None,
    auto_fix: bool = True,
    existing_eprj3: Path | None = None,
    existing_pcb_uuid: str | None = None,
) -> FullBuildResult:
    """Run full Plan -> Process -> Preview -> Native .eprj3 -> Validate -> Reopen DRC=0 build."""
    if spec.front_image is None:
        raise ValueError("DesignSpec.front_image 不能为空。")

    if auto_fix:
        frozen_spec, preflight = auto_fix_spec(spec)
    else:
        frozen_spec = spec
        preflight = evaluate_preflight(frozen_spec)

    if not preflight.passed:
        errs = "; ".join(c.message for c in preflight.checks if c.severity.value == "error")
        raise ValueError(f"预检未通过（可启用 auto_fix 自动修复）：{errs}")

    out_path = Path(output_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)

    front_art = prepare_artwork(
        frozen_spec.front_image,
        frozen_spec.board,
        art_scale=frozen_spec.art_scale,
        art_offset_x=frozen_spec.art_offset_x,
        art_offset_y=frozen_spec.art_offset_y,
    )
    complexity_front = analyze_image_complexity(
        front_art.rgb, front_art.board_mask, frozen_spec.preset_id
    )
    import cv2

    def _read_opt_mask(p: Path | None) -> Any:
        return cv2.imread(str(p), cv2.IMREAD_GRAYSCALE) if p and p.exists() else None

    front_masks = split_craft_layers(
        front_art,
        frozen_spec.preset_id,
        min_feature_mm=frozen_spec.min_feature_mm,
        gold_strategy=frozen_spec.gold_strategy,
        gold_target_rgb=frozen_spec.gold_target_rgb,
        gold_tolerance=frozen_spec.gold_tolerance,
        gold_add_mask=_read_opt_mask(frozen_spec.gold_add_mask_path),
        gold_erase_mask=_read_opt_mask(frozen_spec.gold_erase_mask_path),
        black_add_mask=_read_opt_mask(frozen_spec.black_add_mask_path),
        white_add_mask=_read_opt_mask(frozen_spec.white_add_mask_path),
        palette_k=frozen_spec.palette_k,
        palette_map=frozen_spec.palette_map,
        tone_thresholds=frozen_spec.tone_thresholds,
        preserve_lineart=frozen_spec.preserve_lineart,
        shadow_depth=frozen_spec.shadow_depth,
        line_weight=frozen_spec.line_weight,
        invert_bw=frozen_spec.invert_bw,
        text_overlays=frozen_spec.text_overlays,
    )

    back_art = None
    back_masks = None
    complexity_back = None
    if frozen_spec.back_image is not None:
        back_art = prepare_artwork(
            frozen_spec.back_image,
            frozen_spec.board,
            art_scale=frozen_spec.back_art_scale,
            art_offset_x=frozen_spec.back_art_offset_x,
            art_offset_y=frozen_spec.back_art_offset_y,
        )
        complexity_back = analyze_image_complexity(
            back_art.rgb, back_art.board_mask, frozen_spec.preset_id
        )
        back_masks = split_craft_layers(
            back_art,
            frozen_spec.preset_id,
            min_feature_mm=frozen_spec.min_feature_mm,
            gold_strategy=frozen_spec.back_gold_strategy,
            gold_target_rgb=frozen_spec.back_gold_target_rgb,
            gold_tolerance=frozen_spec.back_gold_tolerance,
            gold_add_mask=_read_opt_mask(frozen_spec.back_gold_add_mask_path),
            gold_erase_mask=_read_opt_mask(frozen_spec.back_gold_erase_mask_path),
            black_add_mask=_read_opt_mask(frozen_spec.back_black_add_mask_path),
            white_add_mask=_read_opt_mask(frozen_spec.back_white_add_mask_path),
            palette_k=frozen_spec.back_palette_k,
            palette_map=frozen_spec.back_palette_map,
            tone_thresholds=frozen_spec.back_tone_thresholds,
            preserve_lineart=frozen_spec.back_preserve_lineart,
            shadow_depth=frozen_spec.back_shadow_depth,
            line_weight=frozen_spec.back_line_weight,
            invert_bw=frozen_spec.back_invert_bw,
            text_overlays=frozen_spec.back_text_overlays,
        )

    geom = vectorize_artwork(
        front_art,
        front_masks,
        back_art=back_art,
        back_masks=back_masks,
        mirror_back_once=frozen_spec.mirror_back_once,
    )
    audit_front = audit_artwork_quality(front_art, front_masks, geom)
    audit_back = (
        audit_artwork_quality(back_art, back_masks, geom)
        if back_art is not None and back_masks is not None
        else None
    )
    previews = render_physical_preview(geom, frozen_spec.preset_id, out_path)

    cli_runner = runner or LcedaCliRunner(executable=lceda_bin)
    build_outputs = build_native_eprj3(
        cli_runner,
        frozen_spec,
        geom,
        preflight,
        out_path,
        preview_paths=previews,
        existing_eprj3=existing_eprj3,
        existing_pcb_uuid=existing_pcb_uuid,
    )

    return FullBuildResult(
        spec=frozen_spec,
        preflight=preflight,
        complexity_front=complexity_front,
        complexity_back=complexity_back,
        audit_front=audit_front,
        audit_back=audit_back,
        geometry=geom,
        previews=previews,
        build_outputs=build_outputs,
    )


def run_modify_pipeline(
    project_work_dir: str | Path,
    *,
    width_mm: float | None = None,
    height_mm: float | None = None,
    corner_radius_mm: float | None = None,
    preset: CraftPresetId | None = None,
    shape: BoardShape | None = None,
    lanyard_hole: bool | None = None,
    hole_diameter_mm: float | None = None,
    back_label_text: str | None = None,
    front_image: Path | None = None,
    back_image: Path | None = None,
    min_feature_mm: float | None = None,
    runner: LcedaCliRunner | None = None,
    lceda_bin: Path | None = None,
    auto_fix: bool = True,
) -> FullBuildResult:
    """Incrementally revise an existing `.eprj3` project while preserving locked constraints."""
    work_dir = Path(project_work_dir).resolve()
    spec_file = work_dir / "design_spec.json"
    if not spec_file.is_file():
        raise FileNotFoundError(
            f"未在 {work_dir} 找到 design_spec.json，请指定由 `art2pcb build` 生成的工程目录。"
        )

    raw: dict[str, Any] = json.loads(spec_file.read_text(encoding="utf-8"))
    spec = DesignSpec.model_validate(raw["spec"])
    proj_meta = raw.get("project") or {}
    existing_eprj3 = Path(proj_meta["eprj3_path"]) if proj_meta.get("eprj3_path") else None
    existing_pcb_uuid = proj_meta.get("pcb_uuid")

    # Apply deltas while preserving locked constraints (free_coupon_mode, mirror_back_once)
    if width_mm is not None:
        spec.board.width_mm = width_mm
    if height_mm is not None:
        spec.board.height_mm = height_mm
    if corner_radius_mm is not None:
        spec.board.corner_radius_mm = corner_radius_mm
    if preset is not None:
        spec.preset_id = preset
    if shape is not None:
        spec.board.shape = shape
    if lanyard_hole is not None:
        spec.board.add_lanyard_hole = lanyard_hole
    if hole_diameter_mm is not None:
        spec.board.hole_diameter_mm = hole_diameter_mm
    if back_label_text is not None:
        spec.back_label_text = back_label_text
    if front_image is not None:
        spec.front_image = front_image
    if back_image is not None:
        spec.back_image = back_image
    if min_feature_mm is not None:
        spec.min_feature_mm = min_feature_mm

    return run_build_pipeline(
        spec,
        work_dir,
        runner=runner,
        lceda_bin=lceda_bin,
        auto_fix=auto_fix,
        existing_eprj3=existing_eprj3,
        existing_pcb_uuid=existing_pcb_uuid,
    )


def run_verify_project(
    eprj3_path: str | Path,
    *,
    runner: LcedaCliRunner | None = None,
    lceda_bin: Path | None = None,
) -> VerificationReport:
    """Independently verify any `.eprj3` project via `format validate` + headless reopen DRC."""
    path = Path(eprj3_path).resolve()
    if path.is_dir():
        candidates = list(path.glob("*.eprj3")) or list(path.rglob("*.eprj3"))
        if not candidates:
            raise FileNotFoundError(f"目录 {path} 下未找到 .eprj3 工程文件。")
        path = candidates[0]
    if not path.is_file():
        raise FileNotFoundError(f"工程文件不存在：{path}")

    cli_runner = runner or LcedaCliRunner(executable=lceda_bin)
    return verify_existing_eprj3(cli_runner, path)
