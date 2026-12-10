"""True topological DAG execution engine with node-level caching & live intermediate previews."""

from __future__ import annotations

import gc
import hashlib
import json
import threading
import time
from collections import OrderedDict, deque
from dataclasses import asdict
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw

from lceda_art2pcb.bridge.cli_runner import LcedaCliRunner
from lceda_art2pcb.bridge.project_builder import build_native_eprj3
from lceda_art2pcb.domain.models import (
    BoardConfig,
    BoardShape,
    CraftPresetId,
    DesignSpec,
    GoldStrategy,
)
from lceda_art2pcb.hardware.nfc_antenna import (
    NfcAntennaDesign,
    NfcAntennaSpec,
    generate_nfc_antenna_design,
)
from lceda_art2pcb.pipeline import (
    analyze_image_complexity,
    audit_artwork_quality,
    prepare_artwork,
    render_physical_preview,
    render_studio_layers,
    split_craft_layers,
    vectorize_artwork,
)
from lceda_art2pcb.pipeline.focal_detector import detect_grounded_focal_points
from lceda_art2pcb.pipeline.layer_split import (
    CraftMasks,
    DfmCleanupStats,
    _apply_tri_material_and_text_layers,
    _build_industrial_corner_frame_gold,
    _get_cached_neural_lineart,
    _load_bold_cjk_font,
    _remove_small_components,
)
from lceda_art2pcb.pipeline.preprocess import PreparedArtwork, _rasterize_polygon
from lceda_art2pcb.pipeline.semantic_gold import extract_anime_eye_gold_mask
from lceda_art2pcb.rules.coupon_rules import auto_fix_spec
from lceda_art2pcb.workflow.schema import NodeRunTrace, WorkflowGraph

_DAG_LOCK = threading.Lock()
_NODE_CACHE: OrderedDict[str, tuple[str, Any]] = OrderedDict()
_MAX_DAG_CACHE = 40


def _hash_payload(data: Any) -> str:
    raw = json.dumps(data, sort_keys=True, default=str, ensure_ascii=False).encode("utf-8")
    return hashlib.blake2b(raw, digest_size=12).hexdigest()


def _save_thumb(img: Image.Image, path: Path, max_side: int = 320) -> None:
    copy = img.copy()
    copy.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    copy.save(path, format="PNG")


def _mask_to_preview(mask: np.ndarray, tint: tuple[int, int, int] = (232, 188, 72)) -> Image.Image:
    h, w = mask.shape[:2]
    rgb = np.full((h, w, 3), (20, 20, 24), dtype=np.uint8)
    rgb[mask > 127] = np.array(tint, dtype=np.uint8)
    return Image.fromarray(rgb, mode="RGB")


def _stack_to_preview(masks: CraftMasks) -> Image.Image:
    if masks.color_silk_rgb is not None:
        return Image.fromarray(masks.color_silk_rgb, mode="RGB")
    h, w = masks.copper_mask.shape[:2]
    rgb = np.full((h, w, 3), (14, 15, 18), dtype=np.uint8)
    exposed_gold = (masks.copper_mask > 127) & (masks.solder_mask_open > 127)
    bare_fr4 = (masks.copper_mask <= 127) & (masks.solder_mask_open > 127)
    silk = (masks.silkscreen_mask > 127) & (masks.solder_mask_open <= 127)
    rgb[bare_fr4] = np.array([124, 112, 72], dtype=np.uint8)
    rgb[exposed_gold] = np.array([220, 178, 62], dtype=np.uint8)
    rgb[silk] = np.array([245, 244, 238], dtype=np.uint8)
    return Image.fromarray(rgb, mode="RGB")


def _topological_sort(graph: WorkflowGraph) -> list[str]:
    node_ids = [n.id for n in graph.nodes]
    id_set = set(node_ids)
    in_deg = {nid: 0 for nid in node_ids}
    adj: dict[str, list[str]] = {nid: [] for nid in node_ids}
    for e in graph.edges:
        if e.source in id_set and e.target in id_set:
            adj[e.source].append(e.target)
            in_deg[e.target] += 1

    q = deque([nid for nid in node_ids if in_deg[nid] == 0])
    order: list[str] = []
    while q:
        cur = q.popleft()
        order.append(cur)
        for nxt in adj[cur]:
            in_deg[nxt] -= 1
            if in_deg[nxt] == 0:
                q.append(nxt)

    if len(order) != len(node_ids):
        raise ValueError("工作流存在循环连线（Cycle），请断开环路后再运行。")
    return order


