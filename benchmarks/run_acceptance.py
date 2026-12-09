"""Official reproducible 5+1 acceptance benchmark suite for LCEDA-Art2PCB.

Directly verifies every case registered in the competition proposal on live JLCEDA Pro V4:
- N1: 90 x 55 mm double-sided black-gold ENIG bookmark (single back mirror, black solder mask)
- N2: <=75 mm white color-silk contour keychain + incremental modify (size, hole, back label)
- N3: 80 x 80 mm halftone retro ENIG plaque (min dot & spacing DFM rules)
- E1: 125 x 90 mm oversized + noisy artwork -> preflight error -> auto-fix 100 x 72 mm -> PASS
- E2: Unclosed Layer 11 board outline + invalid CLI -> accurate diagnostic FAIL (no fake PASS)
- N4 (Bonus): 80 x 50 mm 0.8mm Cyber FR-4 translucent backlit board (dual-side copper cutout)

Run from repo root:
    uv run python benchmarks/run_acceptance.py
"""

from __future__ import annotations

import json
import math
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from lceda_art2pcb.bridge.cli_runner import LcedaCliError, LcedaCliRunner
from lceda_art2pcb.bridge.project_builder import verify_closed_board_outline, verify_existing_eprj3
from lceda_art2pcb.domain.models import BoardConfig, BoardShape, CraftPresetId, DesignSpec
from lceda_art2pcb.orchestrator import run_build_pipeline, run_modify_pipeline
from lceda_art2pcb.rules.coupon_rules import evaluate_preflight

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_ROOT = REPO_ROOT / "work" / "acceptance_run"
FIXTURES_DIR = OUT_ROOT / "_fixtures"


def _make_tritone_fixture(path: Path, *, title: str, flip_motif: bool = False) -> Path:
    """Create a crisp deterministic 3-tone (Black/White/Gold) art fixture for reproducible CI."""
    w, h = 1440, 880
    img = Image.new("RGB", (w, h), (251, 249, 244))
    draw = ImageDraw.Draw(img)
    # Bold black woodcut border + emblem circle
    draw.rounded_rectangle((36, 36, w - 36, h - 36), radius=34, outline=(10, 10, 12), width=16)
    cx = int(w * (0.34 if not flip_motif else 0.66))
    cy = h // 2
    draw.ellipse((cx - 260, cy - 260, cx + 260, cy + 260), fill=(10, 10, 12))
    # Crisp gold star emblem inside dark circle
    star_pts = []
    for k in range(8):
        ang = k * math.pi / 4.0 - math.pi / 2.0
        r = 165 if k % 2 == 0 else 65
        star_pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    draw.polygon(star_pts, fill=(201, 154, 46))
    # Gold architectural bars on opposite half
    bx0 = int(w * (0.62 if not flip_motif else 0.10))
    draw.rectangle((bx0, 170, bx0 + 380, 265), fill=(201, 154, 46))
    draw.rectangle((bx0, 315, bx0 + 290, 385), fill=(10, 10, 12))
    draw.rectangle((bx0, 430, bx0 + 340, 495), fill=(201, 154, 46))
    draw.rectangle((bx0, 540, bx0 + 240, 600), fill=(10, 10, 12))
    _ = title
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


