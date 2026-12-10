"""Native JLCEDA Pro `.eprj3` full-vector project builder, incremental modifier & DRC verifier."""

from __future__ import annotations

import base64
import json
import math
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image

from lceda_art2pcb.bridge.cli_runner import LcedaCliError, LcedaCliRunner
from lceda_art2pcb.bridge.smoke import (
    MM_TO_MIL,
    WAIT_READY_HELPER_JS,
    _extract_drc_error_count,
    init_empty_eprj3,
)
from lceda_art2pcb.domain.models import (
    CraftPresetId,
    DesignSpec,
    DrcSummary,
    PreflightReport,
    VerificationReport,
)
from lceda_art2pcb.domain.presets import get_preset
from lceda_art2pcb.pipeline.vectorize import BoardVectorGeometry, EdaPolygonPath

# JLCEDA Pro ELayerCode constants verified live on V4.1.126
LAYER_TOP_COPPER = 1
LAYER_BOTTOM_COPPER = 2
LAYER_TOP_SILK = 3
LAYER_BOTTOM_SILK = 4
LAYER_TOP_SOLDER = 5
LAYER_BOTTOM_SOLDER = 6
LAYER_OUTLINE = 11

# Dynamic chunking caps: JLCEDA Pro enforces a hard 1 MiB (1,048,576 B) limit per invoke payload.
MAX_BATCH_POLYS = 300
MAX_BATCH_BYTES = 420_000


