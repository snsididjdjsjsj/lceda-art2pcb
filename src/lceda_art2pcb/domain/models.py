"""Core domain contracts and immutable schemas (Pydantic v2)."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class CraftPresetId(StrEnum):
    """Supported PCB artwork craft presets."""

    BLACK_GOLD_ENIG = "black_gold_enig"
    WHITE_COLOR_SILK = "white_color_silk"
    HALFTONE_RETRO = "halftone_retro"
    CYBER_TRANSLUCENT = "cyber_translucent"


class BoardShape(StrEnum):
    """Board outline generation mode."""

    ROUNDED_RECT = "rounded_rect"
    CONTOUR = "contour"


class GoldStrategy(StrEnum):
    """ENIG gold & physical layer assignment strategy for black-gold PCB art."""

    AUTO_GOLD = "auto_gold"  # Restrained luxury: dark-field typography + eyes/small gold ornaments
    EYES_ONLY = "eyes_only"  # Pure B&W engraving + ONLY anime character pupils/irises in ENIG gold
    TEXT_AND_FRAME = "text_and_frame"  # Typography/emblems + precision industrial gold frame
    HERO_CHROMA = "hero_chroma"  # Highest-chroma non-skin focal accent -> ENIG gold
    FRAME_ONLY = "frame_only"  # Pure B&W character + precision industrial gold corner frame
    NONE = "none"  # Pure monochrome matte-black & white silkscreen print
    PALETTE_MAP = "palette_map"  # HueForge/quantette CIE Lab dominant palette -> material remapping
    TONE_5_LEVEL = "tone_5_level"  # rei512/img2pcb 5-tone physical PCB luminance stackup


class TextOverlayItem(BaseModel):
    """Draggable custom typography / badge element rendered natively onto PCB physical layers."""

    id: str
    text: str = Field(min_length=1, max_length=64)
    x_norm: float = Field(default=0.5, ge=0.0, le=1.0)
    y_norm: float = Field(default=0.14, ge=0.0, le=1.0)
    font_size_mm: float = Field(default=6.5, ge=2.0, le=28.0)
    vertical: bool = False
    material: Literal["gold", "white", "black"] = "gold"


class CheckSeverity(StrEnum):
    """Validation issue severity."""

    PASS = "pass"
    WARN = "warn"
    ERROR = "error"


class CraftPreset(BaseModel):
    """Manufacturing craft configuration and JLC order mapping."""

    id: CraftPresetId
    name_zh: str
    description: str
    solder_mask_color: str
    silkscreen_color: str
    surface_finish: str
    recommended_thickness_mm: float
    copper_layers: int = 2
    uses_color_silkscreen: bool = False
    recommended_coupons: list[str] = Field(default_factory=list)
    min_copper_feature_mm: float = 0.15
    min_silk_feature_mm: float = 0.15
    phase: Literal["phase1", "phase2"] = "phase1"


class BoardConfig(BaseModel):
    """Physical board geometry and coupon constraints."""

    width_mm: float = Field(default=90.0, gt=5.0, le=500.0)
    height_mm: float = Field(default=55.0, gt=5.0, le=500.0)
    shape: BoardShape = BoardShape.ROUNDED_RECT
    corner_radius_mm: float = Field(default=1.5, ge=0.0, le=20.0)
    thickness_mm: float = Field(default=1.6, gt=0.2, le=3.2)
    layers: int = Field(default=2, ge=1, le=4)
    free_coupon_mode: bool = True
    add_lanyard_hole: bool = False
    hole_diameter_mm: float = Field(default=3.0, ge=1.0, le=10.0)
    edge_margin_mm: float = Field(default=0.5, ge=0.2, le=10.0)


class DesignSpec(BaseModel):
    """Frozen design plan produced before building any .eprj3 project."""

    project_name: str = Field(min_length=1, max_length=64)
    preset_id: CraftPresetId = CraftPresetId.BLACK_GOLD_ENIG
    board: BoardConfig = Field(default_factory=BoardConfig)
    front_image: Path | None = None
    back_image: Path | None = None
    min_feature_mm: float = Field(default=0.18, ge=0.05, le=2.0)
    mirror_back_once: bool = True
    back_label_text: str | None = None
    gold_strategy: GoldStrategy = GoldStrategy.AUTO_GOLD
    gold_target_rgb: tuple[int, int, int] | None = None
    gold_tolerance: float = Field(default=28.0, ge=8.0, le=75.0)
    gold_add_mask_path: Path | None = None
    gold_erase_mask_path: Path | None = None
    black_add_mask_path: Path | None = None
    white_add_mask_path: Path | None = None
    palette_k: int = Field(default=7, ge=4, le=10)
    palette_map: list[str] | None = None
    tone_thresholds: list[int] | None = None
    preserve_lineart: bool = True
    shadow_depth: int = Field(default=68, ge=0, le=120)
    line_weight: float = Field(default=1.0, ge=0.6, le=2.0)
    invert_bw: bool = False
    art_scale: float = Field(default=1.0, ge=0.6, le=1.6)
    art_offset_x: float = Field(default=0.0, ge=-0.4, le=0.4)
    art_offset_y: float = Field(default=0.0, ge=-0.4, le=0.4)
    text_overlays: list[TextOverlayItem] = Field(default_factory=list)
    # Independent Back-side layer & gold controls (dual-sided PCB parity!)
    back_gold_strategy: GoldStrategy = GoldStrategy.AUTO_GOLD
    back_gold_target_rgb: tuple[int, int, int] | None = None
    back_gold_tolerance: float = Field(default=28.0, ge=8.0, le=75.0)
    back_gold_add_mask_path: Path | None = None
    back_gold_erase_mask_path: Path | None = None
    back_black_add_mask_path: Path | None = None
    back_white_add_mask_path: Path | None = None
    back_palette_k: int = Field(default=7, ge=4, le=10)
    back_palette_map: list[str] | None = None
    back_tone_thresholds: list[int] | None = None
    back_preserve_lineart: bool = True
    back_shadow_depth: int = Field(default=68, ge=0, le=120)
    back_line_weight: float = Field(default=1.0, ge=0.6, le=2.0)
    back_invert_bw: bool = False
    back_art_scale: float = Field(default=1.0, ge=0.6, le=1.6)
    back_art_offset_x: float = Field(default=0.0, ge=-0.4, le=0.4)
    back_art_offset_y: float = Field(default=0.0, ge=-0.4, le=0.4)
    back_text_overlays: list[TextOverlayItem] = Field(default_factory=list)

    @field_validator("project_name")
    @classmethod
    def validate_project_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("project_name cannot be empty")
        forbidden = set('<>:"/\\|?*')
        if any(ch in forbidden for ch in cleaned):
            raise ValueError("project_name contains filesystem-forbidden characters")
        return cleaned


class CheckItem(BaseModel):
    """Single deterministic check result."""

    code: str
    title: str
    severity: CheckSeverity
    message: str
    auto_fixable: bool = False
    fix_hint: str | None = None


class PreflightReport(BaseModel):
    """Result of coupon + DFM preflight evaluation before project build."""

    passed: bool
    checks: list[CheckItem] = Field(default_factory=list)
    applied_fixes: list[str] = Field(default_factory=list)

    @property
    def error_count(self) -> int:
        return sum(1 for c in self.checks if c.severity == CheckSeverity.ERROR)

    @property
    def warning_count(self) -> int:
        return sum(1 for c in self.checks if c.severity == CheckSeverity.WARN)


class DrcSummary(BaseModel):
    """Structured summary from native JLCEDA Pro DRC check."""

    ran: bool = False
    passed: bool = False
    error_count: int = 0
    warning_count: int = 0
    raw_summary: dict = Field(default_factory=dict)


class VerificationReport(BaseModel):
    """End-to-end verification report for a generated .eprj3 project."""

    overall: Literal["PASS", "FAIL"]
    project_path: str
    lceda_version: str | None = None
    format_valid: bool = False
    reopen_verified: bool = False
    drc: DrcSummary = Field(default_factory=DrcSummary)
    preflight: PreflightReport
    artifacts: dict[str, str] = Field(default_factory=dict)
    honest_boundaries: list[str] = Field(
        default_factory=lambda: [
            "程序已校验：板框尺寸与闭合性、原生格式结构、独立会话重开可编辑性、原生 DRC。",
            "需人工下单核对：账号实时优惠券可用状态与有效期、实际阻焊油墨与沉金实物色差。",
        ]
    )
