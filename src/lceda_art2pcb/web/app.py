"""FastAPI backend powering LCEDA-Art2PCB Studio (local precision PCB art workbench)."""

from __future__ import annotations

import base64
import gc
import io
import json
import threading
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel

from lceda_art2pcb.bridge.cli_runner import LcedaCliRunner
from lceda_art2pcb.bridge.project_builder import open_project_in_lceda
from lceda_art2pcb.domain.models import (
    BoardConfig,
    BoardShape,
    CraftPresetId,
    DesignSpec,
    GoldStrategy,
    TextOverlayItem,
)
from lceda_art2pcb.domain.presets import get_preset, list_presets
from lceda_art2pcb.orchestrator import run_build_pipeline
from lceda_art2pcb.pipeline import (
    analyze_image_complexity,
    audit_artwork_quality,
    detect_grounded_focal_points,
    extract_dominant_palette,
    prepare_artwork,
    render_studio_layers,
    segment_object_by_points,
    split_craft_layers,
    vectorize_artwork,
)
from lceda_art2pcb.pipeline.preprocess import _rasterize_polygon
from lceda_art2pcb.plugins import get_plugin_registry_snapshot
from lceda_art2pcb.rules.coupon_rules import auto_fix_spec, evaluate_preflight
from lceda_art2pcb.stylize import (
    ComfyUINovelStudioProvider,
    build_pcb_stylize_prompt,
)
from lceda_art2pcb.workflow import (
    WorkflowGraph,
    build_flagship_templates,
    compile_nl_workflow_edit,
    execute_workflow_graph,
    get_node_catalog,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
WEB_SESSIONS_DIR = REPO_ROOT / "work" / "web_sessions"
WEB_DEMOS_DIR = REPO_ROOT / "web" / "public" / "demos"
WEB_DIST_DIR = REPO_ROOT / "web" / "dist"

# Serialize heavy preview/build pipelines so rapid UI clicks cannot spike RAM into OOM
_PIPELINE_LOCK = threading.Lock()


class PreflightRequest(BaseModel):
    preset_id: CraftPresetId = CraftPresetId.BLACK_GOLD_ENIG
    width_mm: float = 100.0
    height_mm: float = 56.0
    thickness_mm: float | None = None
    shape: BoardShape = BoardShape.ROUNDED_RECT
    corner_radius_mm: float = 2.0
    add_lanyard_hole: bool = False
    hole_diameter_mm: float = 3.2
    free_coupon_mode: bool = True
    min_feature_mm: float = 0.18
    auto_fix: bool = False


class StylizeRequest(BaseModel):
    preset_id: CraftPresetId = CraftPresetId.BLACK_GOLD_ENIG
    mode: str = "generate"
    syntax: str = "novelai_v5"
    subject: str | None = None
    width_mm: float = 100.0
    height_mm: float = 56.0
    side: str = "front"
    extra_instructions: str | None = None


class PreviewRequest(BaseModel):
    project_name: str = "ArtPCB_Studio"
    preset_id: CraftPresetId = CraftPresetId.BLACK_GOLD_ENIG
    front_path: str
    back_path: str | None = None
    width_mm: float = 100.0
    height_mm: float = 56.0
    thickness_mm: float | None = None
    shape: BoardShape = BoardShape.ROUNDED_RECT
    corner_radius_mm: float = 2.0
    add_lanyard_hole: bool = False
    hole_diameter_mm: float = 3.2
    free_coupon_mode: bool = True
    min_feature_mm: float = 0.18
    auto_fix: bool = True
    gold_strategy: GoldStrategy = GoldStrategy.AUTO_GOLD
    gold_target_rgb: list[int] | None = None
    gold_tolerance: float = 28.0
    gold_add_mask_b64: str | None = None
    gold_erase_mask_b64: str | None = None
    black_add_mask_b64: str | None = None
    white_add_mask_b64: str | None = None
    palette_k: int = 7
    palette_map: list[str] | None = None
    tone_thresholds: list[int] | None = None
    preserve_lineart: bool = True
    shadow_depth: int = 68
    line_weight: float = 1.0
    invert_bw: bool = False
    art_scale: float = 1.0
    art_offset_x: float = 0.0
    art_offset_y: float = 0.0
    text_overlays: list[TextOverlayItem] = []
    # Independent Back-side layer & gold controls (full dual-side parity!)
    back_gold_strategy: GoldStrategy | None = None
    back_gold_target_rgb: list[int] | None = None
    back_gold_tolerance: float = 28.0
    back_gold_add_mask_b64: str | None = None
    back_gold_erase_mask_b64: str | None = None
    back_black_add_mask_b64: str | None = None
    back_white_add_mask_b64: str | None = None
    back_palette_k: int = 7
    back_palette_map: list[str] | None = None
    back_tone_thresholds: list[int] | None = None
    back_preserve_lineart: bool = True
    back_shadow_depth: int = 68
    back_line_weight: float = 1.0
    back_invert_bw: bool = False
    back_art_scale: float = 1.0
    back_art_offset_x: float = 0.0
    back_art_offset_y: float = 0.0
    back_text_overlays: list[TextOverlayItem] = []


class PaletteRequest(BaseModel):
    front_path: str
    width_mm: float = 100.0
    height_mm: float = 56.0
    shape: BoardShape = BoardShape.ROUNDED_RECT
    corner_radius_mm: float = 2.0
    palette_k: int = 7
    art_scale: float = 1.0
    art_offset_x: float = 0.0
    art_offset_y: float = 0.0


class FocalDetectRequest(BaseModel):
    front_path: str
    width_mm: float = 100.0
    height_mm: float = 56.0
    shape: BoardShape = BoardShape.ROUNDED_RECT
    corner_radius_mm: float = 2.0
    art_scale: float = 1.0
    art_offset_x: float = 0.0
    art_offset_y: float = 0.0


class SegmentPoint(BaseModel):
    x: float
    y: float
    label: int = 1  # 1 = foreground include, 0 = background exclude


class SegmentPointRequest(BaseModel):
    front_path: str
    width_mm: float = 100.0
    height_mm: float = 56.0
    shape: BoardShape = BoardShape.ROUNDED_RECT
    corner_radius_mm: float = 2.0
    art_scale: float = 1.0
    art_offset_x: float = 0.0
    art_offset_y: float = 0.0
    points: list[SegmentPoint]


def _encode_png_b64(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _decode_mask_b64(b64_data: str | None) -> np.ndarray | None:
    if not b64_data:
        return None
    raw = b64_data.split(",", 1)[1] if "," in b64_data else b64_data
    try:
        img = Image.open(io.BytesIO(base64.b64decode(raw)))
        if img.mode == "RGBA":
            arr = np.asarray(img)[:, :, 3]
        else:
            arr = np.asarray(img.convert("L"))
        return arr if np.any(arr > 20) else None
    except Exception:
        return None


def _parse_rgb(rgb_list: list[int] | None) -> tuple[int, int, int] | None:
    if not rgb_list or len(rgb_list) != 3:
        return None
    return (
        max(0, min(255, int(rgb_list[0]))),
        max(0, min(255, int(rgb_list[1]))),
        max(0, min(255, int(rgb_list[2]))),
    )


class BuildRequest(PreviewRequest):
    back_label: str | None = None
    run_drc: bool = True


class OpenRequest(BaseModel):
    project_dir: str


class WorkflowRunRequest(BaseModel):
    graph: WorkflowGraph
    build_eprj3: bool = False


class WorkflowNlEditRequest(BaseModel):
    instruction: str
    graph: WorkflowGraph
    front_path: str = "assets/demos/demo_endfield_vertical.jpg"
    back_path: str | None = None


def _resolve_safe_path(raw: str) -> Path:
    p = Path(raw)
    if not p.is_absolute():
        p = (REPO_ROOT / p).resolve()
    else:
        p = p.resolve()
    if not p.exists():
        raise HTTPException(status_code=404, detail=f"文件不存在: {raw}")
    return p


def create_app() -> FastAPI:
    app = FastAPI(title="LCEDA-Art2PCB Studio API", version="0.2.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def no_cache_html_shell(request, call_next):
        response = await call_next(request)
        if request.url.path in ("/", "/index.html"):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return response

    WEB_SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    app.mount("/sessions", StaticFiles(directory=str(WEB_SESSIONS_DIR)), name="sessions")
    if WEB_DEMOS_DIR.exists():
        app.mount("/demos", StaticFiles(directory=str(WEB_DEMOS_DIR)), name="demos")

    cached_lceda: dict[str, Any] | None = None

    @app.get("/api/status")
    def api_status() -> dict[str, Any]:
        nonlocal cached_lceda
        if cached_lceda is None:
            try:
                runner = LcedaCliRunner()
                ver = runner.version()
                cached_lceda = {
                    "ready": True,
                    "lceda_version": ver,
                    "lceda_executable": str(runner.executable),
                }
            except Exception:
                cached_lceda = {
                    "ready": False,
                    "lceda_version": None,
                    "lceda_executable": None,
                }
        comfy_online = ComfyUINovelStudioProvider().check_available()
        manifest_path = WEB_DEMOS_DIR / "manifest.json"
        demos: dict[str, Any] = {}
        if manifest_path.exists():
            demos = json.loads(manifest_path.read_text(encoding="utf-8"))
        presets = [p.model_dump(mode="json") for p in list_presets()]
        return {
            "lceda": cached_lceda,
            "comfyui_novel_studio_online": comfy_online,
            "presets": presets,
            "demos": demos,
            "plugins": get_plugin_registry_snapshot(),
        }

    @app.get("/api/plugins")
    def api_plugins() -> dict[str, Any]:
        return get_plugin_registry_snapshot()

    @app.post("/api/preflight")
    def api_preflight(req: PreflightRequest) -> dict[str, Any]:
        preset_cfg = get_preset(req.preset_id)
        spec = DesignSpec(
            project_name="Studio_Preflight",
            preset_id=req.preset_id,
            board=BoardConfig(
                width_mm=req.width_mm,
                height_mm=req.height_mm,
                thickness_mm=req.thickness_mm or preset_cfg.recommended_thickness_mm,
                shape=req.shape,
                corner_radius_mm=req.corner_radius_mm,
                add_lanyard_hole=req.add_lanyard_hole,
                hole_diameter_mm=req.hole_diameter_mm,
                free_coupon_mode=req.free_coupon_mode,
            ),
            min_feature_mm=req.min_feature_mm,
        )
        if req.auto_fix:
            spec, report = auto_fix_spec(spec)
        else:
            report = evaluate_preflight(spec)
        return {
            "spec": spec.model_dump(mode="json"),
            "report": report.model_dump(mode="json"),
        }

    @app.post("/api/stylize")
    def api_stylize(req: StylizeRequest) -> dict[str, Any]:
        brief = build_pcb_stylize_prompt(
            req.preset_id,
            board_width_mm=req.width_mm,
            board_height_mm=req.height_mm,
            side=req.side,
            mode="generate" if req.mode == "generate" else "edit",
            syntax="novelai_v5" if req.syntax == "novelai_v5" else "natural",
            subject=req.subject,
            extra_instructions=req.extra_instructions,
        )
        return {
            "preset_id": brief.preset_id.value,
            "mode": brief.mode,
            "syntax": brief.syntax,
            "aspect_ratio": brief.aspect_ratio_hint,
            "min_printable_line_mm": brief.min_printable_line_mm,
            "prompt": brief.prompt,
            "character_prompt": brief.character_prompt,
            "undesired_content": brief.undesired_content,
            "negative_constraints": brief.negative_constraints,
        }

    @app.post("/api/upload")
    async def api_upload(
        file: UploadFile = File(...),  # noqa: B008
        preset_id: CraftPresetId = CraftPresetId.BLACK_GOLD_ENIG,
        width_mm: float = 100.0,
        height_mm: float = 56.0,
    ) -> dict[str, Any]:
        from PIL import Image

        session_id = uuid.uuid4().hex[:10]
        sess_dir = WEB_SESSIONS_DIR / session_id
        sess_dir.mkdir(parents=True, exist_ok=True)
        suffix = Path(file.filename or "upload.png").suffix.lower() or ".png"
        if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
            raise HTTPException(status_code=400, detail="仅支持 PNG/JPG/WebP/BMP 图片格式")
        dst = sess_dir / f"source{suffix}"
        dst.write_bytes(await file.read())

        with Image.open(dst) as im:
            img_w, img_h = im.size

        ratio = img_w / max(1, img_h)
        if img_h > img_w * 1.06:
            orientation = "portrait"
            sug_h = 100.0
            sug_w = float(round(max(44.0, min(94.0, 100.0 * ratio))))
        elif img_w > img_h * 1.06:
            orientation = "landscape"
            sug_w = 100.0
            sug_h = float(round(max(44.0, min(94.0, 100.0 / max(ratio, 0.2)))))
        else:
            orientation = "square"
            sug_w, sug_h = 76.0, 76.0

        board = BoardConfig(width_mm=sug_w, height_mm=sug_h)
        art = prepare_artwork(dst, board, ppmm=14.0)
        comp = analyze_image_complexity(art.rgb, art.board_mask, preset_id)
        return {
            "session_id": session_id,
            "path": str(dst.relative_to(REPO_ROOT).as_posix()),
            "url": f"/sessions/{session_id}/{dst.name}",
            "image_size": [img_w, img_h],
            "orientation": orientation,
            "suggested_board_mm": [sug_w, sug_h],
            "complexity": asdict(comp),
        }

    @app.post("/api/palette")
    def api_palette(req: PaletteRequest) -> dict[str, Any]:
        front_p = _resolve_safe_path(req.front_path)
        board = BoardConfig(
            width_mm=req.width_mm,
            height_mm=req.height_mm,
            shape=req.shape,
            corner_radius_mm=req.corner_radius_mm,
            free_coupon_mode=False,
        )
        art = prepare_artwork(
            front_p,
            board,
            ppmm=14.0,
            art_scale=req.art_scale,
            art_offset_x=req.art_offset_x,
            art_offset_y=req.art_offset_y,
        )
        safe_mask = _rasterize_polygon(
            art.safe_copper_polygon_mm, art.width_px, art.height_px, art.ppmm
        )
        pal = extract_dominant_palette(art.rgb, safe_mask, k=req.palette_k)
        return {
            "ok": True,
            "k": pal.k,
            "swatches": [asdict(s) for s in pal.swatches],
            "default_materials": pal.default_materials,
        }

    @app.post("/api/ai/focal_points")
    def api_ai_focal_points(req: FocalDetectRequest) -> dict[str, Any]:
        front_p = _resolve_safe_path(req.front_path)
        board = BoardConfig(
            width_mm=req.width_mm,
            height_mm=req.height_mm,
            shape=req.shape,
            corner_radius_mm=req.corner_radius_mm,
            free_coupon_mode=False,
        )
        with _PIPELINE_LOCK:
            art = prepare_artwork(
                front_p,
                board,
                ppmm=14.0,
                art_scale=req.art_scale,
                art_offset_x=req.art_offset_x,
                art_offset_y=req.art_offset_y,
            )
            safe_mask = _rasterize_polygon(
                art.safe_copper_polygon_mm, art.width_px, art.height_px, art.ppmm
            )
            cands = detect_grounded_focal_points(art.rgb, safe_mask, ppmm=14.0)
            gc.collect()
        return {
            "ok": True,
            "count": len(cands),
            "candidates": [asdict(c) for c in cands],
        }

    @app.post("/api/segment/point")
    def api_segment_point(req: SegmentPointRequest) -> dict[str, Any]:
        front_p = _resolve_safe_path(req.front_path)
        board = BoardConfig(
            width_mm=req.width_mm,
            height_mm=req.height_mm,
            shape=req.shape,
            corner_radius_mm=req.corner_radius_mm,
            free_coupon_mode=False,
        )
        with _PIPELINE_LOCK:
            art = prepare_artwork(
                front_p,
                board,
                ppmm=14.0,
                art_scale=req.art_scale,
                art_offset_x=req.art_offset_x,
                art_offset_y=req.art_offset_y,
            )
            safe_mask = _rasterize_polygon(
                art.safe_copper_polygon_mm, art.width_px, art.height_px, art.ppmm
            )
            pts = [(p.x, p.y, p.label) for p in req.points]
            res = segment_object_by_points(art.rgb, pts, safe_mask=safe_mask)

            # Build crisp glowing translucent gold RGBA selection overlay with bright contour
            h, w = res.mask.shape
            overlay = np.zeros((h, w, 4), dtype=np.uint8)
            sel = res.mask > 127
            overlay[sel] = np.array([235, 190, 72, 118], dtype=np.uint8)
            if np.any(sel):
                edge = cv2.subtract(
                    cv2.dilate(res.mask, np.ones((5, 5), dtype=np.uint8)),
                    cv2.erode(res.mask, np.ones((3, 3), dtype=np.uint8)),
                )
                overlay[edge > 0] = np.array([255, 224, 112, 245], dtype=np.uint8)

            mask_b64 = _encode_png_b64(Image.fromarray(res.mask, mode="L"))
            overlay_b64 = _encode_png_b64(Image.fromarray(overlay, mode="RGBA"))
            gc.collect()

        return {
            "ok": True,
            "backend": res.backend,
            "iou": res.iou_score,
            "coverage_ratio": res.coverage_ratio,
            "mask_b64": mask_b64,
            "overlay_b64": overlay_b64,
        }

    @app.post("/api/preview")
    def api_preview(req: PreviewRequest) -> dict[str, Any]:
        front_p = _resolve_safe_path(req.front_path)
        back_p = _resolve_safe_path(req.back_path) if req.back_path else None
        preset_cfg = get_preset(req.preset_id)
        spec = DesignSpec(
            project_name=req.project_name,
            preset_id=req.preset_id,
            board=BoardConfig(
                width_mm=req.width_mm,
                height_mm=req.height_mm,
                thickness_mm=req.thickness_mm or preset_cfg.recommended_thickness_mm,
                shape=req.shape,
                corner_radius_mm=req.corner_radius_mm,
                add_lanyard_hole=req.add_lanyard_hole,
                hole_diameter_mm=req.hole_diameter_mm,
                free_coupon_mode=req.free_coupon_mode,
            ),
            min_feature_mm=req.min_feature_mm,
            front_image=front_p,
            back_image=back_p,
        )
        if req.auto_fix:
            spec, pf = auto_fix_spec(spec)
        else:
            pf = evaluate_preflight(spec)
        if not pf.passed:
            return {"ok": False, "preflight": pf.model_dump(mode="json")}

        preview_ppmm = 14.0
        with _PIPELINE_LOCK:
            try:
                front_art = prepare_artwork(
                    front_p,
                    spec.board,
                    ppmm=preview_ppmm,
                    art_scale=req.art_scale,
                    art_offset_x=req.art_offset_x,
                    art_offset_y=req.art_offset_y,
                )
                comp_f = analyze_image_complexity(
                    front_art.rgb, front_art.board_mask, spec.preset_id
                )
                masks_f = split_craft_layers(
                    front_art,
                    spec.preset_id,
                    min_feature_mm=spec.min_feature_mm,
                    gold_strategy=req.gold_strategy,
                    gold_target_rgb=_parse_rgb(req.gold_target_rgb),
                    gold_tolerance=req.gold_tolerance,
                    gold_add_mask=_decode_mask_b64(req.gold_add_mask_b64),
                    gold_erase_mask=_decode_mask_b64(req.gold_erase_mask_b64),
                    black_add_mask=_decode_mask_b64(req.black_add_mask_b64),
                    white_add_mask=_decode_mask_b64(req.white_add_mask_b64),
                    palette_k=req.palette_k,
                    palette_map=req.palette_map,
                    tone_thresholds=req.tone_thresholds,
                    preserve_lineart=req.preserve_lineart,
                    shadow_depth=req.shadow_depth,
                    line_weight=req.line_weight,
                    invert_bw=req.invert_bw,
                    text_overlays=req.text_overlays,
                )

                back_art = None
                masks_b = None
                if back_p is not None:
                    back_art = prepare_artwork(
                        back_p,
                        spec.board,
                        ppmm=preview_ppmm,
                        art_scale=req.back_art_scale,
                        art_offset_x=req.back_art_offset_x,
                        art_offset_y=req.back_art_offset_y,
                    )
                    back_strategy = (
                        req.back_gold_strategy
                        if req.back_gold_strategy is not None
                        else (
                            GoldStrategy.AUTO_GOLD
                            if req.gold_strategy
                            in (GoldStrategy.PALETTE_MAP, GoldStrategy.TONE_5_LEVEL)
                            else req.gold_strategy
                        )
                    )
                    masks_b = split_craft_layers(
                        back_art,
                        spec.preset_id,
                        min_feature_mm=spec.min_feature_mm,
                        gold_strategy=back_strategy,
                        gold_target_rgb=_parse_rgb(req.back_gold_target_rgb),
                        gold_tolerance=req.back_gold_tolerance,
                        gold_add_mask=_decode_mask_b64(req.back_gold_add_mask_b64),
                        gold_erase_mask=_decode_mask_b64(req.back_gold_erase_mask_b64),
                        black_add_mask=_decode_mask_b64(req.back_black_add_mask_b64),
                        white_add_mask=_decode_mask_b64(req.back_white_add_mask_b64),
                        palette_k=req.back_palette_k,
                        palette_map=req.back_palette_map,
                        tone_thresholds=req.back_tone_thresholds,
                        preserve_lineart=req.back_preserve_lineart,
                        shadow_depth=req.back_shadow_depth,
                        line_weight=req.back_line_weight,
                        invert_bw=req.back_invert_bw,
                        text_overlays=req.back_text_overlays,
                    )

                geom = vectorize_artwork(
                    front_art,
                    masks_f,
                    back_art=back_art,
                    back_masks=masks_b,
                    mirror_back_once=True,
                )
                audit_f = audit_artwork_quality(front_art, masks_f, geom)
                session_id = f"prev_{uuid.uuid4().hex[:8]}"
                out_dir = WEB_SESSIONS_DIR / session_id
                layer_files = render_studio_layers(
                    geom,
                    spec.preset_id,
                    out_dir,
                    ppmm=preview_ppmm,
                    front_source_rgb=front_art.rgb,
                    back_source_rgb=back_art.rgb if back_art is not None else None,
                    min_feature_mm=spec.min_feature_mm,
                )
            except MemoryError as exc:
                gc.collect()
                raise HTTPException(
                    status_code=503,
                    detail="本地图像处理内存瞬时不足，请稍候重试或减小画稿分辨率。",
                ) from exc
            finally:
                gc.collect()

        return {
            "ok": True,
            "session_id": session_id,
            "spec": spec.model_dump(mode="json"),
            "preflight": pf.model_dump(mode="json"),
            "complexity": asdict(comp_f),
            "audit": asdict(audit_f),
            "summary": geom.summary(),
            "layers": {k: f"/sessions/{session_id}/{v.name}" for k, v in layer_files.items()},
        }

    @app.post("/api/build")
    def api_build(req: BuildRequest) -> dict[str, Any]:
        front_p = _resolve_safe_path(req.front_path)
        back_p = _resolve_safe_path(req.back_path) if req.back_path else None
        preset_cfg = get_preset(req.preset_id)
        build_id = f"build_{uuid.uuid4().hex[:8]}"
        work_dir = WEB_SESSIONS_DIR / build_id
        work_dir.mkdir(parents=True, exist_ok=True)
        def _save_opt_mask(b64: str | None, fname: str) -> Path | None:
            arr = _decode_mask_b64(b64)
            if arr is None:
                return None
            p = work_dir / fname
            Image.fromarray(arr, mode="L").save(p)
            return p

        add_mask_path = _save_opt_mask(req.gold_add_mask_b64, "user_gold_add.png")
        erase_mask_path = _save_opt_mask(req.gold_erase_mask_b64, "user_gold_erase.png")
        black_mask_path = _save_opt_mask(req.black_add_mask_b64, "user_black_add.png")
        white_mask_path = _save_opt_mask(req.white_add_mask_b64, "user_white_add.png")
        back_add_mask_path = _save_opt_mask(req.back_gold_add_mask_b64, "user_back_gold_add.png")
        back_erase_mask_path = _save_opt_mask(
            req.back_gold_erase_mask_b64, "user_back_gold_erase.png"
        )
        back_black_mask_path = _save_opt_mask(
            req.back_black_add_mask_b64, "user_back_black_add.png"
        )
        back_white_mask_path = _save_opt_mask(
            req.back_white_add_mask_b64, "user_back_white_add.png"
        )

        eff_back_strategy = (
            req.back_gold_strategy
            if req.back_gold_strategy is not None
            else (
                GoldStrategy.AUTO_GOLD
                if req.gold_strategy in (GoldStrategy.PALETTE_MAP, GoldStrategy.TONE_5_LEVEL)
                else req.gold_strategy
            )
        )

        spec = DesignSpec(
            project_name=req.project_name,
            preset_id=req.preset_id,
            board=BoardConfig(
                width_mm=req.width_mm,
                height_mm=req.height_mm,
                thickness_mm=req.thickness_mm or preset_cfg.recommended_thickness_mm,
                shape=req.shape,
                corner_radius_mm=req.corner_radius_mm,
                add_lanyard_hole=req.add_lanyard_hole,
                hole_diameter_mm=req.hole_diameter_mm,
                free_coupon_mode=req.free_coupon_mode,
            ),
            min_feature_mm=req.min_feature_mm,
            front_image=front_p,
            back_image=back_p,
            back_label_text=req.back_label,
            gold_strategy=req.gold_strategy,
            gold_target_rgb=_parse_rgb(req.gold_target_rgb),
            gold_tolerance=req.gold_tolerance,
            gold_add_mask_path=add_mask_path,
            gold_erase_mask_path=erase_mask_path,
            black_add_mask_path=black_mask_path,
            white_add_mask_path=white_mask_path,
            palette_k=req.palette_k,
            palette_map=req.palette_map,
            tone_thresholds=req.tone_thresholds,
            preserve_lineart=req.preserve_lineart,
            shadow_depth=req.shadow_depth,
            line_weight=req.line_weight,
            invert_bw=req.invert_bw,
            art_scale=req.art_scale,
            art_offset_x=req.art_offset_x,
            art_offset_y=req.art_offset_y,
            text_overlays=req.text_overlays,
            back_gold_strategy=eff_back_strategy,
            back_gold_target_rgb=_parse_rgb(req.back_gold_target_rgb),
            back_gold_tolerance=req.back_gold_tolerance,
            back_gold_add_mask_path=back_add_mask_path,
            back_gold_erase_mask_path=back_erase_mask_path,
            back_black_add_mask_path=back_black_mask_path,
            back_white_add_mask_path=back_white_mask_path,
            back_palette_k=req.back_palette_k,
            back_palette_map=req.back_palette_map,
            back_tone_thresholds=req.back_tone_thresholds,
            back_preserve_lineart=req.back_preserve_lineart,
            back_shadow_depth=req.back_shadow_depth,
            back_line_weight=req.back_line_weight,
            back_invert_bw=req.back_invert_bw,
            back_art_scale=req.back_art_scale,
            back_art_offset_x=req.back_art_offset_x,
            back_art_offset_y=req.back_art_offset_y,
            back_text_overlays=req.back_text_overlays,
        )
        with _PIPELINE_LOCK:
            try:
                result = run_build_pipeline(
                    spec,
                    work_dir,
                    auto_fix=req.auto_fix,
                )
            except MemoryError as exc:
                gc.collect()
                raise HTTPException(
                    status_code=503,
                    detail="构建原生工程时内存瞬时不足，请关闭多余标签页后重试。",
                ) from exc
            finally:
                gc.collect()
        bo = result.build_outputs
        ver = bo.verification
        zip_url = None
        if bo.zip_path.exists():
            zip_url = f"/api/download/{build_id}/{bo.zip_path.name}"
        checklist_text = ""
        if bo.order_card_path.exists():
            checklist_text = bo.order_card_path.read_text(encoding="utf-8")
        return {
            "ok": ver.overall == "PASS",
            "build_id": build_id,
            "project_dir": str(bo.eprj3_path.parent),
            "format_valid": ver.format_valid,
            "drc_errors": ver.drc.error_count if ver.drc else 0,
            "geometry_summary": result.geometry.summary(),
            "audit_front": asdict(result.audit_front),
            "zip_url": zip_url,
            "checklist_markdown": checklist_text,
            "notes": ver.honest_boundaries,
        }

    @app.get("/api/workflow/catalog")
    def api_workflow_catalog(
        front_path: str = "assets/demos/demo_endfield_vertical.jpg",
        back_path: str | None = None,
    ) -> dict[str, Any]:
        templates = build_flagship_templates(front_path=front_path, back_path=back_path)
        return {
            "ok": True,
            "nodes": get_node_catalog(),
            "templates": {k: v.model_dump(mode="json") for k, v in templates.items()},
        }

    @app.post("/api/workflow/nl_edit")
    def api_workflow_nl_edit(req: WorkflowNlEditRequest) -> dict[str, Any]:
        updated, actions = compile_nl_workflow_edit(
            req.instruction,
            req.graph,
            front_path=req.front_path,
            back_path=req.back_path,
        )
        return {
            "ok": True,
            "actions": actions,
            "graph": updated.model_dump(mode="json"),
        }

    @app.post("/api/workflow/run")
    def api_workflow_run(req: WorkflowRunRequest) -> dict[str, Any]:
        run_id = f"dag_{uuid.uuid4().hex[:8]}"
        out_dir = WEB_SESSIONS_DIR / run_id
        with _PIPELINE_LOCK:
            res = execute_workflow_graph(
                req.graph,
                repo_root=REPO_ROOT,
                session_dir=out_dir,
                session_url_prefix=f"/sessions/{run_id}",
                ppmm=14.0,
                build_eprj3=req.build_eprj3,
            )
        if req.build_eprj3 and res.get("build"):
            b = res["build"]
            if b.get("zip_name"):
                b["zip_url"] = f"/api/download/{run_id}/{b['zip_name']}"
            b["build_id"] = run_id
        return {"run_id": run_id, **res}

    @app.get("/api/download/{build_id}/{filename}")
    def api_download(build_id: str, filename: str) -> FileResponse:
        target = (WEB_SESSIONS_DIR / build_id / filename).resolve()
        if not target.exists() or WEB_SESSIONS_DIR.resolve() not in target.parents:
            raise HTTPException(status_code=404, detail="交付文件不存在")
        return FileResponse(path=str(target), filename=target.name)

    @app.post("/api/open")
    def api_open(req: OpenRequest) -> dict[str, Any]:
        proj = _resolve_safe_path(req.project_dir)
        return open_project_in_lceda(LcedaCliRunner(), proj)

    if WEB_DIST_DIR.exists():
        app.mount("/", StaticFiles(directory=str(WEB_DIST_DIR), html=True), name="spa")

    return app


app = create_app()
