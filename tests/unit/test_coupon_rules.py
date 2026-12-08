"""Unit tests for JLC free-coupon & DFM preflight rules and auto-fix."""

from pathlib import Path

from lceda_art2pcb.domain.models import BoardConfig, CraftPresetId, DesignSpec
from lceda_art2pcb.rules.coupon_rules import auto_fix_spec, evaluate_preflight


def test_valid_black_gold_spec_passes() -> None:
    spec = DesignSpec(
        project_name="Bookmark_90x55",
        preset_id=CraftPresetId.BLACK_GOLD_ENIG,
        board=BoardConfig(width_mm=90.0, height_mm=55.0, corner_radius_mm=1.5),
        min_feature_mm=0.18,
    )
    report = evaluate_preflight(spec)
    assert report.passed is True
    assert report.error_count == 0


def test_oversized_and_thin_feature_fails_then_auto_fixes() -> None:
    """Covers official exception scenario E1: >100x100mm + thin feature + unmirrored back."""
    spec = DesignSpec(
        project_name="Oversized_Test",
        preset_id=CraftPresetId.BLACK_GOLD_ENIG,
        board=BoardConfig(width_mm=125.0, height_mm=90.0, corner_radius_mm=1.5, layers=4),
        back_image=Path("back.png"),
        min_feature_mm=0.08,
        mirror_back_once=False,
    )
    bad_report = evaluate_preflight(spec)
    assert bad_report.passed is False
    codes = {c.code for c in bad_report.checks if c.severity.value == "error"}
    assert {"COUPON_SIZE", "COUPON_LAYERS", "DFM_MIN_FEATURE", "DFM_BACK_MIRROR"} <= codes

    fixed, ok_report = auto_fix_spec(spec)
    assert ok_report.passed is True
    assert ok_report.error_count == 0
    assert fixed.board.width_mm == 100.0
    assert fixed.board.height_mm == 72.0
    assert fixed.board.layers == 2
    assert fixed.min_feature_mm >= 0.15
    assert fixed.mirror_back_once is True
    assert len(ok_report.applied_fixes) == 4


def test_non_coupon_mode_allows_large_board() -> None:
    spec = DesignSpec(
        project_name="Large_Poster",
        board=BoardConfig(width_mm=150.0, height_mm=120.0, free_coupon_mode=False),
    )
    report = evaluate_preflight(spec)
    assert report.passed is True
