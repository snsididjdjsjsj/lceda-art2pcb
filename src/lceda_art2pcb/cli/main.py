"""Typer + Rich command-line entrypoint for LCEDA-Art2PCB."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from lceda_art2pcb import __version__
from lceda_art2pcb.bridge.cli_runner import LcedaCliError, LcedaCliRunner
from lceda_art2pcb.bridge.project_builder import open_project_in_lceda
from lceda_art2pcb.bridge.smoke import run_headless_smoke_test
from lceda_art2pcb.domain.models import BoardConfig, BoardShape, CraftPresetId, DesignSpec
from lceda_art2pcb.domain.presets import get_preset, list_presets
from lceda_art2pcb.mcp import run_mcp_stdio
from lceda_art2pcb.orchestrator import (
    FullBuildResult,
    run_build_pipeline,
    run_modify_pipeline,
    run_verify_project,
)
from lceda_art2pcb.pipeline import (
    analyze_image_complexity,
    audit_artwork_quality,
    prepare_artwork,
    render_physical_preview,
    split_craft_layers,
    vectorize_artwork,
)
from lceda_art2pcb.rules.coupon_rules import auto_fix_spec, evaluate_preflight
from lceda_art2pcb.stylize import build_pcb_stylize_prompt, get_stylizer_provider

app = typer.Typer(
    name="art2pcb",
    help="LCEDA-Art2PCB: 面向零基础用户的嘉立创EDA原生电路板艺术画 CLI 工具。",
    no_args_is_help=True,
)
console = Console()


@app.command()
def version() -> None:
    """Print LCEDA-Art2PCB version."""
    console.print(f"lceda-art2pcb {__version__}")


@app.command()
def doctor(
    lceda_bin: Annotated[
        Path | None, typer.Option("--lceda-bin", help="手动指定 lceda-pro.exe 路径")
    ] = None,
    json_output: Annotated[
        bool, typer.Option("--json", help="以 JSON 格式输出结果")
    ] = False,
) -> None:
    """检查本机嘉立创EDA专业版 CLI 与桥接状态。"""
    try:
        runner = LcedaCliRunner(executable=lceda_bin)
        ver = runner.version()
        doc = runner.doctor()
    except LcedaCliError as exc:
        if json_output:
            console.print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        else:
            console.print(f"[red]检测失败：[/red]{exc}")
        raise typer.Exit(code=1) from exc

    payload = {
        "ok": doc.ok,
        "executable": str(runner.executable),
        "client_version": ver,
        "bridge": doc.value,
        "duration_ms": doc.duration_ms,
    }
    if json_output:
        console.print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    table = Table(title="LCEDA-Pro 环境自检 (doctor)")
    table.add_column("项目", style="cyan")
    table.add_column("状态 / 值", style="green")
    table.add_row("客户端路径", str(runner.executable))
    table.add_row("客户端版本", ver)
    table.add_row("CLI 响应", "OK" if doc.ok else "FAILED")
    if isinstance(doc.value, dict):
        table.add_row("Bridge Endpoint", str(doc.value.get("endpoint", "-")))
        table.add_row("当前已有运行实例", str(doc.value.get("connected", False)))
    console.print(table)


@app.command()
def presets() -> None:
    """列出所有内置 PCB 艺术画工艺预设与适用优惠券。"""
    table = Table(title="内置电路板艺术画工艺预设")
    table.add_column("Preset ID", style="cyan")
    table.add_column("工艺名称", style="bold")
    table.add_column("阻焊 / 丝印 / 表面处理")
    table.add_column("推荐优惠券", style="green")
    table.add_column("阶段")
    for p in list_presets():
        table.add_row(
            p.id.value,
            p.name_zh,
            f"{p.solder_mask_color} / {p.silkscreen_color} / {p.surface_finish}",
            "、".join(p.recommended_coupons),
            p.phase,
        )
    console.print(table)


@app.command()
def preflight(
    project_name: Annotated[str, typer.Option("--name", help="工程名称")] = "ArtPCB_Demo",
    preset: Annotated[
        CraftPresetId, typer.Option("--preset", help="工艺预设 ID")
    ] = CraftPresetId.BLACK_GOLD_ENIG,
    width_mm: Annotated[float, typer.Option("--width", help="板宽 (mm)")] = 90.0,
    height_mm: Annotated[float, typer.Option("--height", help="板高 (mm)")] = 55.0,
    corner_radius_mm: Annotated[float, typer.Option("--radius", help="圆角半径 (mm)")] = 1.5,
    thickness_mm: Annotated[
        float | None, typer.Option("--thickness", help="板厚 (mm)，默认按预设推荐值")
    ] = None,
    min_feature_mm: Annotated[
        float, typer.Option("--min-feature", help="最小特征宽度 (mm)")
    ] = 0.18,
    shape: Annotated[
        BoardShape, typer.Option("--shape", help="板框形态")
    ] = BoardShape.ROUNDED_RECT,
    free_coupon: Annotated[
        bool, typer.Option("--free-coupon/--no-free-coupon", help="启用免费券红线校验")
    ] = True,
    auto_fix: Annotated[
        bool, typer.Option("--auto-fix", help="若预检失败，自动求解修复并复检")
    ] = False,
    json_output: Annotated[bool, typer.Option("--json", help="以 JSON 格式输出")] = False,
) -> None:
    """运行嘉立创免费券与 DFM 预检门禁（可选自动修复）。"""
    spec = DesignSpec(
        project_name=project_name,
        preset_id=preset,
        board=BoardConfig(
            width_mm=width_mm,
            height_mm=height_mm,
            corner_radius_mm=corner_radius_mm,
            shape=shape,
            free_coupon_mode=free_coupon,
        ),
        min_feature_mm=min_feature_mm,
    )

    if auto_fix:
        spec, report = auto_fix_spec(spec)
    else:
        report = evaluate_preflight(spec)

    if json_output:
        console.print(
            json.dumps(
                {"spec": spec.model_dump(mode="json"), "report": report.model_dump(mode="json")},
                ensure_ascii=False,
                indent=2,
            )
        )
        if not report.passed:
            raise typer.Exit(code=2)
        return

    table = Table(title=f"Preflight 预检报告 — {spec.project_name}")
    table.add_column("规则项", style="cyan")
    table.add_column("状态")
    table.add_column("详情")
    for item in report.checks:
        color = {"pass": "green", "warn": "yellow", "error": "red"}[item.severity.value]
        table.add_row(item.title, f"[{color}]{item.severity.value.upper()}[/{color}]", item.message)
    console.print(table)

    if report.applied_fixes:
        console.print("[bold cyan]已应用的自动修复：[/bold cyan]")
        for fix in report.applied_fixes:
            console.print(f"  • {fix}")

    if not report.passed:
        console.print("[red]预检未通过（可加 --auto-fix 自动修复可自愈项）。[/red]")
        raise typer.Exit(code=2)
    console.print("[green]预检通过 (PASS)！[/green]")


@app.command("smoke-test")
def smoke_test(
    lceda_bin: Annotated[
        Path | None, typer.Option("--lceda-bin", help="手动指定 lceda-pro.exe 路径")
    ] = None,
    project_name: Annotated[
        str, typer.Option("--name", help="测试工程名")
    ] = "Art2PCB_Phase0_Smoke",
) -> None:
    """运行 Phase 0 真机 --headless 建工程、图元绘制、格式校验与 DRC 冒烟测试。"""
    try:
        runner = LcedaCliRunner(executable=lceda_bin)
        res = run_headless_smoke_test(runner, project_name=project_name)
    except LcedaCliError as exc:
        console.print(f"[red]冒烟测试失败：[/red]{exc}")
        raise typer.Exit(code=1) from exc

    console.print(json.dumps(res, ensure_ascii=False, indent=2))
    if res.get("overall") != "PASS":
        raise typer.Exit(code=1)


@app.command("stylize")
def stylize(
    image: Annotated[
        Path | None, typer.Option("--image", help="待风格化的原始输入图片路径（文生图模式可省略）")
    ] = None,
    out_image: Annotated[Path, typer.Option("--out", help="目标风格化输出路径")] = Path(
        "work/stylized/01_stylized.png"
    ),
    preset: Annotated[
        CraftPresetId, typer.Option("--preset", help="目标 PCB 工艺预设")
    ] = CraftPresetId.BLACK_GOLD_ENIG,
    provider: Annotated[
        str, typer.Option("--provider", help="风格化后端 (host_agent / gemini / comfyui)")
    ] = "host_agent",
    mode: Annotated[
        str, typer.Option("--mode", help="生图模式 (edit 图生图 / generate 文生图)")
    ] = "edit",
    syntax: Annotated[
        str, typer.Option("--syntax", help="提示词语法 (natural / novelai_v5)")
    ] = "natural",
    subject: Annotated[
        str | None, typer.Option("--subject", help="文生图模式下的二次元角色/主题描述")
    ] = None,
    width_mm: Annotated[float, typer.Option("--width", help="板宽 (mm)")] = 100.0,
    height_mm: Annotated[float, typer.Option("--height", help="板高 (mm)")] = 56.0,
    side: Annotated[str, typer.Option("--side", help="板面 (front / back)")] = "front",
    extra: Annotated[str | None, typer.Option("--extra", help="额外画面要求")] = None,
) -> None:
    """编译 PCB 专用 AI 绘画提示词（支持 NovelAI V5 语法 / Nano Banana / 文生图 / 图生图）。"""
    effective_mode = "generate" if (mode == "generate" or image is None) else "edit"
    brief = build_pcb_stylize_prompt(
        preset,
        board_width_mm=width_mm,
        board_height_mm=height_mm,
        side=side,
        mode=effective_mode,  # type: ignore[arg-type]
        syntax="novelai_v5" if syntax == "novelai_v5" else "natural",
        subject=subject,
        extra_instructions=extra,
    )
    backend = get_stylizer_provider(provider)
    res = backend.stylize(image, brief, out_image)
    console.print(
        json.dumps(
            {
                "provider": res.provider,
                "mode": brief.mode,
                "syntax": brief.syntax,
                "status": res.status,
                "output_image": str(res.output_image) if res.output_image else None,
                "prompt_file": str(res.prompt_file) if res.prompt_file else None,
                "message": res.message,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if res.status == "failed":
        raise typer.Exit(code=1)


@app.command("preview")
def preview(
    front: Annotated[Path, typer.Option("--front", help="正面输入图片路径 (PNG/JPG)")],
    out_dir: Annotated[Path, typer.Option("--out", help="预览与几何报告输出目录")] = Path(
        "work/preview"
    ),
    back: Annotated[Path | None, typer.Option("--back", help="背面输入图片路径（可选）")] = None,
    project_name: Annotated[str, typer.Option("--name", help="工程名称")] = "ArtPCB_Preview",
    preset: Annotated[
        CraftPresetId, typer.Option("--preset", help="工艺预设 ID")
    ] = CraftPresetId.BLACK_GOLD_ENIG,
    width_mm: Annotated[float, typer.Option("--width", help="板宽 (mm)")] = 90.0,
    height_mm: Annotated[float, typer.Option("--height", help="板高 (mm)")] = 55.0,
    corner_radius_mm: Annotated[float, typer.Option("--radius", help="圆角半径 (mm)")] = 1.5,
    thickness_mm: Annotated[
        float | None, typer.Option("--thickness", help="板厚 (mm)，默认按预设推荐值")
    ] = None,
    min_feature_mm: Annotated[
        float, typer.Option("--min-feature", help="最小特征宽度 (mm)")
    ] = 0.18,
    shape: Annotated[
        BoardShape, typer.Option("--shape", help="板框形态 (rounded_rect / contour)")
    ] = BoardShape.ROUNDED_RECT,
    lanyard_hole: Annotated[
        bool, typer.Option("--hole/--no-hole", help="是否自动在质心顶部打挂件孔")
    ] = False,
    hole_diameter_mm: Annotated[float, typer.Option("--hole-dia", help="挂孔直径 (mm)")] = 3.0,
    free_coupon: Annotated[
        bool, typer.Option("--free-coupon/--no-free-coupon", help="启用 100x100mm 免费券红线")
    ] = True,
    auto_fix: Annotated[
        bool, typer.Option("--auto-fix", help="预检超限时自动等比缩放与修正参数")
    ] = True,
) -> None:
    """运行离线分层、DFM 净化、原生矢量化并生成物理质感预览图。"""
    spec = DesignSpec(
        project_name=project_name,
        preset_id=preset,
        board=BoardConfig(
            width_mm=width_mm,
            height_mm=height_mm,
            corner_radius_mm=corner_radius_mm,
            shape=shape,
            free_coupon_mode=free_coupon,
            add_lanyard_hole=lanyard_hole,
            hole_diameter_mm=hole_diameter_mm,
        ),
        front_image=front,
        back_image=back,
        min_feature_mm=min_feature_mm,
    )

    if auto_fix:
        spec, preflight_report = auto_fix_spec(spec)
    else:
        preflight_report = evaluate_preflight(spec)

    if not preflight_report.passed:
        console.print("[red]预检未通过，已终止预览生成（可启用 --auto-fix）。[/red]")
        for item in preflight_report.checks:
            if item.severity.value == "error":
                console.print(f"  • [{item.code}] {item.message}")
        raise typer.Exit(code=2)

    front_art = prepare_artwork(front, spec.board)
    front_complexity = analyze_image_complexity(
        front_art.rgb, front_art.board_mask, spec.preset_id
    )
    front_masks = split_craft_layers(
        front_art, spec.preset_id, min_feature_mm=spec.min_feature_mm
    )

    back_art = None
    back_masks = None
    back_complexity = None
    if back is not None:
        back_art = prepare_artwork(back, spec.board)
        back_complexity = analyze_image_complexity(
            back_art.rgb, back_art.board_mask, spec.preset_id
        )
        back_masks = split_craft_layers(
            back_art, spec.preset_id, min_feature_mm=spec.min_feature_mm
        )

    geom = vectorize_artwork(
        front_art,
        front_masks,
        back_art=back_art,
        back_masks=back_masks,
        mirror_back_once=spec.mirror_back_once,
    )
    audit = audit_artwork_quality(front_art, front_masks, geom)
    back_audit = (
        audit_artwork_quality(back_art, back_masks, geom)
        if back_art is not None and back_masks is not None
        else None
    )
    previews = render_physical_preview(geom, spec.preset_id, out_dir)

    out_dir.mkdir(parents=True, exist_ok=True)
    summary_payload = {
        "spec": spec.model_dump(mode="json"),
        "preflight": preflight_report.model_dump(mode="json"),
        "cutout_backend": front_art.cutout_backend,
        "complexity_front": front_complexity.__dict__,
        "complexity_back": back_complexity.__dict__ if back_complexity is not None else None,
        "geometry": geom.summary(),
        "dfm_front": front_masks.dfm_stats.__dict__,
        "dfm_back": back_masks.dfm_stats.__dict__ if back_masks is not None else None,
        "quality_audit": audit.__dict__,
        "quality_audit_back": back_audit.__dict__ if back_audit is not None else None,
        "previews": {k: str(v.resolve()) for k, v in previews.items()},
    }
    summary_path = out_dir / "geometry_summary.json"
    summary_path.write_text(
        json.dumps(summary_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    table = Table(title=f"Art2PCB 工艺分层与物理预览完成 — {spec.project_name}")
    table.add_column("指标", style="cyan")
    table.add_column("值", style="green")
    g = geom.summary()
    table.add_row(
        "工艺预设 / 输入识别",
        f"{spec.preset_id.value} ({front_masks.dfm_stats.detected_input_style})",
    )
    table.add_row("最终尺寸", f"{g['width_mm']} × {g['height_mm']} mm")
    table.add_row("板框形态 / 抠图", f"{spec.board.shape.value} ({front_art.cutout_backend})")
    table.add_row(
        "材质比例 (黑/金/白)",
        f"{audit.black_ratio:.1%} / {audit.gold_ratio:.1%} / {audit.white_ratio:.1%}",
    )
    table.add_row(
        "正面物理自检",
        f"{'PASS' if audit.passed else 'FAIL'} | 评分 {audit.score}/100 | "
        f"边缘 {audit.edge_preservation:.1%} | 过细黑线 {audit.thin_black_ratio:.1%} | "
        f"碎斑 {audit.speckle_density_per_cm2:.1f}/cm²",
    )
    if back_audit is not None:
        table.add_row(
            "背面物理自检",
            f"{'PASS' if back_audit.passed else 'FAIL'} | 评分 {back_audit.score}/100 | "
            f"边缘 {back_audit.edge_preservation:.1%} | "
            f"过细黑线 {back_audit.thin_black_ratio:.1%} | "
            f"碎斑 {back_audit.speckle_density_per_cm2:.1f}/cm²",
        )
    table.add_row(
        "沉金开窗 / 丝印多边形",
        f"{g['front_solder_open_polys']} / {g['front_silk_polys']}"
        + (
            f"  (背: {g['back_solder_open_polys']} / {g['back_silk_polys']})"
            if back_audit is not None
            else ""
        ),
    )
    table.add_row("总顶点数", str(g["total_vertices"]))
    table.add_row("正面预览图", str(previews["front"].resolve()))
    if "back" in previews:
        table.add_row("背面预览图", str(previews["back"].resolve()))
    table.add_row("结构化报告", str(summary_path.resolve()))
    console.print(table)
    if front_complexity.recommend_ai_stylize:
        console.print(
            f"[bold yellow]智能工艺建议（正面）：[/bold yellow]"
            f"{front_complexity.recommended_action}"
        )
    if back_complexity is not None and back_complexity.recommend_ai_stylize:
        console.print(
            f"[bold yellow]智能工艺建议（背面）：[/bold yellow]"
            f"{back_complexity.recommended_action}"
        )
    for w_msg in audit.warnings:
        console.print(f"[yellow]质量提示（正面）：[/yellow]{w_msg}")
    for f_msg in audit.failures:
        console.print(f"[red]质量未达标（正面）：[/red]{f_msg}")
    if back_audit is not None:
        for w_msg in back_audit.warnings:
            console.print(f"[yellow]质量提示（背面）：[/yellow]{w_msg}")
        for f_msg in back_audit.failures:
            console.print(f"[red]质量未达标（背面）：[/red]{f_msg}")


def _print_build_summary(res: FullBuildResult, *, title_prefix: str) -> None:
    v = res.build_outputs.verification
    g = res.geometry.summary()
    table = Table(title=f"{title_prefix} — {res.spec.project_name}")
    table.add_column("项目", style="cyan")
    table.add_column("结果 / 路径", style="green")
    table.add_row(
        "综合验收状态",
        "[bold green]PASS[/bold green]" if v.overall == "PASS" else "[bold red]FAIL[/bold red]",
    )
    table.add_row("工艺预设", f"{res.spec.preset_id.value} ({res.complexity_front.input_kind})")
    table.add_row(
        "板框尺寸 / 形态",
        f"{g['width_mm']} × {g['height_mm']} mm ({res.spec.board.shape.value})",
    )
    table.add_row("静态格式校验", "PASS" if v.format_valid else "FAIL")
    table.add_row("独立重开可编辑", "PASS" if v.reopen_verified else "FAIL")
    table.add_row("原生 DRC 错误数", str(v.drc.error_count))
    table.add_row(
        "正面物理自检",
        f"{'PASS' if res.audit_front.passed else 'FAIL'} ({res.audit_front.score}/100, "
        f"过细线 {res.audit_front.thin_black_ratio:.1%}, "
        f"碎斑 {res.audit_front.speckle_density_per_cm2:.1f}/cm²)",
    )
    if res.audit_back is not None:
        table.add_row(
            "背面物理自检",
            f"{'PASS' if res.audit_back.passed else 'FAIL'} ({res.audit_back.score}/100, "
            f"过细线 {res.audit_back.thin_black_ratio:.1%}, "
            f"碎斑 {res.audit_back.speckle_density_per_cm2:.1f}/cm²)",
        )
    table.add_row("总贝塞尔顶点数", str(g["total_vertices"]))
    table.add_row("原生 .eprj3 工程", str(res.build_outputs.eprj3_path))
    table.add_row("可编辑交付 ZIP", str(res.build_outputs.zip_path))
    table.add_row("新手下单核对卡", str(res.build_outputs.order_card_path))
    table.add_row("结构化验收报告", str(res.build_outputs.report_path))
    console.print(table)
    if res.preflight.applied_fixes:
        console.print("[bold cyan]本次触发的自动修复（Auto-Fix）：[/bold cyan]")
        for fix in res.preflight.applied_fixes:
            console.print(f"  • {fix}")


@app.command("build")
def build(
    front: Annotated[Path, typer.Option("--front", help="正面输入图片路径 (PNG/JPG)")],
    out_dir: Annotated[Path, typer.Option("--out", help="工程与交付物输出目录")] = Path(
        "work/build_demo"
    ),
    back: Annotated[Path | None, typer.Option("--back", help="背面输入图片路径（可选）")] = None,
    project_name: Annotated[str, typer.Option("--name", help="工程名称")] = "ArtPCB_Project",
    preset: Annotated[
        CraftPresetId, typer.Option("--preset", help="工艺预设 ID")
    ] = CraftPresetId.BLACK_GOLD_ENIG,
    width_mm: Annotated[float, typer.Option("--width", help="板宽 (mm)")] = 90.0,
    height_mm: Annotated[float, typer.Option("--height", help="板高 (mm)")] = 55.0,
    corner_radius_mm: Annotated[float, typer.Option("--radius", help="圆角半径 (mm)")] = 1.5,
    thickness_mm: Annotated[
        float | None, typer.Option("--thickness", help="板厚 (mm)，默认按预设推荐值")
    ] = None,
    min_feature_mm: Annotated[
        float, typer.Option("--min-feature", help="最小特征宽度 (mm)")
    ] = 0.18,
    shape: Annotated[
        BoardShape, typer.Option("--shape", help="板框形态 (rounded_rect / contour)")
    ] = BoardShape.ROUNDED_RECT,
    lanyard_hole: Annotated[
        bool, typer.Option("--hole/--no-hole", help="是否自动在质心顶部打挂件孔")
    ] = False,
    hole_diameter_mm: Annotated[float, typer.Option("--hole-dia", help="挂孔直径 (mm)")] = 3.0,
    back_label: Annotated[str | None, typer.Option("--back-label", help="背面铭牌丝印文字")] = None,
    free_coupon: Annotated[
        bool, typer.Option("--free-coupon/--no-free-coupon", help="启用 100x100mm 免费券红线")
    ] = True,
    auto_fix: Annotated[
        bool, typer.Option("--auto-fix/--no-auto-fix", help="预检超限时自动等比缩放与修正参数")
    ] = True,
    lceda_bin: Annotated[
        Path | None, typer.Option("--lceda-bin", help="手动指定 lceda-pro.exe 路径")
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="以 JSON 格式输出结果")] = False,
) -> None:
    """端到端生成嘉立创EDA 原生 .eprj3 工程并跑通格式校验、独立重开 DRC=0 与下单核对卡。"""
    preset_cfg = get_preset(preset)
    spec = DesignSpec(
        project_name=project_name,
        preset_id=preset,
        board=BoardConfig(
            width_mm=width_mm,
            height_mm=height_mm,
            corner_radius_mm=corner_radius_mm,
            thickness_mm=(
                thickness_mm if thickness_mm is not None else preset_cfg.recommended_thickness_mm
            ),
            shape=shape,
            free_coupon_mode=free_coupon,
            add_lanyard_hole=lanyard_hole,
            hole_diameter_mm=hole_diameter_mm,
        ),
        front_image=front,
        back_image=back,
        min_feature_mm=min_feature_mm,
        back_label_text=back_label,
    )
    try:
        res = run_build_pipeline(spec, out_dir, lceda_bin=lceda_bin, auto_fix=auto_fix)
    except (ValueError, FileNotFoundError, LcedaCliError) as exc:
        if json_output:
            console.print(json.dumps({"overall": "FAIL", "error": str(exc)}, ensure_ascii=False))
        else:
            console.print(f"[red]工程构建失败：[/red]{exc}")
        raise typer.Exit(code=1) from exc

    if json_output:
        console.print(
            json.dumps(
                res.build_outputs.verification.model_dump(mode="json"),
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        _print_build_summary(res, title_prefix="Art2PCB 原生 .eprj3 构建完成")

    if res.build_outputs.verification.overall != "PASS":
        raise typer.Exit(code=1)


@app.command("modify")
def modify(
    work_dir: Annotated[
        Path, typer.Option("--work-dir", help="由 art2pcb build 生成的已有工程目录")
    ],
    width_mm: Annotated[float | None, typer.Option("--width", help="新板宽 (mm)")] = None,
    height_mm: Annotated[float | None, typer.Option("--height", help="新板高 (mm)")] = None,
    corner_radius_mm: Annotated[
        float | None, typer.Option("--radius", help="新圆角半径 (mm)")
    ] = None,
    preset: Annotated[CraftPresetId | None, typer.Option("--preset", help="新工艺预设")] = None,
    shape: Annotated[BoardShape | None, typer.Option("--shape", help="新板框形态")] = None,
    lanyard_hole: Annotated[
        bool | None, typer.Option("--hole/--no-hole", help="开启或关闭顶部挂孔")
    ] = None,
    hole_diameter_mm: Annotated[
        float | None, typer.Option("--hole-dia", help="新挂孔直径 (mm)")
    ] = None,
    back_label: Annotated[
        str | None, typer.Option("--back-label", help="新增/修改背面丝印铭牌文字")
    ] = None,
    front: Annotated[Path | None, typer.Option("--front", help="替换正面图片")] = None,
    back: Annotated[Path | None, typer.Option("--back", help="替换背面图片")] = None,
    min_feature_mm: Annotated[
        float | None, typer.Option("--min-feature", help="新最小特征宽度 (mm)")
    ] = None,
    lceda_bin: Annotated[
        Path | None, typer.Option("--lceda-bin", help="手动指定 lceda-pro.exe 路径")
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="以 JSON 格式输出结果")] = False,
) -> None:
    """在已有原生 .eprj3 工程上执行增量改版，保持原工程与免费券约束并重新跑通 DRC=0。"""
    try:
        res = run_modify_pipeline(
            work_dir,
            width_mm=width_mm,
            height_mm=height_mm,
            corner_radius_mm=corner_radius_mm,
            preset=preset,
            shape=shape,
            lanyard_hole=lanyard_hole,
            hole_diameter_mm=hole_diameter_mm,
            back_label_text=back_label,
            front_image=front,
            back_image=back,
            min_feature_mm=min_feature_mm,
            lceda_bin=lceda_bin,
        )
    except (ValueError, FileNotFoundError, LcedaCliError) as exc:
        if json_output:
            console.print(json.dumps({"overall": "FAIL", "error": str(exc)}, ensure_ascii=False))
        else:
            console.print(f"[red]增量改版失败：[/red]{exc}")
        raise typer.Exit(code=1) from exc

    if json_output:
        console.print(
            json.dumps(
                res.build_outputs.verification.model_dump(mode="json"),
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        _print_build_summary(res, title_prefix="Art2PCB 增量改版完成")

    if res.build_outputs.verification.overall != "PASS":
        raise typer.Exit(code=1)


@app.command("verify")
def verify(
    project: Annotated[
        Path, typer.Option("--project", help="待验收的 .eprj3 文件或其所在工程目录")
    ],
    lceda_bin: Annotated[
        Path | None, typer.Option("--lceda-bin", help="手动指定 lceda-pro.exe 路径")
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="以 JSON 格式输出结果")] = False,
) -> None:
    """对任意现有 .eprj3 工程执行静态 format validate 与独立 --headless 重开 DRC 验收。"""
    try:
        report = run_verify_project(project, lceda_bin=lceda_bin)
    except (FileNotFoundError, LcedaCliError) as exc:
        if json_output:
            console.print(json.dumps({"overall": "FAIL", "error": str(exc)}, ensure_ascii=False))
        else:
            console.print(f"[red]工程验收失败：[/red]{exc}")
        raise typer.Exit(code=1) from exc

    if json_output:
        console.print(json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2))
    else:
        table = Table(title="Art2PCB 原生工程独立验收 (verify)")
        table.add_column("项目", style="cyan")
        table.add_column("结果", style="green")
        table.add_row("综合状态", report.overall)
        table.add_row("工程路径", report.project_path)
        table.add_row("格式校验", "PASS" if report.format_valid else "FAIL")
        table.add_row("独立重开可编辑", "PASS" if report.reopen_verified else "FAIL")
        table.add_row("原生 DRC 错误数", str(report.drc.error_count))
        console.print(table)

    if report.overall != "PASS":
        raise typer.Exit(code=1)


@app.command("open")
def open_lceda(
    project: Annotated[
        Path, typer.Option("--project", help="要打开的 .eprj3 文件或其工程目录")
    ],
    screenshot: Annotated[
        Path | None, typer.Option("--screenshot", help="可选：保存实机画布 2D 渲染截图 PNG 路径")
    ] = None,
    lceda_bin: Annotated[
        Path | None, typer.Option("--lceda-bin", help="手动指定 lceda-pro.exe 路径")
    ] = None,
) -> None:
    """在桌面可视化打开嘉立创EDA专业版并载入目标 .eprj3（自动缩放到全板）。"""
    try:
        runner = LcedaCliRunner(executable=lceda_bin)
        res = open_project_in_lceda(runner, project, capture_screenshot_path=screenshot)
    except (FileNotFoundError, LcedaCliError) as exc:
        console.print(f"[red]打开工程失败：[/red]{exc}")
        raise typer.Exit(code=1) from exc
    console.print(json.dumps(res, ensure_ascii=False, indent=2))


@app.command("mcp")
def mcp_server() -> None:
    """启动标准 FastMCP stdio 服务，供 DSH / Antigravity / Claude / Cursor 等宿主挂载。"""
    run_mcp_stdio()


@app.command("web")
def web_studio(
    host: Annotated[str, typer.Option("--host", help="监听主机地址")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", help="监听端口")] = 8765,
) -> None:
    """启动 LCEDA-Art2PCB Studio 本地 Web 工作台服务。"""
    import uvicorn

    console.print(
        f"[bold yellow]LCEDA-Art2PCB Studio[/bold yellow] 正在启动 -> "
        f"[cyan]http://{host}:{port}[/cyan]"
    )
    uvicorn.run("lceda_art2pcb.web.app:app", host=host, port=port, log_level="info")


if __name__ == "__main__":
    app()