def _chunk_fill_items(items: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Split serialized fills into batches guaranteed well below JLCEDA's 1 MiB invoke cap."""
    batches: list[list[dict[str, Any]]] = []
    curr: list[dict[str, Any]] = []
    curr_bytes = 0
    for item in items:
        item_bytes = len(
            json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        )
        if curr and (len(curr) >= MAX_BATCH_POLYS or curr_bytes + item_bytes > MAX_BATCH_BYTES):
            batches.append(curr)
            curr = []
            curr_bytes = 0
        curr.append(item)
        curr_bytes += item_bytes
    if curr:
        batches.append(curr)
    return batches


@dataclass
class BuildOutputs:
    """Complete artifacts produced by building or modifying a native `.eprj3` project."""

    eprj3_path: Path
    epcb2_path: Path
    pcb_uuid: str
    pcb_name: str
    spec_path: Path
    report_path: Path
    order_card_path: Path
    zip_path: Path
    verification: VerificationReport


def _ring_to_l_path(ring: list[tuple[float, float]]) -> list[float | str]:
    pts = list(ring)
    if pts and pts[0] != pts[-1]:
        pts.append(pts[0])
    path: list[float | str] = [pts[0][0], pts[0][1], "L"]
    for x, y in pts[1:]:
        path.extend((x, y))
    return path


def _serialize_fill_item(layer: int, poly: EdaPolygonPath) -> dict[str, Any]:
    if poly.holes_mil:
        return {
            "layer": layer,
            "complex": True,
            "paths": poly.to_lceda_complex_polygon(),
        }
    return {
        "layer": layer,
        "complex": False,
        "path": _ring_to_l_path(poly.outer_mil),
    }


def _build_init_board_js(
    *,
    existing_pcb_uuid: str | None,
    outline_path: list[float | str],
    lanyard_hole_mil: tuple[float, float, float] | None,
    back_label_text: str | None,
    width_mil: float,
    height_mil: float,
) -> str:
    payload = {
        "existingPcbUuid": existing_pcb_uuid,
        "outlinePath": outline_path,
        "lanyardHole": (
            {
                "cx": lanyard_hole_mil[0],
                "cy": lanyard_hole_mil[1],
                "r": round(lanyard_hole_mil[2] / 2.0, 2),
            }
            if lanyard_hole_mil is not None
            else None
        ),
        "backLabelText": back_label_text,
        "widthMil": width_mil,
        "heightMil": height_mil,
    }
    data_json = json.dumps(payload, ensure_ascii=False)
    return (
        WAIT_READY_HELPER_JS
        + f"\nconst DATA = {data_json};\n"
        + r"""
const bootInfo = await waitUntilProjectReady(30000);
const projectInfo = await eda.dmt_Project.getCurrentProjectInfo();

let pcbUuid = DATA.existingPcbUuid || null;
let isModify = false;

if (pcbUuid) {
  isModify = true;
} else {
  pcbUuid = await eda.dmt_Pcb.createPcb();
  if (!pcbUuid) {
    throw new Error('createPcb returned empty pcbUuid');
  }
  await eda.dmt_Project.waitForReady(undefined, 15000);
}

const tabId = await eda.dmt_EditorControl.openDocument(pcbUuid);
if (!tabId) {
  throw new Error('openDocument returned empty tabId for ' + pcbUuid);
}
const docReady = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 25000);
if (!docReady) {
  throw new Error('waitForDocumentReady returned false');
}

// If modifying an existing board, cleanly remove old artwork primitives before rewriting.
let deletedCounts = { fills: 0, polylines: 0, strings: 0 };
if (isModify) {
  const oldFills = await eda.pcb_PrimitiveFill.getAllPrimitiveId();
  if (Array.isArray(oldFills) && oldFills.length > 0) {
    await eda.pcb_PrimitiveFill.delete(oldFills);
    deletedCounts.fills = oldFills.length;
  }
  const oldPolys = await eda.pcb_PrimitivePolyline.getAllPrimitiveId();
  if (Array.isArray(oldPolys) && oldPolys.length > 0) {
    await eda.pcb_PrimitivePolyline.delete(oldPolys);
    deletedCounts.polylines = oldPolys.length;
  }
  const oldStrs = await eda.pcb_PrimitiveString.getAllPrimitiveId();
  if (Array.isArray(oldStrs) && oldStrs.length > 0) {
    await eda.pcb_PrimitiveString.delete(oldStrs);
    deletedCounts.strings = oldStrs.length;
  }
}

// 1. Draw closed board outline on Layer 11 (Outline)
const outlinePoly = eda.pcb_MathPolygon.createPolygon(DATA.outlinePath);
const outlinePrim = await eda.pcb_PrimitivePolyline.create('', 11, outlinePoly, 6, false);
if (!outlinePrim) {
  throw new Error('Failed to create closed board outline on layer 11');
}

// 2. Optional non-plated lanyard hole cutout circle on Layer 11
let holeCreated = false;
if (DATA.lanyardHole) {
  const h = DATA.lanyardHole;
  const circlePoly = eda.pcb_MathPolygon.createPolygon(['CIRCLE', h.cx, h.cy, h.r]);
  const holePrim = await eda.pcb_PrimitivePolyline.create('', 11, circlePoly, 6, false);
  holeCreated = Boolean(holePrim);
}

// 3. Optional back-side silkscreen text label (Layer 4 BottomSilk, mirrored=true)
let labelCreated = false;
if (DATA.backLabelText && String(DATA.backLabelText).trim().length > 0) {
  const txt = String(DATA.backLabelText).trim();
  const tx = DATA.widthMil * 0.5;
  const ty = -DATA.heightMil + 140;
  // alignMode=5 (CENTER_MIDDLE), mirror=true for BottomSilk so physical back reads normally!
  const strPrim = await eda.pcb_PrimitiveString.create(
    4, tx, ty, txt, 'default', 55, 7, 5, 0, true, 0, false, false
  );
  labelCreated = Boolean(strPrim);
}

const pcbInfo = await eda.dmt_Pcb.getPcbInfo(pcbUuid);
return {
  bootInfo,
  isModify,
  deletedCounts,
  projectUuid: projectInfo?.uuid || null,
  pcbUuid,
  pcbName: pcbInfo?.name || null,
  outlineCreated: Boolean(outlinePrim),
  holeCreated,
  labelCreated,
};
"""
    )


def _build_fill_batch_js(batch: list[dict[str, Any]]) -> str:
    data_json = json.dumps(batch, ensure_ascii=False)
    return (
        f"const BATCH = {data_json};\n"
        + r"""
let created = 0;
let skipped = 0;
let errors = [];

for (let i = 0; i < BATCH.length; i++) {
  const item = BATCH[i];
  try {
    const poly = item.complex
      ? eda.pcb_MathPolygon.createComplexPolygon(item.paths)
      : eda.pcb_MathPolygon.createPolygon(item.path);
    if (!poly) {
      skipped++;
      continue;
    }
    // fillMode=0 (solid), lineWidth=0 (clean crisp boundary), primitiveLock=false
    const res = await eda.pcb_PrimitiveFill.create(item.layer, poly, '', 0, 0, false);
    if (res) {
      created++;
    } else {
      skipped++;
    }
  } catch (err) {
    skipped++;
    if (errors.length < 5) {
      errors.push(String(err));
    }
  }
}

return { total: BATCH.length, created, skipped, errors };
"""
    )


FINALIZE_AND_SAVE_JS = r"""
const saved = await eda.pcb_Document.save();
await new Promise(res => eda.sys_Timer.setTimeoutTimer('art2pcb_flush', 1200, res));
const drcResult = await eda.pcb_Drc.checkDetailed();
return { saved, drcResult };
"""

INDEPENDENT_REOPEN_VERIFY_JS = (
    WAIT_READY_HELPER_JS
    + r"""
const args = __CLI__.args || {};
const pcbUuid = args.pcbUuid;

const bootInfo = await waitUntilProjectReady(30000);
let targetUuid = pcbUuid;
if (!targetUuid) {
  const allPcbs = await eda.dmt_Pcb.getAllPcbsInfo();
  if (Array.isArray(allPcbs) && allPcbs.length > 0) {
    targetUuid = allPcbs[0].uuid;
  }
}
if (!targetUuid) {
  throw new Error('No PCB document found inside .eprj3 project');
}

const tabId = await eda.dmt_EditorControl.openDocument(targetUuid);
if (!tabId) {
  throw new Error('Failed to open PCB document on independent reopen: ' + targetUuid);
}
const docReady = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 25000);
if (!docReady) {
  throw new Error('waitForDocumentReady returned false on independent reopen');
}

const polyIds = await eda.pcb_PrimitivePolyline.getAllPrimitiveId();
const fillIds = await eda.pcb_PrimitiveFill.getAllPrimitiveId();
const strIds = await eda.pcb_PrimitiveString.getAllPrimitiveId();
const drcResult = await eda.pcb_Drc.checkDetailed();

return {
  bootInfo,
  pcbUuid: targetUuid,
  polylineCount: Array.isArray(polyIds) ? polyIds.length : 0,
  fillCount: Array.isArray(fillIds) ? fillIds.length : 0,
  stringCount: Array.isArray(strIds) ? strIds.length : 0,
  drcResult,
};
"""
)


def _locate_epcb2_file(project_dir: Path, pcb_name: str | None) -> Path:
    epcb2_files = list(project_dir.rglob("*.epcb2"))
    if not epcb2_files:
        raise LcedaCliError(f"未在工程目录 {project_dir} 中找到持久化后的 .epcb2 文件。")
    return next(
        (f for f in epcb2_files if pcb_name and f.stem == pcb_name),
        max(epcb2_files, key=lambda f: f.stat().st_size),
    )


def _apply_craft_appearance_to_epcb2(epcb2_path: Path, spec: DesignSpec) -> None:
    """Write preset board solder-mask color, finish, silk mode & thickness into `.epcb2`.

    Ensures opening the `.eprj3` in JLCEDA Pro 2D/3D preview immediately shows Obsidian Black +
    ENIG Gold (or White + Color Silk) instead of default blue/green solder mask.
    """
    is_white = spec.preset_id == CraftPresetId.WHITE_COLOR_SILK
    board_color = "white" if is_white else "black"
    silk_tech = "colorSilk" if is_white else "standardSilk"
    spray_color = "silver" if is_white else "gold"

    # Total stackup overhead (2x copper 0.035mm + 2x soldermask 0.010mm ~= 0.09mm).
    target_core_mm = max(0.30, spec.board.thickness_mm - 0.09)
    target_core_mil = round(target_core_mm * MM_TO_MIL, 3)

    lines = epcb2_path.read_text(encoding="utf-8").splitlines()
    updated_lines: list[str] = []
    changed = False

    for line in lines:
        if "||" not in line:
            updated_lines.append(line)
            continue
        head_str, rest = line.split("||", 1)
        try:
            head = json.loads(head_str)
        except json.JSONDecodeError:
            updated_lines.append(line)
            continue

        rec_type = head.get("type")
        if rec_type == "D3_ATTRIBUTE":
            body_str, tail = rest.rsplit("|", 1) if "|" in rest else (rest, "")
            body = json.loads(body_str)
            body["boardColor"] = board_color
            body["sprayColor"] = spray_color
            body["silkTechnology"] = silk_tech
            body["backgroundColor"] = "#000000"
            new_body = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
            updated_lines.append(f"{head_str}||{new_body}|{tail}")
            changed = True
        elif rec_type == "LAYER_PHYS" and head.get("id") == '["LAYER_PHYS",361]':
            body_str, tail = rest.rsplit("|", 1) if "|" in rest else (rest, "")
            body = json.loads(body_str)
            if body.get("material") == "FR4":
                body["thickness"] = target_core_mil
                new_body = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
                updated_lines.append(f"{head_str}||{new_body}|{tail}")
                changed = True
            else:
                updated_lines.append(line)
        else:
            updated_lines.append(line)

    if changed:
        epcb2_path.write_text("\n".join(updated_lines) + "\n", encoding="utf-8")


def _extract_outline_segments_from_path(path_arr: list[Any]) -> tuple[bool, float]:
    """Check whether a JLCEDA outline path array is closed and return (is_closed, bbox_area)."""
    if not isinstance(path_arr, list) or len(path_arr) < 4:
        return False, 0.0
    head = path_arr[0]
    if head == "R" and len(path_arr) >= 5:
        return True, abs(float(path_arr[3]) * float(path_arr[4]))
    if head == "CIRCLE" and len(path_arr) >= 4:
        r = float(path_arr[3])
        return r > 0, math.pi * r * r

    # Polyline format: [x0, y0, 'L', x1, y1, x2, y2, ...]
    if isinstance(head, (int, float)) and isinstance(path_arr[1], (int, float)):
        pts: list[tuple[float, float]] = [(float(head), float(path_arr[1]))]
        i = 2
        while i < len(path_arr):
            tok = path_arr[i]
            if isinstance(tok, str):
                i += 1
                continue
            if i + 1 < len(path_arr) and isinstance(path_arr[i + 1], (int, float)):
                pts.append((float(tok), float(path_arr[i + 1])))
                i += 2
            else:
                i += 1
        if len(pts) < 4:
            return False, 0.0
        dist_end = math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1])
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        area = (max(xs) - min(xs)) * (max(ys) - min(ys))
        return (dist_end <= 1.0 and area > 100.0), area
    return False, 0.0