def _rasterize_single_text(
    w: int,
    h: int,
    ppmm: float,
    safe_mask: np.ndarray,
    *,
    text: str,
    x_norm: float,
    y_norm: float,
    font_size_mm: float,
    vertical: bool,
) -> np.ndarray:
    txt = text.strip()
    if not txt:
        return np.zeros((h, w), dtype=np.uint8)
    font_px = max(12, int(round(font_size_mm * ppmm)))
    font = _load_bold_cjk_font(font_px)
    canvas = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(canvas)
    cx = int(round(x_norm * w))
    cy = int(round(y_norm * h))
    if vertical:
        chars = list(txt)
        line_h = int(round(font_px * 1.12))
        start_y = cy - (line_h * len(chars)) // 2
        for idx, ch in enumerate(chars):
            bbox = draw.textbbox((0, 0), ch, font=font)
            cw, ch_h = bbox[2] - bbox[0], bbox[3] - bbox[1]
            draw.text(
                (cx - cw // 2, start_y + idx * line_h + (line_h - ch_h) // 2 - bbox[1]),
                ch,
                fill=255,
                font=font,
            )
    else:
        bbox = draw.textbbox((0, 0), txt, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        draw.text((cx - tw // 2 - bbox[0], cy - th // 2 - bbox[1]), txt, fill=255, font=font)
    return cv2.bitwise_and((np.asarray(canvas) >= 120).astype(np.uint8) * 255, safe_mask)


def _apply_nfc_hardware_to_stacks(
    front_art: PreparedArtwork,
    front_masks: CraftMasks,
    back_art: PreparedArtwork | None,
    back_masks: CraftMasks | None,
    nfc: NfcAntennaDesign,
) -> tuple[CraftMasks, PreparedArtwork, CraftMasks]:
    """Inject real 13.56MHz NFC spiral copper & SMD pads + opposite-side RF copper keepout."""
    h, w = front_art.board_mask.shape
    f_masks = CraftMasks(
        preset_id=front_masks.preset_id,
        copper_mask=front_masks.copper_mask.copy(),
        solder_mask_open=front_masks.solder_mask_open.copy(),
        silkscreen_mask=front_masks.silkscreen_mask.copy(),
        color_silk_rgb=(
            front_masks.color_silk_rgb.copy() if front_masks.color_silk_rgb is not None else None
        ),
        dfm_stats=front_masks.dfm_stats,
    )
    if back_art is None or back_masks is None:
        # Synthesize a sleek obsidian-black back side carrying the real NFC spiral antenna!
        b_art = PreparedArtwork(
            width_mm=front_art.width_mm,
            height_mm=front_art.height_mm,
            ppmm=front_art.ppmm,
            rgb=np.full_like(front_art.rgb, 14),
            subject_mask=front_art.board_mask.copy(),
            board_mask=front_art.board_mask.copy(),
            board_polygon_mm=front_art.board_polygon_mm,
            safe_copper_polygon_mm=front_art.safe_copper_polygon_mm,
            lanyard_hole_mm=front_art.lanyard_hole_mm,
            cutout_backend="nfc_back_carrier",
        )
        b_masks = CraftMasks(
            preset_id=front_masks.preset_id,
            copper_mask=np.zeros((h, w), dtype=np.uint8),
            solder_mask_open=np.zeros((h, w), dtype=np.uint8),
            silkscreen_mask=np.zeros((h, w), dtype=np.uint8),
            color_silk_rgb=None,
            dfm_stats=DfmCleanupStats(
                min_feature_mm=front_masks.dfm_stats.min_feature_mm,
                detected_input_style="nfc_hardware_back",
                lineart_backend="hardware:nfc_13.56mhz",
            ),
        )
    else:
        b_art = back_art
        b_masks = CraftMasks(
            preset_id=back_masks.preset_id,
            copper_mask=back_masks.copper_mask.copy(),
            solder_mask_open=back_masks.solder_mask_open.copy(),
            silkscreen_mask=back_masks.silkscreen_mask.copy(),
            color_silk_rgb=(
                back_masks.color_silk_rgb.copy() if back_masks.color_silk_rgb is not None else None
            ),
            dfm_stats=back_masks.dfm_stats,
        )

    def _fit(m: np.ndarray) -> np.ndarray:
        return cv2.resize(m, (w, h), interpolation=cv2.INTER_NEAREST) if m.shape != (h, w) else m

    coil_cu = _fit(nfc.coil_copper_mask)
    coil_open = _fit(nfc.coil_solder_open_mask)
    same_ko = _fit(nfc.same_side_keepout_mask)
    opp_ko = _fit(nfc.opposite_side_rf_keepout_mask)

    if nfc.spec.side == "back":
        # 1) Opposite side (FRONT): remove copper in RF window (keep front mask & silk intact!)
        f_masks.copper_mask = cv2.bitwise_and(f_masks.copper_mask, cv2.bitwise_not(opp_ko))
        # Avoid bare FR-4 accidental opening inside front RF window (keep matte black over window)
        f_masks.solder_mask_open = cv2.bitwise_and(
            f_masks.solder_mask_open, cv2.bitwise_not(opp_ko)
        )
        # 2) Same side (BACK): clear decorative copper/open/silk around coil, inject real NFC coil!
        b_masks.copper_mask = cv2.bitwise_and(b_masks.copper_mask, cv2.bitwise_not(same_ko))
        b_masks.solder_mask_open = cv2.bitwise_and(
            b_masks.solder_mask_open, cv2.bitwise_not(same_ko)
        )
        b_masks.silkscreen_mask = cv2.bitwise_and(
            b_masks.silkscreen_mask, cv2.bitwise_not(same_ko)
        )
        b_masks.copper_mask = cv2.bitwise_or(b_masks.copper_mask, coil_cu)
        b_masks.solder_mask_open = cv2.bitwise_or(b_masks.solder_mask_open, coil_open)
    else:
        b_masks.copper_mask = cv2.bitwise_and(b_masks.copper_mask, cv2.bitwise_not(opp_ko))
        b_masks.solder_mask_open = cv2.bitwise_and(
            b_masks.solder_mask_open, cv2.bitwise_not(opp_ko)
        )
        f_masks.copper_mask = cv2.bitwise_and(f_masks.copper_mask, cv2.bitwise_not(same_ko))
        f_masks.solder_mask_open = cv2.bitwise_and(
            f_masks.solder_mask_open, cv2.bitwise_not(same_ko)
        )
        f_masks.silkscreen_mask = cv2.bitwise_and(
            f_masks.silkscreen_mask, cv2.bitwise_not(same_ko)
        )
        f_masks.copper_mask = cv2.bitwise_or(f_masks.copper_mask, coil_cu)
        f_masks.solder_mask_open = cv2.bitwise_or(f_masks.solder_mask_open, coil_open)

    return f_masks, b_art, b_masks


def execute_workflow_graph(
    graph: WorkflowGraph,
    *,
    repo_root: Path,
    session_dir: Path,
    session_url_prefix: str,
    ppmm: float = 14.0,
    build_eprj3: bool = False,
) -> dict[str, Any]:
    """Execute a typed PCB art & hardware DAG topologically with per-node previews & caching."""
    session_dir.mkdir(parents=True, exist_ok=True)
    node_map = {n.id: n for n in graph.nodes}
    order = _topological_sort(graph)

    # Map (target_node_id, target_handle) -> (source_node_id, source_handle)
    incoming: dict[tuple[str, str], tuple[str, str]] = {}
    for e in graph.edges:
        incoming[(e.target, e.target_handle)] = (e.source, e.source_handle)

    outputs: dict[tuple[str, str], tuple[str, Any]] = {}
    traces: list[NodeRunTrace] = []
    final_payload: dict[str, Any] = {}

    def _get_in(nid: str, handle: str) -> tuple[str, Any] | None:
        src = incoming.get((nid, handle))
        if src is None:
            return None
        return outputs.get(src)

    def _resolve_img(raw: str) -> Path:
        p = Path(raw)
        if not p.is_absolute():
            p = (repo_root / p).resolve()
        if not p.exists():
            raise FileNotFoundError(f"画稿文件不存在: {raw}")
        return p

    with _DAG_LOCK:
        for nid in order:
            node = node_map[nid]
            t0 = time.perf_counter()
            params = dict(node.params or {})
            try:
                if node.type == "board_spec":
                    preset = CraftPresetId(params.get("preset_id", "black_gold_enig"))
                    shape = BoardShape(params.get("shape", "rounded_rect"))
                    spec = DesignSpec(
                        project_name=str(params.get("project_name", "ArtPCB_DAG")),
                        preset_id=preset,
                        board=BoardConfig(
                            width_mm=float(params.get("width_mm", 75.0)),
                            height_mm=float(params.get("height_mm", 100.0)),
                            thickness_mm=float(params.get("thickness_mm", 1.6)),
                            shape=shape,
                            corner_radius_mm=float(params.get("corner_radius_mm", 2.0)),
                            add_lanyard_hole=bool(params.get("add_lanyard_hole", False)),
                            hole_diameter_mm=float(params.get("hole_diameter_mm", 3.2)),
                            free_coupon_mode=True,
                        ),
                        min_feature_mm=float(params.get("min_feature_mm", 0.18)),
                    )
                    spec, pf = auto_fix_spec(spec)
                    h_key = _hash_payload(["board_spec", spec.model_dump(mode="json"), ppmm])
                    outputs[(nid, "board")] = (h_key, (spec, pf))
                    traces.append(
                        NodeRunTrace(
                            node_id=nid,
                            node_type=node.type,
                            status="ok",
                            duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                            meta={
                                "size_mm": f"{spec.board.width_mm:.0f}×{spec.board.height_mm:.0f}",
                                "preset": spec.preset_id.value,
                                "coupon_ok": pf.passed,
                            },
                        )
                    )

                elif node.type == "image_source":
                    b_in = _get_in(nid, "board")
                    if b_in is None:
                        raise ValueError("画稿加载节点未连接「板卡规格」")
                    b_hash, (spec, _) = b_in
                    img_path = _resolve_img(str(params.get("path", "")))
                    stat = img_path.stat()
                    c_key = _hash_payload(
                        [
                            "image_source",
                            b_hash,
                            str(img_path),
                            stat.st_mtime_ns,
                            params.get("art_scale", 1.0),
                            params.get("art_offset_x", 0.0),
                            params.get("art_offset_y", 0.0),
                            ppmm,
                        ]
                    )
                    cached = _NODE_CACHE.get(c_key)
                    if cached is not None:
                        _NODE_CACHE.move_to_end(c_key)
                        art: PreparedArtwork = cached[1]
                        is_cached = True
                    else:
                        art = prepare_artwork(
                            img_path,
                            spec.board,
                            ppmm=ppmm,
                            art_scale=float(params.get("art_scale", 1.0)),
                            art_offset_x=float(params.get("art_offset_x", 0.0)),
                            art_offset_y=float(params.get("art_offset_y", 0.0)),
                        )
                        _NODE_CACHE[c_key] = (c_key, art)
                        while len(_NODE_CACHE) > _MAX_DAG_CACHE:
                            _NODE_CACHE.popitem(last=False)
                        is_cached = False

                    thumb_name = f"node_{nid}.png"
                    _save_thumb(Image.fromarray(art.rgb), session_dir / thumb_name)
                    outputs[(nid, "image")] = (c_key, art)
                    traces.append(
                        NodeRunTrace(
                            node_id=nid,
                            node_type=node.type,
                            status="cached" if is_cached else "ok",
                            cached=is_cached,
                            duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                            preview_url=f"{session_url_prefix}/{thumb_name}",
                            meta={"file": img_path.name, "px": f"{art.width_px}×{art.height_px}"},
                        )
                    )

                elif node.type == "lineart_extract":
                    img_in = _get_in(nid, "image")
                    if img_in is None:
                        raise ValueError("动漫线稿节点未连接图像输入")
                    i_hash, art = img_in
                    lw = float(params.get("line_weight", 1.0))
                    c_key = _hash_payload(["lineart", i_hash, lw])
                    cached = _NODE_CACHE.get(c_key)
                    if cached is not None:
                        _NODE_CACHE.move_to_end(c_key)
                        ink = cached[1].copy()
                        is_cached = True
                    else:
                        full_ink, strong_ink, _ = _get_cached_neural_lineart(art.rgb, art.ppmm)
                        if lw <= 0.82:
                            ink = strong_ink.copy()
                        elif lw >= 1.25:
                            k_lw = 3 if lw < 1.65 else 5
                            ink = cv2.dilate(
                                full_ink,
                                cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_lw, k_lw)),
                            )
                        else:
                            ink = full_ink.copy()
                        _NODE_CACHE[c_key] = (c_key, ink.copy())
                        is_cached = False

                    thumb_name = f"node_{nid}.png"
                    _save_thumb(_mask_to_preview(ink, (240, 240, 244)), session_dir / thumb_name)
                    outputs[(nid, "mask")] = (c_key, ink)
                    traces.append(
                        NodeRunTrace(
                            node_id=nid,
                            node_type=node.type,
                            status="cached" if is_cached else "ok",
                            cached=is_cached,
                            duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                            preview_url=f"{session_url_prefix}/{thumb_name}",
                            meta={"coverage": round(float(np.mean(ink > 127)), 3)},
                        )
                    )

                elif node.type == "shadow_extract":
                    img_in = _get_in(nid, "image")
                    if img_in is None:
                        raise ValueError("暗部压黑节点未连接图像输入")
                    i_hash, art = img_in
                    depth = max(0, min(120, int(params.get("shadow_depth", 66))))
                    c_key = _hash_payload(["shadow", i_hash, depth])
                    safe_mask = _rasterize_polygon(
                        art.safe_copper_polygon_mm, art.width_px, art.height_px, art.ppmm
                    )
                    if depth <= 4:
                        sh_mask = np.zeros_like(safe_mask)
                    else:
                        smooth = cv2.bilateralFilter(art.rgb, d=5, sigmaColor=24, sigmaSpace=16)
                        l_ch = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB)[:, :, 0]
                        hsv = cv2.cvtColor(smooth, cv2.COLOR_RGB2HSV)
                        sat = hsv[:, :, 1].astype(np.float32) / 255.0
                        val = hsv[:, :, 2]
                        sh_mask = (
                            ((l_ch <= depth) | (val <= max(12, depth - 4)))
                            & ~((sat >= 0.55) & (val >= 145))
                        ).astype(np.uint8) * 255
                        k_sh = max(3, int(round(0.16 * art.ppmm)) | 1)
                        kern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_sh, k_sh))
                        sh_mask = cv2.morphologyEx(sh_mask, cv2.MORPH_CLOSE, kern)
                        sh_mask = cv2.morphologyEx(sh_mask, cv2.MORPH_OPEN, kern)
                        sh_mask = cv2.bitwise_and(sh_mask, safe_mask)

                    thumb_name = f"node_{nid}.png"
                    _save_thumb(
                        _mask_to_preview(sh_mask, (165, 168, 178)), session_dir / thumb_name
                    )
                    outputs[(nid, "mask")] = (c_key, sh_mask)
                    traces.append(
                        NodeRunTrace(
                            node_id=nid,
                            node_type=node.type,
                            status="ok",
                            duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                            preview_url=f"{session_url_prefix}/{thumb_name}",
                            meta={
                                "depth": depth,
                                "coverage": round(float(np.mean(sh_mask > 127)), 3),
                            },
                        )
                    )

                elif node.type == "eye_mask":
                    img_in = _get_in(nid, "image")
                    if img_in is None:
                        raise ValueError("双瞳检测节点未连接图像输入")
                    i_hash, art = img_in
                    c_key = _hash_payload(["eye_mask", i_hash])
                    safe_mask = _rasterize_polygon(
                        art.safe_copper_polygon_mm, art.width_px, art.height_px, art.ppmm
                    )
                    ink, _, _ = _get_cached_neural_lineart(art.rgb, art.ppmm)
                    e_mask = extract_anime_eye_gold_mask(
                        art.rgb, ink, safe_mask, ppmm=art.ppmm
                    )
                    thumb_name = f"node_{nid}.png"
                    _save_thumb(_mask_to_preview(e_mask, (232, 188, 72)), session_dir / thumb_name)
                    outputs[(nid, "mask")] = (c_key, e_mask)
                    traces.append(
                        NodeRunTrace(
                            node_id=nid,
                            node_type=node.type,
                            status="ok",
                            duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                            preview_url=f"{session_url_prefix}/{thumb_name}",
                            meta={"coverage": round(float(np.mean(e_mask > 127)), 4)},
                        )
                    )

                elif node.type == "focal_mask":
                    img_in = _get_in(nid, "image")
                    if img_in is None:
                        raise ValueError("AI 吸睛点节点未连接图像输入")
                    i_hash, art = img_in
                    safe_mask = _rasterize_polygon(
                        art.safe_copper_polygon_mm, art.width_px, art.height_px, art.ppmm
                    )
                    cands = detect_grounded_focal_points(art.rgb, safe_mask, ppmm=art.ppmm)
                    merged = np.zeros_like(safe_mask)
                    import base64
                    import io

                    for c in cands:
                        if not c.recommended:
                            continue
                        raw = c.mask_b64.split(",", 1)[1]
                        arr = np.asarray(Image.open(io.BytesIO(base64.b64decode(raw))).convert("L"))
                        if arr.shape != merged.shape:
                            arr = cv2.resize(
                                arr,
                                (merged.shape[1], merged.shape[0]),
                                interpolation=cv2.INTER_NEAREST,
                            )
                        merged = cv2.bitwise_or(merged, (arr > 127).astype(np.uint8) * 255)
                    c_key = _hash_payload(["focal_mask", i_hash, len(cands)])
                    thumb_name = f"node_{nid}.png"
                    _save_thumb(_mask_to_preview(merged, (232, 188, 72)), session_dir / thumb_name)
                    outputs[(nid, "mask")] = (c_key, merged)
                    traces.append(
                        NodeRunTrace(
                            node_id=nid,
                            node_type=node.type,
                            status="ok",
                            duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                            preview_url=f"{session_url_prefix}/{thumb_name}",
                            meta={"found": len(cands)},
                        )
                    )

                elif node.type == "text_mask":
                    b_in = _get_in(nid, "board")
                    if b_in is None:
                        raise ValueError("排版文字节点未连接「板卡规格」")
                    b_hash, (spec, _) = b_in
                    w_px = max(32, int(round(spec.board.width_mm * ppmm)))
                    h_px = max(32, int(round(spec.board.height_mm * ppmm)))
                    safe = np.full((h_px, w_px), 255, dtype=np.uint8)
                    t_mask = _rasterize_single_text(
                        w_px,
                        h_px,
                        ppmm,
                        safe,
                        text=str(params.get("text", "END-01")),
                        x_norm=float(params.get("x_norm", 0.16)),
                        y_norm=float(params.get("y_norm", 0.88)),
                        font_size_mm=float(params.get("font_size_mm", 7.0)),
                        vertical=bool(params.get("vertical", False)),
                    )
                    c_key = _hash_payload(["text_mask", b_hash, params])
                    thumb_name = f"node_{nid}.png"
                    _save_thumb(_mask_to_preview(t_mask, (232, 188, 72)), session_dir / thumb_name)
                    outputs[(nid, "mask")] = (c_key, t_mask)
                    traces.append(
                        NodeRunTrace(
                            node_id=nid,
                            node_type=node.type,
                            status="ok",
                            duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                            preview_url=f"{session_url_prefix}/{thumb_name}",
                            meta={"text": str(params.get("text", ""))},
                        )
                    )

                elif node.type == "frame_mask":
                    b_in = _get_in(nid, "board")
                    if b_in is None:
                        raise ValueError("工业角标边框节点未连接「板卡规格」")
                    b_hash, (spec, _) = b_in
                    w_px = max(32, int(round(spec.board.width_mm * ppmm)))
                    h_px = max(32, int(round(spec.board.height_mm * ppmm)))
                    safe = np.full((h_px, w_px), 255, dtype=np.uint8)
                    # Build lightweight stub PreparedArtwork for corner bracket synthesis
                    from lceda_art2pcb.pipeline.preprocess import _make_rounded_rect_mm

                    poly = _make_rounded_rect_mm(
                        spec.board.width_mm, spec.board.height_mm, spec.board.corner_radius_mm
                    )
                    stub = PreparedArtwork(
                        width_mm=spec.board.width_mm,
                        height_mm=spec.board.height_mm,
                        ppmm=ppmm,
                        rgb=np.zeros((h_px, w_px, 3), dtype=np.uint8),
                        subject_mask=safe,
                        board_mask=safe,
                        board_polygon_mm=poly,
                        safe_copper_polygon_mm=poly.buffer(-0.5),
                        lanyard_hole_mm=None,
                        cutout_backend="stub",
                    )
                    f_mask = _build_industrial_corner_frame_gold(stub, safe)
                    c_key = _hash_payload(["frame_mask", b_hash])
                    thumb_name = f"node_{nid}.png"
                    _save_thumb(_mask_to_preview(f_mask, (232, 188, 72)), session_dir / thumb_name)
                    outputs[(nid, "mask")] = (c_key, f_mask)
                    traces.append(
                        NodeRunTrace(
                            node_id=nid,
                            node_type=node.type,
                            status="ok",
                            duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                            preview_url=f"{session_url_prefix}/{thumb_name}",
                        )
                    )

                elif node.type == "mask_boolean":
                    a_in = _get_in(nid, "a")
                    b_in = _get_in(nid, "b")
                    if a_in is None:
                        raise ValueError("掩膜布尔节点至少需要连接输入 A")
                    a_hash, m_a = a_in
                    op = str(params.get("op", "OR")).upper()
                    if b_in is not None:
                        b_hash, m_b = b_in
                        if m_b.shape != m_a.shape:
                            m_b = cv2.resize(
                                m_b, (m_a.shape[1], m_a.shape[0]), interpolation=cv2.INTER_NEAREST
                            )
                    else:
                        b_hash, m_b = "none", np.zeros_like(m_a)

                    if op == "SUB":
                        res_m = cv2.bitwise_and(m_a, cv2.bitwise_not(m_b))
                    elif op == "AND":
                        res_m = cv2.bitwise_and(m_a, m_b)
                    elif op == "INV":
                        res_m = cv2.bitwise_not(m_a)
                    else:
                        res_m = cv2.bitwise_or(m_a, m_b)

                    c_key = _hash_payload(["bool", op, a_hash, b_hash])
                    thumb_name = f"node_{nid}.png"
                    _save_thumb(_mask_to_preview(res_m, (232, 188, 72)), session_dir / thumb_name)
                    outputs[(nid, "mask")] = (c_key, res_m)
                    traces.append(
                        NodeRunTrace(
                            node_id=nid,
                            node_type=node.type,
                            status="ok",
                            duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                            preview_url=f"{session_url_prefix}/{thumb_name}",
                            meta={"op": op},
                        )
                    )

                elif node.type == "layer_composer":
                    img_in = _get_in(nid, "image")
                    if img_in is None:
                        raise ValueError("物理三层组装器未连接「画布基准」图像")
                    i_hash, art = img_in
                    safe_mask = _rasterize_polygon(
                        art.safe_copper_polygon_mm, art.width_px, art.height_px, art.ppmm
                    )
                    mode = str(params.get("mode", "custom_masks"))
                    min_feat = float(params.get("min_feature_mm", 0.18))
                    invert_bw = bool(params.get("invert_bw", False))
                    blk_in = _get_in(nid, "black_mask")
                    gld_in = _get_in(nid, "gold_mask")

                    if mode == "white_color_silk":
                        masks = split_craft_layers(
                            art, CraftPresetId.WHITE_COLOR_SILK, min_feature_mm=min_feat
                        )
                    elif mode == "translucent":
                        masks = split_craft_layers(
                            art, CraftPresetId.CYBER_TRANSLUCENT, min_feature_mm=min_feat
                        )
                    elif mode == "halftone":
                        masks = split_craft_layers(
                            art, CraftPresetId.HALFTONE_RETRO, min_feature_mm=min_feat
                        )
                    elif mode == "five_tone":
                        masks = split_craft_layers(
                            art,
                            CraftPresetId.BLACK_GOLD_ENIG,
                            min_feature_mm=min_feat,
                            gold_strategy=GoldStrategy.TONE_5_LEVEL,
                            tone_thresholds=params.get("tone_thresholds"),
                            invert_bw=invert_bw,
                        )
                    elif mode == "auto_tritone":
                        masks = split_craft_layers(
                            art,
                            CraftPresetId.BLACK_GOLD_ENIG,
                            min_feature_mm=min_feat,
                            gold_strategy=GoldStrategy.AUTO_GOLD,
                            invert_bw=invert_bw,
                        )
                        if gld_in is not None:
                            gm = gld_in[1]
                            if gm.shape != safe_mask.shape:
                                gm = cv2.resize(
                                    gm,
                                    (safe_mask.shape[1], safe_mask.shape[0]),
                                    interpolation=cv2.INTER_NEAREST,
                                )
                            gm = cv2.bitwise_and(gm, safe_mask)
                            masks.solder_mask_open = cv2.bitwise_or(masks.solder_mask_open, gm)
                            masks.copper_mask = cv2.bitwise_or(masks.copper_mask, gm)
                            masks.silkscreen_mask = cv2.bitwise_and(
                                masks.silkscreen_mask, cv2.bitwise_not(masks.solder_mask_open)
                            )
                    else:
                        # Pure DAG composable custom_masks mode!
                        h, w = safe_mask.shape
                        blk = (
                            cv2.resize(blk_in[1], (w, h), interpolation=cv2.INTER_NEAREST)
                            if blk_in is not None
                            else np.zeros((h, w), dtype=np.uint8)
                        )
                        gld = (
                            cv2.resize(gld_in[1], (w, h), interpolation=cv2.INTER_NEAREST)
                            if gld_in is not None
                            else np.zeros((h, w), dtype=np.uint8)
                        )
                        blk = cv2.bitwise_and(blk, safe_mask)
                        gld = cv2.bitwise_and(gld, safe_mask)
                        min_dust = max(4, int(round((min_feat * art.ppmm) ** 2 * 0.25)))
                        blk, _ = _remove_small_components(blk, min_dust)
                        gld, _ = _remove_small_components(gld, min_dust)
                        # Carve black inside solid gold so gold gleams cleanly
                        gld_inner = cv2.erode(gld, np.ones((3, 3), dtype=np.uint8))
                        blk = cv2.bitwise_and(blk, cv2.bitwise_not(gld_inner))
                        silk = cv2.bitwise_and(
                            safe_mask, cv2.bitwise_not(cv2.bitwise_or(blk, gld))
                        )
                        silk, _ = _remove_small_components(silk, min_dust)
                        total_safe = max(1, int(np.count_nonzero(safe_mask)))
                        masks = CraftMasks(
                            preset_id=CraftPresetId.BLACK_GOLD_ENIG,
                            copper_mask=safe_mask.copy(),
                            solder_mask_open=gld,
                            silkscreen_mask=silk,
                            color_silk_rgb=None,
                            dfm_stats=DfmCleanupStats(
                                min_feature_mm=min_feat,
                                detected_input_style="dag_custom_composed",
                                lineart_backend="dag:composable_masks",
                                gold_ratio=round(float(np.count_nonzero(gld)) / total_safe, 4),
                                white_ratio=round(float(np.count_nonzero(silk)) / total_safe, 4),
                                black_ratio=round(float(np.count_nonzero(blk)) / total_safe, 4),
                            ),
                        )
                        if invert_bw:
                            masks = _apply_tri_material_and_text_layers(
                                art, masks, safe_mask, min_feature_mm=min_feat, invert_bw=True
                            )

                    c_key = _hash_payload(
                        [
                            "composer",
                            i_hash,
                            mode,
                            invert_bw,
                            blk_in[0] if blk_in else None,
                            gld_in[0] if gld_in else None,
                        ]
                    )
                    thumb_name = f"node_{nid}.png"
                    _save_thumb(_stack_to_preview(masks), session_dir / thumb_name)
                    outputs[(nid, "stack")] = (c_key, (art, masks))
                    traces.append(
                        NodeRunTrace(
                            node_id=nid,
                            node_type=node.type,
                            status="ok",
                            duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                            preview_url=f"{session_url_prefix}/{thumb_name}",
                            meta={
                                "gold_pct": round(masks.dfm_stats.gold_ratio * 100, 1),
                                "white_pct": round(masks.dfm_stats.white_ratio * 100, 1),
                            },
                        )
                    )

                elif node.type == "nfc_coil":
                    b_in = _get_in(nid, "board")
                    if b_in is None:
                        raise ValueError("NFC 线圈节点未连接「板卡规格」")
                    b_hash, (spec, _) = b_in
                    w_px = max(32, int(round(spec.board.width_mm * ppmm)))
                    h_px = max(32, int(round(spec.board.height_mm * ppmm)))
                    nfc_fields = {
                        k: v for k, v in params.items() if k in NfcAntennaSpec.model_fields
                    }
                    nfc_spec = NfcAntennaSpec(**nfc_fields)
                    nfc = generate_nfc_antenna_design(
                        spec.board.width_mm, spec.board.height_mm, w_px, h_px, ppmm, nfc_spec
                    )
                    c_key = _hash_payload(["nfc_coil", b_hash, nfc_spec.model_dump(mode="json")])
                    thumb_name = f"node_{nid}.png"
                    _save_thumb(
                        _mask_to_preview(nfc.coil_copper_mask, (186, 134, 252)),
                        session_dir / thumb_name,
                    )
                    outputs[(nid, "hardware")] = (c_key, nfc)
                    traces.append(
                        NodeRunTrace(
                            node_id=nid,
                            node_type=node.type,
                            status="ok",
                            duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                            preview_url=f"{session_url_prefix}/{thumb_name}",
                            meta=nfc.telemetry(),
                        )
                    )

                elif node.type == "pcb_output":
                    b_in = _get_in(nid, "board")
                    f_in = _get_in(nid, "front_stack")
                    if b_in is None or f_in is None:
                        raise ValueError("输出节点必须同时连接「板卡规格」和「正面物理层」")
                    _, (spec, pf) = b_in
                    _, (front_art, front_masks) = f_in
                    bk_in = _get_in(nid, "back_stack")
                    back_art, back_masks = bk_in[1] if bk_in is not None else (None, None)
                    hw_in = _get_in(nid, "hardware")
                    hw_telemetry: dict[str, Any] | None = None

                    if hw_in is not None and isinstance(hw_in[1], NfcAntennaDesign):
                        nfc: NfcAntennaDesign = hw_in[1]
                        front_masks, back_art, back_masks = _apply_nfc_hardware_to_stacks(
                            front_art, front_masks, back_art, back_masks, nfc
                        )
                        hw_telemetry = nfc.telemetry()

                    spec.project_name = str(params.get("project_name") or spec.project_name)
                    if params.get("back_label"):
                        spec.back_label_text = str(params.get("back_label"))

                    geom = vectorize_artwork(
                        front_art,
                        front_masks,
                        back_art=back_art,
                        back_masks=back_masks,
                        mirror_back_once=True,
                    )
                    audit_f = audit_artwork_quality(front_art, front_masks, geom)
                    comp_f = analyze_image_complexity(
                        front_art.rgb, front_art.board_mask, spec.preset_id
                    )
                    layer_files = render_studio_layers(
                        geom,
                        spec.preset_id,
                        session_dir,
                        ppmm=ppmm,
                        front_source_rgb=front_art.rgb,
                        back_source_rgb=back_art.rgb if back_art is not None else None,
                        min_feature_mm=spec.min_feature_mm,
                    )

                    build_info: dict[str, Any] | None = None
                    if build_eprj3:
                        previews = render_physical_preview(geom, spec.preset_id, session_dir)
                        runner = LcedaCliRunner()
                        bo = build_native_eprj3(
                            runner, spec, geom, pf, session_dir, preview_paths=previews
                        )
                        ver = bo.verification
                        build_info = {
                            "ok": ver.overall == "PASS",
                            "project_dir": str(bo.eprj3_path.parent),
                            "format_valid": ver.format_valid,
                            "drc_errors": ver.drc.error_count if ver.drc else 0,
                            "zip_name": bo.zip_path.name if bo.zip_path.exists() else None,
                            "checklist_markdown": (
                                bo.order_card_path.read_text(encoding="utf-8")
                                if bo.order_card_path.exists()
                                else ""
                            ),
                            "notes": ver.honest_boundaries,
                        }

                    thumb_name = f"node_{nid}.png"
                    if "front_cutout" in layer_files:
                        _save_thumb(
                            Image.open(layer_files["front_cutout"]), session_dir / thumb_name
                        )

                    outputs[(nid, "pcb")] = ("final", geom)
                    traces.append(
                        NodeRunTrace(
                            node_id=nid,
                            node_type=node.type,
                            status="ok",
                            duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                            preview_url=f"{session_url_prefix}/{thumb_name}",
                            meta={
                                "dfm": audit_f.score,
                                "polys": geom.summary()["front_silk_polys"],
                            },
                        )
                    )
                    final_payload = {
                        "ok": True,
                        "spec": spec.model_dump(mode="json"),
                        "preflight": pf.model_dump(mode="json"),
                        "complexity": asdict(comp_f),
                        "audit": asdict(audit_f),
                        "summary": geom.summary(),
                        "layers": {
                            k: f"{session_url_prefix}/{v.name}" for k, v in layer_files.items()
                        },
                        "hardware_telemetry": hw_telemetry,
                        "build": build_info,
                    }

                else:
                    traces.append(
                        NodeRunTrace(
                            node_id=nid,
                            node_type=node.type,
                            status="skipped",
                            duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                            error=f"未知节点类型: {node.type}",
                        )
                    )
            except Exception as exc:
                traces.append(
                    NodeRunTrace(
                        node_id=nid,
                        node_type=node.type,
                        status="error",
                        duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                        error=str(exc),
                    )
                )
                return {
                    "ok": False,
                    "error": f"节点 [{node.label or node.type}] 执行失败: {exc}",
                    "traces": [t.model_dump(mode="json") for t in traces],
                }

        gc.collect()

    return {
        **final_payload,
        "ok": bool(final_payload.get("ok", False)),
        "traces": [t.model_dump(mode="json") for t in traces],
    }
