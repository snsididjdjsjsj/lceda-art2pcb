"""Phase 0 live headless smoke test for JLCEDA Pro V4 CLI + .eprj3 + DRC."""

from __future__ import annotations

import json
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any

from lceda_art2pcb.bridge.cli_runner import LcedaCliError, LcedaCliRunner

# 1 mm = 39.37007874 mil (JLCEDA Pro PCB internal unit is 1 mil)
MM_TO_MIL = 1000.0 / 25.4

WAIT_READY_HELPER_JS = r"""
async function waitUntilProjectReady(maxWaitMs = 20000) {
  const start = Date.now();
  let lastState = 'unknown';
  while (Date.now() - start < maxWaitMs) {
    lastState = await eda.dmt_Project.getReadyState();
    if (lastState === 'ready') {
      await eda.dmt_Project.waitForReady(undefined, 15000);
      return { ready: true, state: lastState, elapsedMs: Date.now() - start };
    }
    if (lastState === 'failed') {
      throw new Error('Project failed to load (state=failed)');
    }
    await new Promise(res => eda.sys_Timer.setTimeoutTimer('wait_' + Math.random(), 500, res));
  }
  throw new Error('Timed out waiting for project ready; lastState=' + lastState);
}
"""


def init_empty_eprj3(target_dir: Path, project_name: str) -> Path:
    """Create a clean, valid empty `.eprj3` folder project manifest on disk."""
    proj_dir = target_dir / project_name
    proj_dir.mkdir(parents=True, exist_ok=True)
    eprj3_file = proj_dir / f"{project_name}.eprj3"
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    owner_uuid = secrets.token_hex(16)
    manifest = {
        "name": project_name,
        "owner_uuid": owner_uuid,
        "creator_uuid": owner_uuid,
        "created_at": now,
        "updated_at": now,
        "modifier_uuid": owner_uuid,
        "content": "",
        "archive": False,
        "cbb_project": 0,
        "thumb": "",
        "ticket": 1,
        "g_ticket": 1,
        "boards": [],
        "block_symbol_attrs_groups": {},
        "default_sheet": "",
        "branch_uuid": "",
        "pcb_count": 0,
        "format": "folder",
    }
    eprj3_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return eprj3_file


DRAW_IN_PROJECT_JS = (
    WAIT_READY_HELPER_JS
    + r"""
const args = __CLI__.args || {};
const wMil = args.widthMil || 2000;
const hMil = args.heightMil || 1200;
const rMil = args.radiusMil || 60;

// 1. Wait until headless renderer finishes booting & loading the project
const bootInfo = await waitUntilProjectReady(25000);
const projectInfo = await eda.dmt_Project.getCurrentProjectInfo();

// 2. Create a Board (auto-links a fresh PCB) or create a standalone PCB
const pcbUuid = await eda.dmt_Pcb.createPcb();
if (!pcbUuid) {
  throw new Error('createPcb returned undefined');
}
await eda.dmt_Project.waitForReady(undefined, 15000);

const tabId = await eda.dmt_EditorControl.openDocument(pcbUuid);
if (!tabId) {
  throw new Error('openDocument returned empty tabId');
}
const docReady = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 20000);
if (!docReady) {
  throw new Error('waitForDocumentReady returned false');
}

// 3. Draw closed rounded-rect board outline on layer 11 (Outline)
const outlinePoly = eda.pcb_MathPolygon.createPolygon(['R', 0, 0, wMil, hMil, 0, rMil]);
const outlinePrim = await eda.pcb_PrimitivePolyline.create('', 11, outlinePoly, 10, false);

// 3. Draw sample ENIG artwork rectangle strictly inside the board outline.
// Note: in JLCEDA Pro PCB canvas, Y increases upward and ['R', x, y, w, h] extends
// from top-left (x, y) downward to y - h.
const artPoly = eda.pcb_MathPolygon.createPolygon(['R', 200, -200, wMil - 400, hMil - 400, 0, 40]);
const copperFill = await eda.pcb_PrimitiveFill.create(1, artPoly, '', 0, 10, false);
const maskFill = await eda.pcb_PrimitiveFill.create(5, artPoly, '', 0, 10, false);

// 4. Draw sample silkscreen text on TopSilk (3), alignMode=2 (LEFT_MIDDLE)
const titleText = await eda.pcb_PrimitiveString.create(
  3,
  260,
  -hMil / 2,
  'LCEDA-Art2PCB',
  'default',
  60,
  8,
  2,
  0,
  false,
  0,
  false,
  false,
);

const pcbInfo = await eda.dmt_Pcb.getPcbInfo(pcbUuid);

// 6. Save PCB document to .eprj3 disk folder
const saved = await eda.pcb_Document.save();
await new Promise(res => eda.sys_Timer.setTimeoutTimer('save_flush', 1000, res));

// 7. Run native detailed DRC check
const drcResult = await eda.pcb_Drc.checkDetailed();

return {
  bootInfo,
  projectUuid: projectInfo?.uuid || null,
  pcbUuid,
  pcbName: pcbInfo?.name || null,
  tabId,
  outlineId: outlinePrim?.getState_PrimitiveId?.() || null,
  copperFillId: copperFill?.getState_PrimitiveId?.() || null,
  maskFillId: maskFill?.getState_PrimitiveId?.() || null,
  titleTextId: titleText?.getState_PrimitiveId?.() || null,
  saved,
  drcResult,
};
"""
)