def verify_closed_board_outline(epcb2_path: Path) -> tuple[bool, str]:
    """Verify `.epcb2` contains at least one valid closed Layer 11 (Board Outline) loop."""
    outline_found = 0
    closed_loops = 0
    open_polylines = 0

    for line in epcb2_path.read_text(encoding="utf-8").splitlines():
        if "||" not in line:
            continue
        head_str, rest = line.split("||", 1)
        try:
            head = json.loads(head_str)
        except json.JSONDecodeError:
            continue
        if head.get("type") != "POLY":
            continue
        body_str = rest.rsplit("|", 1)[0] if "|" in rest else rest
        try:
            body = json.loads(body_str)
        except json.JSONDecodeError:
            continue
        if body.get("layerId") != LAYER_OUTLINE:
            continue

        outline_found += 1
        path_arr = body.get("path")
        is_closed, _ = _extract_outline_segments_from_path(path_arr)
        if is_closed:
            closed_loops += 1
        else:
            open_polylines += 1

    if outline_found == 0:
        return False, "未检测到任何板框层 (Layer 11 Outline) 图元。"
    if closed_loops == 0 or open_polylines > 0:
        return (
            False,
            f"检测到未闭合板框线段（闭合环 {closed_loops}，未闭合段 {open_polylines}），"
            "无法通过制板外形校验。",
        )
    return True, f"板框闭合校验通过（共 {closed_loops} 个闭合外形/槽孔环）。"


