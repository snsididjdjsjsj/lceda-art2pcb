"""Standard FastMCP Server for LCEDA-Art2PCB (DSH / Antigravity / Claude / Cursor / Trae).

Exposes deterministic, schema-validated tools over MCP stdio transport:
- lceda_doctor: verify JLCEDA Pro V4 CLI & bridge status
- list_craft_presets: inspect supported PCB artwork craft presets & coupon hints
- preflight_check: run JLC free-coupon (<=100x100mm) & DFM rules with optional auto-fix
- stylize_artwork: generate PCB-DFM-aware 3-tone woodcut stylization brief or invoke backend
- preview_artwork: offline layer split, complexity diagnosis, 4K preview & DFM quality audit
- build_pcb_project: end-to-end native `.eprj3` build + format validate + reopen DRC=0 + ZIP
- modify_pcb_project: incremental revision on an existing `.eprj3` preserving locked constraints
- verify_pcb_project: standalone format validate + closed-outline gate + independent reopen DRC
- open_in_lceda: launch desktop JLCEDA Pro window on `.eprj3` & capture live 2D canvas PNG
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

try:
    from mcp.server.mcpserver import MCPServer as _McpServerCls
except ImportError:  # pragma: no cover - compatibility with mcp<2
    from mcp.server.fastmcp import FastMCP as _McpServerCls

from lceda_art2pcb.bridge.cli_runner import LcedaCliError, LcedaCliRunner
from lceda_art2pcb.bridge.project_builder import open_project_in_lceda
from lceda_art2pcb.domain.models import BoardConfig, BoardShape, CraftPresetId, DesignSpec
from lceda_art2pcb.domain.presets import get_preset, list_presets
from lceda_art2pcb.orchestrator import (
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
from lceda_art2pcb.workflow import (
    WorkflowGraph,
    build_flagship_templates,
    compile_nl_workflow_edit,
    execute_workflow_graph,
    get_node_catalog,
)


def _to_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def create_mcp_server() -> _McpServerCls:
    """Create and configure the LCEDA-Art2PCB MCP server instance (mcp v2 & v1 compatible)."""
    mcp = _McpServerCls(
        name="lceda-art2pcb",
        instructions=(
            "面向零基础用户的嘉立创EDA专业版原生电路板艺术画自动化设计与校验工具。"
            "标准流程：lceda_doctor -> preflight_check -> (繁碎图先 stylize_artwork) -> "
            "preview_artwork -> build_pcb_project -> 可选 open_in_lceda / modify_pcb_project。"
        ),
    )

    @mcp.tool()
    def lceda_doctor(lceda_bin: str | None = None) -> str:
        """检查本机嘉立创EDA专业版 V4 CLI 可执行文件、版本号与桥接状态。"""
        try:
            runner = LcedaCliRunner(executable=Path(lceda_bin) if lceda_bin else None)
            ver = runner.version()
            doc = runner.doctor()
            return _to_json(
                {
                    "ok": doc.ok,
                    "executable": str(runner.executable),
                    "client_version": ver,
                    "bridge": doc.value,
                    "duration_ms": doc.duration_ms,
                }
            )
        except LcedaCliError as exc:
            return _to_json({"ok": False, "error": str(exc)})

    @mcp.tool()
    def list_craft_presets() -> str:
        """列出所有内置 PCB 艺术画工艺预设、油墨/表面处理配置与适用嘉立创优惠券。"""
        return _to_json([p.model_dump(mode="json") for p in list_presets()])

    @mcp.tool()
    def preflight_check(
        project_name: str = "ArtPCB_Project",
        preset: str = "black_gold_enig",
        width_mm: float = 90.0,
        height_mm: float = 55.0,
        corner_radius_mm: float = 1.5,
        min_feature_mm: float = 0.18,
        shape: str = "rounded_rect",
        free_coupon: bool = True,
        auto_fix: bool = True,
        add_lanyard_hole: bool = False,
        hole_diameter_mm: float = 3.0,
    ) -> str:
        """执行嘉立创 100x100mm 免费券红线与 DFM 预检，支持自动等比缩放与参数修复。"""
        preset_id = CraftPresetId(preset)
        preset_cfg = get_preset(preset_id)
        spec = DesignSpec(
            project_name=project_name,
            preset_id=preset_id,
            board=BoardConfig(
                width_mm=width_mm,
                height_mm=height_mm,
                corner_radius_mm=corner_radius_mm,
                thickness_mm=preset_cfg.recommended_thickness_mm,
                shape=BoardShape(shape),
                free_coupon_mode=free_coupon,
                add_lanyard_hole=add_lanyard_hole,
                hole_diameter_mm=hole_diameter_mm,
            ),
            min_feature_mm=min_feature_mm,
        )
        if auto_fix:
            spec, report = auto_fix_spec(spec)
        else:
            report = evaluate_preflight(spec)
        return _to_json(
            {"spec": spec.model_dump(mode="json"), "report": report.model_dump(mode="json")}
        )

    @mcp.tool()
    def stylize_artwork(
        output_image_path: str,
        image_path: str | None = None,
        preset: str = "black_gold_enig",
        provider: str = "host_agent",
        mode: str = "edit",
        syntax: str = "natural",
        subject: str | None = None,
        width_mm: float = 100.0,
        height_mm: float = 56.0,
        side: str = "front",
        extra_instructions: str | None = None,
    ) -> str:
        """编译 PCB 专用二次元文生图/图生图提示词（支持 NovelAI V5 与 Nano Banana/Gemini）。"""
        effective_mode = "generate" if (mode == "generate" or not image_path) else "edit"
        brief = build_pcb_stylize_prompt(
            CraftPresetId(preset),
            board_width_mm=width_mm,
            board_height_mm=height_mm,
            side=side,
            mode=effective_mode,  # type: ignore[arg-type]
            syntax="novelai_v5" if syntax == "novelai_v5" else "natural",
            subject=subject,
            extra_instructions=extra_instructions,
        )
        res = get_stylizer_provider(provider).stylize(
            Path(image_path) if image_path else None, brief, Path(output_image_path)
        )
        return _to_json(
            {
                "provider": res.provider,
                "mode": brief.mode,
                "syntax": brief.syntax,
                "status": res.status,
                "output_image": str(res.output_image) if res.output_image else None,
                "prompt_file": str(res.prompt_file) if res.prompt_file else None,
                "message": res.message,
                "prompt": brief.prompt,
                "character_prompt": brief.character_prompt,
                "undesired_content": brief.undesired_content,
            }
        )

    @mcp.tool()
    def preview_artwork(
        front_image: str,
        output_dir: str = "work/mcp_preview",
        back_image: str | None = None,
        preset: str = "black_gold_enig",
        width_mm: float = 90.0,
        height_mm: float = 55.0,
        shape: str = "rounded_rect",
        corner_radius_mm: float = 1.5,
        add_lanyard_hole: bool = False,
        hole_diameter_mm: float = 3.0,
        free_coupon: bool = True,
        auto_fix: bool = True,
    ) -> str:
        """离线执行繁碎度诊断、工艺分层、Rust vtracer 贝塞尔矢量化、4K 物理预览与 DFM 自检。"""
        preset_id = CraftPresetId(preset)
        preset_cfg = get_preset(preset_id)
        spec = DesignSpec(
            project_name="MCP_Preview",
            preset_id=preset_id,
            board=BoardConfig(
                width_mm=width_mm,
                height_mm=height_mm,
                shape=BoardShape(shape),
                corner_radius_mm=corner_radius_mm,
                thickness_mm=preset_cfg.recommended_thickness_mm,
                free_coupon_mode=free_coupon,
                add_lanyard_hole=add_lanyard_hole,
                hole_diameter_mm=hole_diameter_mm,
            ),
            front_image=Path(front_image),
            back_image=Path(back_image) if back_image else None,
        )
        if auto_fix:
            spec, pf = auto_fix_spec(spec)
        else:
            pf = evaluate_preflight(spec)
        if not pf.passed:
            return _to_json({"ok": False, "preflight": pf.model_dump(mode="json")})

        front_art = prepare_artwork(spec.front_image, spec.board)
        comp_f = analyze_image_complexity(front_art.rgb, front_art.board_mask, spec.preset_id)
        masks_f = split_craft_layers(front_art, spec.preset_id, min_feature_mm=spec.min_feature_mm)

        back_art = None
        masks_b = None
        comp_b = None
        if spec.back_image is not None:
            back_art = prepare_artwork(spec.back_image, spec.board)
            comp_b = analyze_image_complexity(back_art.rgb, back_art.board_mask, spec.preset_id)
            masks_b = split_craft_layers(
                back_art, spec.preset_id, min_feature_mm=spec.min_feature_mm
            )

        geom = vectorize_artwork(
            front_art, masks_f, back_art=back_art, back_masks=masks_b, mirror_back_once=True
        )
        audit_f = audit_artwork_quality(front_art, masks_f, geom)
        audit_b = (
            audit_artwork_quality(back_art, masks_b, geom)
            if back_art is not None and masks_b is not None
            else None
        )
        previews = render_physical_preview(geom, spec.preset_id, Path(output_dir))

        return _to_json(
            {
                "ok": True,
                "preflight": pf.model_dump(mode="json"),
                "complexity_front": comp_f.__dict__,
                "complexity_back": comp_b.__dict__ if comp_b else None,
                "quality_audit_front": audit_f.__dict__,
                "quality_audit_back": audit_b.__dict__ if audit_b else None,
                "geometry": geom.summary(),
                "previews": {k: str(v.resolve()) for k, v in previews.items()},
            }
        )

    @mcp.tool()
    def build_pcb_project(
        project_name: str,
        front_image: str,
        output_dir: str,
        back_image: str | None = None,
        preset: str = "black_gold_enig",
        width_mm: float = 90.0,
        height_mm: float = 55.0,
        shape: str = "rounded_rect",
        corner_radius_mm: float = 1.5,
        thickness_mm: float | None = None,
        add_lanyard_hole: bool = False,
        hole_diameter_mm: float = 3.0,
        back_label_text: str | None = None,
        free_coupon: bool = True,
        auto_fix: bool = True,
    ) -> str:
        """端到端生成嘉立创EDA 原生 .eprj3 工程，跑通格式校验、独立重开 DRC=0、ZIP 与核对卡。"""
        preset_id = CraftPresetId(preset)
        preset_cfg = get_preset(preset_id)
        spec = DesignSpec(
            project_name=project_name,
            preset_id=preset_id,
            board=BoardConfig(
                width_mm=width_mm,
                height_mm=height_mm,
                shape=BoardShape(shape),
                corner_radius_mm=corner_radius_mm,
                thickness_mm=(
                    thickness_mm
                    if thickness_mm is not None
                    else preset_cfg.recommended_thickness_mm
                ),
                free_coupon_mode=free_coupon,
                add_lanyard_hole=add_lanyard_hole,
                hole_diameter_mm=hole_diameter_mm,
            ),
            front_image=Path(front_image),
            back_image=Path(back_image) if back_image else None,
            back_label_text=back_label_text,
        )
        try:
            res = run_build_pipeline(spec, Path(output_dir), auto_fix=auto_fix)
            return _to_json(
                {
                    "verification": res.build_outputs.verification.model_dump(mode="json"),
                    "geometry": res.geometry.summary(),
                    "audit_front": res.audit_front.__dict__,
                    "audit_back": res.audit_back.__dict__ if res.audit_back else None,
                }
            )
        except Exception as exc:
            return _to_json({"overall": "FAIL", "error": str(exc)})

    @mcp.tool()
    def modify_pcb_project(
        work_dir: str,
        width_mm: float | None = None,
        height_mm: float | None = None,
        corner_radius_mm: float | None = None,
        preset: str | None = None,
        shape: str | None = None,
        add_lanyard_hole: bool | None = None,
        hole_diameter_mm: float | None = None,
        back_label_text: str | None = None,
        front_image: str | None = None,
        back_image: str | None = None,
    ) -> str:
        """在已有原生 .eprj3 工程目录上执行增量改版（保留免费券与镜像约束并复验 DRC=0）。"""
        try:
            res = run_modify_pipeline(
                Path(work_dir),
                width_mm=width_mm,
                height_mm=height_mm,
                corner_radius_mm=corner_radius_mm,
                preset=CraftPresetId(preset) if preset else None,
                shape=BoardShape(shape) if shape else None,
                lanyard_hole=add_lanyard_hole,
                hole_diameter_mm=hole_diameter_mm,
                back_label_text=back_label_text,
                front_image=Path(front_image) if front_image else None,
                back_image=Path(back_image) if back_image else None,
            )
            return _to_json(
                {
                    "verification": res.build_outputs.verification.model_dump(mode="json"),
                    "geometry": res.geometry.summary(),
                }
            )
        except Exception as exc:
            return _to_json({"overall": "FAIL", "error": str(exc)})

    @mcp.tool()
    def verify_pcb_project(project_path: str) -> str:
        """对任意现有 .eprj3 工程运行静态格式校验、板框闭合门禁与独立 --headless 重开 DRC。"""
        try:
            report = run_verify_project(Path(project_path))
            return _to_json(report.model_dump(mode="json"))
        except Exception as exc:
            return _to_json({"overall": "FAIL", "error": str(exc)})

    @mcp.tool()
    def list_workflow_templates() -> str:
        """列出 LCEDA-Art2PCB 可执行 DAG 节点目录与 4 套内置旗舰工作流模板（含 NFC 硬件模块）。"""
        tpls = build_flagship_templates()
        return _to_json(
            {
                "nodes": get_node_catalog(),
                "templates": {k: v.model_dump(mode="json") for k, v in tpls.items()},
            }
        )

    @mcp.tool()
    def run_art2pcb_workflow(
        output_dir: str,
        template_id: str = "endfield_nfc_badge",
        front_image: str | None = None,
        back_image: str | None = None,
        graph_json: str | None = None,
        nl_instruction: str | None = None,
        build_eprj3: bool = False,
    ) -> str:
        """执行可执行 PCB 艺术与硬件 DAG 工作流。

        支持自定义图、自然语言改图、NFC 线圈与 .eprj3 构建。
        """
        try:
            repo_root = Path(__file__).resolve().parents[3]
            if graph_json:
                graph = WorkflowGraph.model_validate_json(graph_json)
            else:
                tpls = build_flagship_templates(
                    front_path=front_image or "assets/demos/demo_endfield_vertical.jpg",
                    back_path=back_image,
                )
                graph = tpls.get(template_id) or tpls["dual_enig_eyes"]

            actions: list[str] = []
            if nl_instruction:
                graph, actions = compile_nl_workflow_edit(
                    nl_instruction,
                    graph,
                    front_path=front_image or "assets/demos/demo_endfield_vertical.jpg",
                    back_path=back_image,
                )

            out = Path(output_dir).resolve()
            res = execute_workflow_graph(
                graph,
                repo_root=repo_root,
                session_dir=out,
                session_url_prefix=str(out),
                ppmm=18.0 if build_eprj3 else 14.0,
                build_eprj3=build_eprj3,
            )
            return _to_json({"nl_actions": actions, **res})
        except Exception as exc:
            return _to_json({"ok": False, "error": str(exc)})

    @mcp.tool()
    def open_in_lceda(
        project_path: str,
        capture_screenshot_path: str | None = None,
    ) -> str:
        """在用户桌面可视化打开嘉立创EDA专业版载入目标 .eprj3 工程并缩放到全板（可选截屏）。"""
        try:
            runner = LcedaCliRunner()
            res = open_project_in_lceda(
                runner,
                Path(project_path),
                capture_screenshot_path=(
                    Path(capture_screenshot_path) if capture_screenshot_path else None
                ),
            )
            return _to_json({"ok": True, **res})
        except Exception as exc:
            return _to_json({"ok": False, "error": str(exc)})

    return mcp


def run_mcp_stdio() -> None:
    """Launch the LCEDA-Art2PCB MCP server over stdio transport."""
    server = create_mcp_server()
    server.run(transport="stdio")