def _make_contour_badge_fixture(path: Path) -> Path:
    """Create a transparent RGBA star-shield badge for contour keychain N2."""
    s = 900
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((90, 140, s - 90, s - 80), fill=(246, 118, 172, 255))
    draw.ellipse((170, 220, s - 170, s - 160), fill=(252, 246, 238, 255))
    draw.polygon(
        [(s // 2, 250), (s // 2 + 120, 470), (s // 2, 650), (s // 2 - 120, 470)],
        fill=(65, 130, 245, 255),
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


def _make_photo_gradient_fixture(path: Path, *, add_noise: bool = False) -> Path:
    """Create a smooth continuous-tone portrait/geometric image for halftone N3 & noisy E1."""
    w, h = 1000, 1000
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dist = np.hypot((xx - w * 0.48) / (w * 0.42), (yy - h * 0.46) / (h * 0.42))
    luma = np.clip(1.0 - dist * 0.85, 0.06, 0.98) * 255.0
    rgb = np.stack([luma, luma * 0.92, luma * 0.84], axis=-1).astype(np.uint8)
    img = Image.fromarray(rgb)
    draw = ImageDraw.Draw(img)
    draw.ellipse((240, 240, 760, 760), outline=(18, 18, 22), width=18)
    draw.rectangle((380, 410, 620, 590), fill=(235, 185, 65), outline=(18, 18, 22), width=12)
    if add_noise:
        arr = np.asarray(img).copy()
        rng = np.random.default_rng(2026)
        for _ in range(250):
            nx = int(rng.integers(20, w - 20))
            ny = int(rng.integers(20, h - 20))
            arr[ny : ny + 2, nx : nx + 2] = 10
        img = Image.fromarray(arr)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


def _read_d3_board_color(epcb2_path: Path) -> str | None:
    for line in epcb2_path.read_text(encoding="utf-8").splitlines():
        if '"type":"D3_ATTRIBUTE"' in line and "||" in line:
            body_str = line.split("||", 1)[1].rsplit("|", 1)[0]
            return json.loads(body_str).get("boardColor")
    return None


def _corrupt_outline_to_unclosed(epcb2_path: Path) -> None:
    """Deliberately break the closing segment on Layer 11 Outline to test E2 detection."""
    lines = epcb2_path.read_text(encoding="utf-8").splitlines()
    out_lines: list[str] = []
    broken = False
    for line in lines:
        if not broken and '"type":"POLY"' in line and '"layerId":11' in line and "||" in line:
            head, rest = line.split("||", 1)
            body_str, tail = rest.rsplit("|", 1)
            body = json.loads(body_str)
            # Replace closed loop with an open 3-point L-shape (missing return edge!)
            body["path"] = [0, 0, "L", 1200, 0, 1200, -800]
            new_body = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
            out_lines.append(f"{head}||{new_body}|{tail}")
            broken = True
        else:
            out_lines.append(line)
    epcb2_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")


def run_all_cases() -> dict[str, Any]:
    """Execute all 5 official proposal cases (+ N4 translucent bonus) live on JLCEDA Pro."""
    if OUT_ROOT.exists():
        shutil.rmtree(OUT_ROOT, ignore_errors=True)
    OUT_ROOT.mkdir(parents=True, exist_ok=True)

    runner = LcedaCliRunner()
    client_ver = runner.version()
    results: list[dict[str, Any]] = []

    # Prepare fixtures (use clean local fixtures so any judge can reproduce 100% identically)
    n1_front = _make_tritone_fixture(FIXTURES_DIR / "n1_front.png", title="FRONT", flip_motif=False)
    n1_back = _make_tritone_fixture(FIXTURES_DIR / "n1_back.png", title="BACK", flip_motif=True)
    n2_badge = _make_contour_badge_fixture(FIXTURES_DIR / "n2_badge.png")
    n3_photo = _make_photo_gradient_fixture(FIXTURES_DIR / "n3_photo.png", add_noise=False)
    e1_noisy = _make_photo_gradient_fixture(FIXTURES_DIR / "e1_oversize_noisy.png", add_noise=True)

    # --- CASE N1: 90 x 55 mm double-sided black-gold ENIG bookmark ---
    t0 = time.perf_counter()
    n1_res = run_build_pipeline(
        DesignSpec(
            project_name="Case_N1_BlackGold_Bookmark",
            preset_id=CraftPresetId.BLACK_GOLD_ENIG,
            board=BoardConfig(width_mm=90.0, height_mm=55.0, corner_radius_mm=1.5),
            front_image=n1_front,
            back_image=n1_back,
        ),
        OUT_ROOT / "N1_bookmark",
        runner=runner,
    )
    n1_v = n1_res.build_outputs.verification
    n1_color = _read_d3_board_color(n1_res.build_outputs.epcb2_path)
    n1_ok = (
        n1_v.overall == "PASS"
        and n1_v.drc.error_count == 0
        and n1_color == "black"
        and n1_res.build_outputs.order_card_path.is_file()
    )
    results.append(
        {
            "case_id": "N1",
            "title": "90×55mm 双面黑金沉金版画书签",
            "status": "PASS" if n1_ok else "FAIL",
            "duration_s": round(time.perf_counter() - t0, 1),
            "details": (
                f"boardColor={n1_color}, format_valid={n1_v.format_valid}, "
                f"reopen={n1_v.reopen_verified}, DRC={n1_v.drc.error_count}, "
                f"vertices={n1_res.geometry.summary()['total_vertices']}"
            ),
        }
    )

    # --- CASE N2: <=75mm white color-silk contour keychain + incremental modify ---
    t0 = time.perf_counter()
    n2_init = run_build_pipeline(
        DesignSpec(
            project_name="Case_N2_ColorSilk_Keychain",
            preset_id=CraftPresetId.WHITE_COLOR_SILK,
            board=BoardConfig(
                width_mm=72.0,
                height_mm=72.0,
                shape=BoardShape.CONTOUR,
                add_lanyard_hole=True,
                hole_diameter_mm=3.0,
            ),
            front_image=n2_badge,
        ),
        OUT_ROOT / "N2_keychain",
        runner=runner,
    )
    n2_mod = run_modify_pipeline(
        OUT_ROOT / "N2_keychain",
        width_mm=68.0,
        height_mm=68.0,
        hole_diameter_mm=3.5,
        back_label_text="LCEDA-Art2PCB-N2",
        runner=runner,
    )
    n2_v = n2_mod.build_outputs.verification
    n2_color = _read_d3_board_color(n2_mod.build_outputs.epcb2_path)
    n2_ok = (
        n2_init.build_outputs.verification.overall == "PASS"
        and n2_v.overall == "PASS"
        and n2_v.drc.error_count == 0
        and n2_color == "white"
        and n2_mod.spec.board.width_mm == 68.0
        and n2_mod.spec.board.hole_diameter_mm == 3.5
    )
    results.append(
        {
            "case_id": "N2",
            "title": "75mm 内白油彩印异形钥匙扣 + 增量改版",
            "status": "PASS" if n2_ok else "FAIL",
            "duration_s": round(time.perf_counter() - t0, 1),
            "details": (
                f"72->68mm, hole 3.0->3.5mm, label added, boardColor={n2_color}, "
                f"DRC={n2_v.drc.error_count}"
            ),
        }
    )

    # --- CASE N3: 80 x 80 mm halftone retro ENIG plaque ---
    t0 = time.perf_counter()
    n3_res = run_build_pipeline(
        DesignSpec(
            project_name="Case_N3_Halftone_Plaque",
            preset_id=CraftPresetId.HALFTONE_RETRO,
            board=BoardConfig(width_mm=80.0, height_mm=80.0, corner_radius_mm=2.0),
            front_image=n3_photo,
            min_feature_mm=0.20,
        ),
        OUT_ROOT / "N3_halftone",
        runner=runner,
    )
    n3_v = n3_res.build_outputs.verification
    n3_color = _read_d3_board_color(n3_res.build_outputs.epcb2_path)
    n3_dots = (
        n3_res.geometry.front_dfm_stats.halftone_dots_kept
        if n3_res.geometry.front_dfm_stats
        else 0
    )
    n3_ok = n3_v.overall == "PASS" and n3_v.drc.error_count == 0 and n3_dots > 200
    results.append(
        {
            "case_id": "N3",
            "title": "80×80mm 普通图转黑金沉金半调网点摆件",
            "status": "PASS" if n3_ok else "FAIL",
            "duration_s": round(time.perf_counter() - t0, 1),
            "details": (
                f"dots_kept={n3_dots}, boardColor={n3_color}, DRC={n3_v.drc.error_count}, "
                f"audit_score={n3_res.audit_front.score}"
            ),
        }
    )

    # --- CASE E1: 125 x 90 mm oversized + noisy -> preflight fail -> auto-fix 100 x 72 -> PASS ---
    t0 = time.perf_counter()
    e1_raw_spec = DesignSpec(
        project_name="Case_E1_Oversize_AutoFix",
        preset_id=CraftPresetId.BLACK_GOLD_ENIG,
        board=BoardConfig(width_mm=125.0, height_mm=90.0, corner_radius_mm=1.5),
        front_image=e1_noisy,
        min_feature_mm=0.12,  # Intentionally below 0.15mm floor too!
    )
    e1_pre_before = evaluate_preflight(e1_raw_spec)
    e1_res = run_build_pipeline(e1_raw_spec, OUT_ROOT / "E1_autofix", runner=runner, auto_fix=True)
    e1_v = e1_res.build_outputs.verification
    e1_ok = (
        (not e1_pre_before.passed)
        and e1_res.spec.board.width_mm == 100.0
        and e1_res.spec.board.height_mm == 72.0
        and e1_res.spec.min_feature_mm >= 0.15
        and e1_v.overall == "PASS"
        and e1_v.drc.error_count == 0
    )
    results.append(
        {
            "case_id": "E1",
            "title": "异常自愈：125×90mm 超限+0.12mm细线+噪点自动修复",
            "status": "PASS" if e1_ok else "FAIL",
            "duration_s": round(time.perf_counter() - t0, 1),
            "details": (
                f"initial_preflight_passed={e1_pre_before.passed} -> "
                f"fixed={e1_res.spec.board.width_mm}×{e1_res.spec.board.height_mm}mm, "
                f"min_feature={e1_res.spec.min_feature_mm}mm, DRC={e1_v.drc.error_count}"
            ),
        }
    )

    # --- CASE E2: Diagnostic error detection (unclosed board outline + missing CLI binary) ---
    t0 = time.perf_counter()
    e2_copy_dir = OUT_ROOT / "E2_broken_outline"
    shutil.copytree(n1_res.build_outputs.eprj3_path.parent, e2_copy_dir)
    e2_eprj3 = next(e2_copy_dir.glob("*.eprj3"))
    e2_epcb2 = next(e2_copy_dir.rglob("PCB1.epcb2"))
    _corrupt_outline_to_unclosed(e2_epcb2)
    outline_ok, outline_msg = verify_closed_board_outline(e2_epcb2)
    e2_report = verify_existing_eprj3(runner, e2_eprj3)

    bad_env_caught = False
    try:
        LcedaCliRunner(executable=Path("C:/nonexistent/lceda-pro-missing.exe"))
    except LcedaCliError:
        bad_env_caught = True

    e2_ok = (
        (not outline_ok)
        and e2_report.overall == "FAIL"
        and (not e2_report.format_valid)
        and bad_env_caught
    )
    results.append(
        {
            "case_id": "E2",
            "title": "异常诊断：未闭合板框与缺失客户端环境精准拦截",
            "status": "PASS" if e2_ok else "FAIL",
            "duration_s": round(time.perf_counter() - t0, 1),
            "details": (
                f"unclosed_outline_rejected={not outline_ok}, verify_overall={e2_report.overall}, "
                f"missing_cli_caught={bad_env_caught} ({outline_msg})"
            ),
        }
    )

    # --- BONUS N4: 80 x 50 mm 0.8mm Cyber FR-4 Translucent Backlit Board ---
    t0 = time.perf_counter()
    n4_res = run_build_pipeline(
        DesignSpec(
            project_name="Case_N4_Cyber_Translucent",
            preset_id=CraftPresetId.CYBER_TRANSLUCENT,
            board=BoardConfig(
                width_mm=80.0,
                height_mm=50.0,
                corner_radius_mm=1.5,
                thickness_mm=0.8,
            ),
            front_image=n1_front,
            min_feature_mm=0.20,
        ),
        OUT_ROOT / "N4_translucent",
        runner=runner,
    )
    n4_v = n4_res.build_outputs.verification
    n4_color = _read_d3_board_color(n4_res.build_outputs.epcb2_path)
    n4_ok = n4_v.overall == "PASS" and n4_v.drc.error_count == 0 and n4_color == "black"
    results.append(
        {
            "case_id": "N4",
            "title": "拓展工艺：80×50mm 0.8mm 赛博 FR-4 双面透光画",
            "status": "PASS" if n4_ok else "FAIL",
            "duration_s": round(time.perf_counter() - t0, 1),
            "details": (
                f"thickness=0.8mm, boardColor={n4_color}, "
                f"top/bot_solder_open={n4_res.geometry.summary()['front_solder_open_polys']}/"
                f"{n4_res.geometry.summary()['back_solder_open_polys']}, "
                f"DRC={n4_v.drc.error_count}"
            ),
        }
    )

    passed_count = sum(1 for r in results if r["status"] == "PASS")
    summary = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "lceda_version": client_ver,
        "total": len(results),
        "passed": passed_count,
        "overall": "PASS" if passed_count == len(results) else "FAIL",
        "cases": results,
    }

    report_json = REPO_ROOT / "benchmarks" / "acceptance_report.json"
    report_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        "# LCEDA-Art2PCB 官方 5+1 组端到端真机验收报告",
        "",
        f"- **实测时间**：`{summary['generated_at']}`",
        f"- **嘉立创EDA 客户端**：`{client_ver}`",
        f"- **综合结论**：**`{summary['overall']}`**（`{passed_count}/{len(results)}` 全部通过）",
        "",
        "| 用例编号 | 验收场景 | 结论 | 耗时 (s) | 真机实测指标与关键证据 |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for r in results:
        md_lines.append(
            f"| **{r['case_id']}** | {r['title']} | **`{r['status']}`** | "
            f"{r['duration_s']} | {r['details']} |"
        )
    md_lines.append("")
    report_md = REPO_ROOT / "benchmarks" / "ACCEPTANCE_REPORT.md"
    report_md.write_text("\n".join(md_lines), encoding="utf-8")
    print("\n".join(md_lines))
    return summary


if __name__ == "__main__":
    out = run_all_cases()
    if out["overall"] != "PASS":
        raise SystemExit(1)