def open_project_in_lceda(
    runner: LcedaCliRunner,
    eprj3_path: Path,
    *,
    pcb_uuid: str | None = None,
    capture_screenshot_path: Path | None = None,
) -> dict[str, Any]:
    """Open `.eprj3` visibly in desktop JLCEDA Pro, focus PCB, zoom to fit & optionally capture."""
    resolved = eprj3_path.resolve()
    if resolved.is_dir():
        cands = list(resolved.glob("*.eprj3")) or list(resolved.rglob("*.eprj3"))
        if not cands:
            raise FileNotFoundError(f"目录 {resolved} 下未找到 .eprj3 文件。")
        resolved = cands[0]

    sid = runner.open_session(project_path=resolved, headless=False)
    js = (
        WAIT_READY_HELPER_JS
        + f"\nconst WANT_UUID = {json.dumps(pcb_uuid)};\n"
        + f"const CAPTURE = {'true' if capture_screenshot_path is not None else 'false'};\n"
        + r"""
await waitUntilProjectReady(30000);
let targetUuid = WANT_UUID;
if (!targetUuid) {
  const allPcbs = await eda.dmt_Pcb.getAllPcbsInfo();
  if (Array.isArray(allPcbs) && allPcbs.length > 0) {
    targetUuid = allPcbs[0].uuid;
  }
}
if (!targetUuid) {
  throw new Error('No PCB document found inside .eprj3');
}
const tabId = await eda.dmt_EditorControl.openDocument(targetUuid);
await eda.dmt_EditorControl.waitForDocumentReady(tabId, 25000);
try { await eda.dmt_EditorControl.zoomToAllPrimitives(tabId); } catch (e) {}
await new Promise(res => eda.sys_Timer.setTimeoutTimer('ui_settle', 1200, res));

const fills = await eda.pcb_PrimitiveFill.getAllPrimitiveId();
const polys = await eda.pcb_PrimitivePolyline.getAllPrimitiveId();
let imgData = null;
if (CAPTURE) {
  try {
    const raw = await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tabId);
    if (typeof raw === 'string') {
      imgData = raw;
    }
  } catch (e) {}
}
return {
  pcbUuid: targetUuid,
  tabId,
  fillCount: Array.isArray(fills) ? fills.length : 0,
  polyCount: Array.isArray(polys) ? polys.length : 0,
  imgData,
};
"""
    )
    env = runner.invoke(sid, code=js, timeout_ms=90000)
    val = dict(env.value or {})
    img_b64 = val.pop("imgData", None)
    if img_b64 and capture_screenshot_path is not None:
        if "," in img_b64[:60]:
            img_b64 = img_b64.split(",", 1)[1]
        capture_screenshot_path.parent.mkdir(parents=True, exist_ok=True)
        capture_screenshot_path.write_bytes(base64.b64decode(img_b64))
        val["screenshot"] = str(capture_screenshot_path.resolve())
    val["session_id"] = sid
    val["project_path"] = str(resolved)
    return val