REOPEN_VERIFY_JS = (
    WAIT_READY_HELPER_JS
    + r"""
const args = __CLI__.args || {};
const pcbUuid = args.pcbUuid;

const bootInfo = await waitUntilProjectReady(25000);
const tabId = await eda.dmt_EditorControl.openDocument(pcbUuid);
if (!tabId) {
  throw new Error('Failed to open PCB document on reopen: ' + pcbUuid);
}
const docReady = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 20000);
if (!docReady) {
  throw new Error('Document not ready on reopen');
}

const polyIds = await eda.pcb_PrimitivePolyline.getAllPrimitiveId();
const fillIds = await eda.pcb_PrimitiveFill.getAllPrimitiveId();
const strIds = await eda.pcb_PrimitiveString.getAllPrimitiveId();
const drcResult = await eda.pcb_Drc.checkDetailed();

return {
  bootInfo,
  polylineCount: Array.isArray(polyIds) ? polyIds.length : 0,
  fillCount: Array.isArray(fillIds) ? fillIds.length : 0,
  stringCount: Array.isArray(strIds) ? strIds.length : 0,
  drcResult,
};
"""
)


def _extract_drc_error_count(drc_result: Any) -> int:
    if not isinstance(drc_result, dict):
        return -1
    if isinstance(drc_result.get("totalCount"), int):
        return drc_result["totalCount"]
    if isinstance(drc_result.get("errorCount"), int):
        return drc_result["errorCount"]
    violations = drc_result.get("violations") or drc_result.get("errors")
    if isinstance(violations, list):
        return len(violations)
    if drc_result.get("state") == "passed" or drc_result.get("passed") is True:
        return 0
    return -1


def run_headless_smoke_test(
    runner: LcedaCliRunner,
    *,
    work_dir: Path | None = None,
    project_name: str = "Art2PCB_Phase0_Smoke",
    width_mm: float = 50.0,
    height_mm: float = 30.0,
) -> dict[str, Any]:
    """Run an end-to-end headless create -> save -> format validate -> reopen DRC test."""
    base_work = (work_dir or Path("work") / "smoke").resolve()
    eprj3_path = init_empty_eprj3(base_work, project_name)

    result: dict[str, Any] = {
        "client_version": runner.version(),
        "project_path": str(eprj3_path),
        "create_phase": None,
        "format_validate": None,
        "reopen_phase": None,
        "overall": "FAIL",
    }

    # Session 1: Open local .eprj3 headless, wait for ready, draw primitives, save, run DRC
    with runner.session(project_path=eprj3_path, headless=True, destroy_on_exit=True) as sid:
        create_env = runner.invoke(
            sid,
            code=DRAW_IN_PROJECT_JS,
            args={
                "widthMil": round(width_mm * MM_TO_MIL, 2),
                "heightMil": round(height_mm * MM_TO_MIL, 2),
                "radiusMil": round(1.5 * MM_TO_MIL, 2),
            },
            timeout_ms=60000,
        )
        result["create_phase"] = create_env.value

    create_val = result["create_phase"] or {}
    pcb_uuid = create_val.get("pcbUuid")
    if not create_val.get("saved"):
        raise LcedaCliError("PCB save returned false during smoke test")

    # Static format gate: validate generated .epcb2 record stream on disk
    # Note: top-level ok may be true while nested value.ok is false!
    pcb_name = create_val.get("pcbName")
    epcb2_files = list(eprj3_path.parent.rglob("*.epcb2"))
    if not epcb2_files:
        raise LcedaCliError(f"No .epcb2 file persisted under {eprj3_path.parent}")

    epcb2_file = next(
        (f for f in epcb2_files if pcb_name and f.stem == pcb_name),
        max(epcb2_files, key=lambda f: f.stat().st_size),
    )
    # Use lenient=True because JLCEDA Pro's own default PREFERENCE/PRIMITIVE
    # boilerplate omits optional fields flagged by strict schema mode.
    val_env = runner.format_validate(epcb2_file, lenient=True)
    nested_ok = bool(val_env.ok and isinstance(val_env.value, dict) and val_env.value.get("ok"))
    result["format_validate"] = {
        "file": str(epcb2_file),
        "ok": nested_ok,
        "value": val_env.value,
        "error": val_env.error,
    }

    # Session 2: Independent headless reopen to verify persistence & native DRC
    with runner.session(project_path=eprj3_path, headless=True, destroy_on_exit=True) as sid2:
        reopen_env = runner.invoke(
            sid2,
            code=REOPEN_VERIFY_JS,
            args={"pcbUuid": pcb_uuid},
            timeout_ms=60000,
        )
        result["reopen_phase"] = reopen_env.value

    reopen_val = result["reopen_phase"] or {}
    drc_errors = _extract_drc_error_count(reopen_val.get("drcResult"))

    if (
        nested_ok
        and reopen_val.get("polylineCount", 0) >= 1
        and reopen_val.get("fillCount", 0) >= 2
        and reopen_val.get("stringCount", 0) >= 1
        and drc_errors == 0
    ):
        result["overall"] = "PASS"

    return result
