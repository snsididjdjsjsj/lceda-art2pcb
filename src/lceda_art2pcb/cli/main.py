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
from lceda_art2pcb.bridge.smoke import run_headless_smoke_test
from lceda_art2pcb.domain.models import BoardConfig, BoardShape, CraftPresetId, DesignSpec
from lceda_art2pcb.domain.presets import list_presets
from lceda_art2pcb.rules.coupon_rules import auto_fix_spec, evaluate_preflight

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


if __name__ == "__main__":
    app()