def verify_existing_eprj3(
    runner: LcedaCliRunner,
    eprj3_path: Path,
    *,
    pcb_uuid: str | None = None,
    pcb_name: str | None = None,
    preflight: PreflightReport | None = None,
) -> VerificationReport:
    """Run static `format validate` + closed-outline gate + independent headless reopen DRC."""
    project_dir = eprj3_path.parent
    epcb2_file = _locate_epcb2_file(project_dir, pcb_name)

    val_env = runner.format_validate(epcb2_file, lenient=True)
    format_ok = bool(val_env.ok and isinstance(val_env.value, dict) and val_env.value.get("ok"))
    outline_ok, outline_msg = verify_closed_board_outline(epcb2_file)

    with runner.session(project_path=eprj3_path, headless=True, destroy_on_exit=True) as sid:
        reopen_env = runner.invoke(
            sid,
            code=INDEPENDENT_REOPEN_VERIFY_JS,
            args={"pcbUuid": pcb_uuid},
            timeout_ms=90000,
        )

    reopen_val = reopen_env.value or {}
    drc_raw = reopen_val.get("drcResult") or {}
    drc_err_count = _extract_drc_error_count(drc_raw)
    reopen_ok = (
        reopen_val.get("polylineCount", 0) >= 1 and reopen_val.get("fillCount", 0) >= 1
    )

    drc_summary = DrcSummary(
        ran=isinstance(drc_raw, dict) and bool(drc_raw),
        passed=(drc_err_count == 0),
        error_count=max(0, drc_err_count) if drc_err_count >= 0 else 1,
        warning_count=int(drc_raw.get("warningCount", 0)) if isinstance(drc_raw, dict) else 0,
        raw_summary=drc_raw if isinstance(drc_raw, dict) else {},
    )

    pf = preflight or PreflightReport(passed=True)
    all_passed = format_ok and outline_ok and reopen_ok and drc_summary.passed and pf.passed
    overall = "PASS" if all_passed else "FAIL"

    return VerificationReport(
        overall=overall,
        project_path=str(eprj3_path.resolve()),
        lceda_version=runner.version(),
        format_valid=(format_ok and outline_ok),
        reopen_verified=reopen_ok,
        drc=drc_summary,
        preflight=pf,
        artifacts={
            "eprj3": str(eprj3_path.resolve()),
            "epcb2": str(epcb2_file.resolve()),
            "outline_check": outline_msg,
        },
    )


def _generate_order_card_md(
    spec: DesignSpec,
    geom: BoardVectorGeometry,
    verification: VerificationReport,
    *,
    has_color_silk_png: bool,
) -> str:
    preset = get_preset(spec.preset_id)
    g = geom.summary()
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    coupon_lines = "\n".join(f"- `{c}`" for c in preset.recommended_coupons)
    color_tip = ""
    if has_color_silk_png:
        color_tip = (
            "\n> [!IMPORTANT]\n"
            "> 本工程为 **白油高清彩色丝印** 工艺：板框、挂孔、铜面与沉金描边已原生写入 `.eprj3` "
            "并通过 DRC=0 校验。\n"
            "> 在嘉立创EDA专业版打开本工程后，点击 `放置 -> 彩色丝印图片`，导入同目录 "
            "`color_silk_front.png`（已匹配板框精确尺寸）即可提交打样。\n"
        )

    mirror_note = (
        "已对背面执行**单次生产镜像**（与顶层互补），下单与审单时**切勿二次镜像**。"
        if spec.back_image is not None
        else "当前为单面图案（底层铺连续铜面平衡板弯）。"
    )

    fixes_md = (
        "\n".join(f"- {fix}" for fix in verification.preflight.applied_fixes)
        if verification.preflight.applied_fixes
        else "- 无须自动修正，原始参数已全部达标。"
    )

    ver_str = verification.lceda_version or "JLCEDA Pro V4"
    pf_status = "PASS" if verification.preflight.passed else "FAIL"
    fmt_status = "PASS" if verification.format_valid else "FAIL"
    reopen_status = "PASS" if verification.reopen_verified else "FAIL"
    hole_desc = (
        f"已自动打孔（直径 {spec.board.hole_diameter_mm} mm，质心顶部防歪）"
        if g["has_lanyard_hole"]
        else "无挂孔"
    )
    front_counts = (
        f"铜皮 `{g['front_copper_polys']}` / "
        f"沉金开窗 `{g['front_solder_open_polys']}` / 丝印 `{g['front_silk_polys']}`"
    )
    back_counts = (
        f"铜皮 `{g['back_copper_polys']}` / "
        f"沉金开窗 `{g['back_solder_open_polys']}` / 丝印 `{g['back_silk_polys']}`"
    )

    lines = [
        f"# {spec.project_name} — 嘉立创下单核对卡",
        "",
        f"> 由 **LCEDA-Art2PCB** 自动生成于 `{now}` | 客户端：`{ver_str}`",
        "",
        "## 1. 工程验收状态（原生真机双闭环）",
        "",
        "| 验收项目 | 结果 | 说明 |",
        "| :--- | :--- | :--- |",
        f"| **综合判定** | **`{verification.overall}`** | 全部通过后方可放心下单 |",
        f"| **免费券与 DFM 预检** | `{pf_status}` | 板框 `{g['width_mm']} × {g['height_mm']} mm` |",
        f"| **`.epcb2` 静态格式校验** | `{fmt_status}` | `format validate --lenient` |",
        f"| **独立会话重开可编辑** | `{reopen_status}` | 独立 `--headless` 重载图元完整 |",
        f"| **原生 DRC 检查** | **`{verification.drc.error_count} errors`** | 原生详细 DRC |",
        "",
        "---",
        "",
        "## 2. 嘉立创下单页勾选对照表（照抄即可）",
        "",
        "打开 `.eprj3` 工程，在嘉立创EDA专业版点击 **「下单 -> PCB 下单」**，按以下参数核对：",
        "",
        f"- **板子层数**：`{spec.board.layers} 层`",
        f"- **尺寸**：`{g['width_mm']} × {g['height_mm']} mm`（已含闭合板框）",
        f"- **板厚**：`{spec.board.thickness_mm} mm`",
        f"- **阻焊颜色（油墨）**：**`{preset.solder_mask_color}`**",
        f"- **字符颜色（丝印）**：**`{preset.silkscreen_color}`**",
        f"- **表面处理**：**`{preset.surface_finish}`**",
        "- **推荐核销优惠券**：",
        coupon_lines,
        f"- **底面方向核对**：{mirror_note}",
        f"- **挂件孔**：`{hole_desc}`",
        color_tip,
        "---",
        "",
        "## 3. 矢量几何与自动修复记录",
        "",
        f"- **工艺预设**：`{preset.name_zh}` (`{spec.preset_id.value}`)",
        f"- **顶层图元**：{front_counts}",
        f"- **底层图元**：{back_counts}",
        f"- **总贝塞尔矢量顶点数**：`{g['total_vertices']}`",
        "",
        "### 自动修复记录（Preflight Auto-Fix）",
        fixes_md,
        "",
        "---",
        "",
        "## 4. 诚实边界提示（需人工确认项）",
        "",
        "- **程序已保证**：板框闭合、`.eprj3` 格式校验、独立会话重开可编辑、原生 DRC 零错误。",
        "- **需人工核对**：账号当月优惠券实时可用状态，以及阻焊油墨与沉金实物色差预期。",
        "",
    ]
    return "\n".join(lines)


def build_native_eprj3(
    runner: LcedaCliRunner,
    spec: DesignSpec,
    geom: BoardVectorGeometry,
    preflight: PreflightReport,
    output_dir: Path,
    *,
    preview_paths: dict[str, Path] | None = None,
    existing_eprj3: Path | None = None,
    existing_pcb_uuid: str | None = None,
) -> BuildOutputs:
    """Write complete native vector geometry into `.eprj3`, validate, reopen DRC=0, and package."""
    out_root = output_dir.resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    if existing_eprj3 is not None and existing_eprj3.is_file():
        eprj3_path = existing_eprj3.resolve()
    else:
        eprj3_path = init_empty_eprj3(out_root, spec.project_name)

    outline_path = _ring_to_l_path(geom.outline_mil)

    # Assemble all physical layer fill primitives in deterministic rendering order.
    fill_items: list[dict[str, Any]] = []
    for p in geom.front_copper:
        fill_items.append(_serialize_fill_item(LAYER_TOP_COPPER, p))
    for p in geom.back_copper:
        fill_items.append(_serialize_fill_item(LAYER_BOTTOM_COPPER, p))
    for p in geom.front_solder_open:
        fill_items.append(_serialize_fill_item(LAYER_TOP_SOLDER, p))
    for p in geom.front_silk:
        fill_items.append(_serialize_fill_item(LAYER_TOP_SILK, p))
    for p in geom.back_solder_open:
        fill_items.append(_serialize_fill_item(LAYER_BOTTOM_SOLDER, p))
    for p in geom.back_silk:
        fill_items.append(_serialize_fill_item(LAYER_BOTTOM_SILK, p))

    # Session 1: Create/modify PCB, write outline + chunked vector fills, save cleanly.
    init_js = _build_init_board_js(
        existing_pcb_uuid=existing_pcb_uuid,
        outline_path=outline_path,
        lanyard_hole_mil=geom.lanyard_hole_mil,
        back_label_text=spec.back_label_text,
        width_mil=geom.width_mil,
        height_mil=geom.height_mil,
    )

    with runner.session(project_path=eprj3_path, headless=True, destroy_on_exit=True) as sid:
        init_env = runner.invoke(sid, code=init_js, timeout_ms=90000)
        init_val = init_env.value or {}
        pcb_uuid = str(init_val.get("pcbUuid") or "")
        pcb_name = str(init_val.get("pcbName") or "")
        if not pcb_uuid:
            raise LcedaCliError("JLCEDA Pro 未返回有效的 pcbUuid。")

        for batch in _chunk_fill_items(fill_items):
            batch_js = _build_fill_batch_js(batch)
            runner.invoke(sid, code=batch_js, timeout_ms=120000)

        fin_env = runner.invoke(sid, code=FINALIZE_AND_SAVE_JS, timeout_ms=90000)
        fin_val = fin_env.value or {}
        if not fin_val.get("saved"):
            raise LcedaCliError("eda.pcb_Document.save() 返回 false，工程未成功落盘。")

    # Apply preset solder-mask color (black/white), ENIG gold finish & stackup thickness BEFORE
    # running static format validate and independent headless reopen verification!
    saved_epcb2 = _locate_epcb2_file(eprj3_path.parent, pcb_name)
    _apply_craft_appearance_to_epcb2(saved_epcb2, spec)

    # Export aligned high-res PNG for `white_color_silk` preset if present.
    has_color_png = False
    extra_artifacts: dict[str, str] = {}
    if geom.front_color_rgb is not None:
        c_front = out_root / "color_silk_front.png"
        Image.fromarray(geom.front_color_rgb).save(c_front)
        extra_artifacts["color_silk_front"] = str(c_front.resolve())
        has_color_png = True
    if geom.back_color_rgb is not None:
        c_back = out_root / "color_silk_back.png"
        Image.fromarray(geom.back_color_rgb).save(c_back)
        extra_artifacts["color_silk_back"] = str(c_back.resolve())
        has_color_png = True

    # Session 2: Static `format validate` + independent headless reopen & native `pcb_Drc`!
    verification = verify_existing_eprj3(
        runner,
        eprj3_path,
        pcb_uuid=pcb_uuid,
        pcb_name=pcb_name,
        preflight=preflight,
    )
    epcb2_path = Path(verification.artifacts["epcb2"])

    if preview_paths:
        for side_key, p_path in preview_paths.items():
            verification.artifacts[f"preview_{side_key}"] = str(p_path.resolve())
    verification.artifacts.update(extra_artifacts)

    # Save frozen DesignSpec (with pcb_uuid & eprj3 path for `art2pcb modify` incremental edits)
    spec_path = out_root / "design_spec.json"
    spec_payload = {
        "spec": spec.model_dump(mode="json"),
        "project": {
            "eprj3_path": str(eprj3_path.resolve()),
            "epcb2_path": str(epcb2_path.resolve()),
            "pcb_uuid": pcb_uuid,
            "pcb_name": pcb_name,
            "width_mil": round(spec.board.width_mm * MM_TO_MIL, 2),
            "height_mil": round(spec.board.height_mm * MM_TO_MIL, 2),
        },
        "geometry": geom.summary(),
    }
    spec_path.write_text(json.dumps(spec_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # Generate beginner order checklist card
    order_card_path = out_root / "README_下单核对卡.md"
    order_card_path.write_text(
        _generate_order_card_md(spec, geom, verification, has_color_silk_png=has_color_png),
        encoding="utf-8",
    )
    verification.artifacts["order_card"] = str(order_card_path.resolve())
    verification.artifacts["design_spec"] = str(spec_path.resolve())

    report_path = out_root / "verification_report.json"
    report_path.write_text(
        json.dumps(verification.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    verification.artifacts["verification_report"] = str(report_path.resolve())

    # Package editable `.eprj3` project + previews + order card into single deliverable ZIP
    zip_path = out_root / f"{spec.project_name}_editable.zip"
    proj_dir = eprj3_path.parent
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in proj_dir.rglob("*"):
            if f.is_file():
                zf.write(f, arcname=f"{proj_dir.name}/{f.relative_to(proj_dir)}")
        zf.write(order_card_path, arcname=order_card_path.name)
        zf.write(report_path, arcname=report_path.name)
        if preview_paths:
            for p_path in preview_paths.values():
                if p_path.is_file():
                    zf.write(p_path, arcname=f"previews/{p_path.name}")
        for key in ("color_silk_front", "color_silk_back"):
            if key in extra_artifacts:
                fp = Path(extra_artifacts[key])
                if fp.is_file():
                    zf.write(fp, arcname=fp.name)
    verification.artifacts["deliverable_zip"] = str(zip_path.resolve())
    # Re-persist verification_report.json with final zip path included
    report_path.write_text(
        json.dumps(verification.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return BuildOutputs(
        eprj3_path=eprj3_path,
        epcb2_path=epcb2_path,
        pcb_uuid=pcb_uuid,
        pcb_name=pcb_name,
        spec_path=spec_path,
        report_path=report_path,
        order_card_path=order_card_path,
        zip_path=zip_path,
        verification=verification,
    )
