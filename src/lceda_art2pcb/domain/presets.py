"""Built-in PCB art craft presets aligned with JLC manufacturing rules."""

from __future__ import annotations

from .models import CraftPreset, CraftPresetId

CRAFT_PRESETS: dict[CraftPresetId, CraftPreset] = {
    CraftPresetId.BLACK_GOLD_ENIG: CraftPreset(
        id=CraftPresetId.BLACK_GOLD_ENIG,
        name_zh="经典黑金沉金版画",
        description="黑色阻焊 + 连续铜面 + 沉金露铜开窗 + 白色丝印高光，呈现高质感金属版画效果。",
        solder_mask_color="黑色",
        silkscreen_color="白色",
        surface_finish="沉金 (ENIG 1U'')",
        recommended_thickness_mm=1.6,
        copper_layers=2,
        uses_color_silkscreen=False,
        recommended_coupons=["2-4层沉金EDA专用券", "每月免费打样券(喷锡替代)"],
        min_copper_feature_mm=0.15,
        min_silk_feature_mm=0.15,
        phase="phase1",
    ),
    CraftPresetId.WHITE_COLOR_SILK: CraftPreset(
        id=CraftPresetId.WHITE_COLOR_SILK,
        name_zh="白油高清彩色丝印",
        description="白色阻焊底色还原真实色彩，支持彩色丝印主体 + 可选边缘沉金边框与异形挂件。",
        solder_mask_color="白色",
        silkscreen_color="彩色丝印",
        surface_finish="沉金 / 无铅喷锡",
        recommended_thickness_mm=1.6,
        copper_layers=2,
        uses_color_silkscreen=True,
        recommended_coupons=["彩色丝印优惠券", "每月免费打样券"],
        min_copper_feature_mm=0.15,
        min_silk_feature_mm=0.15,
        phase="phase1",
    ),
    CraftPresetId.HALFTONE_RETRO: CraftPreset(
        id=CraftPresetId.HALFTONE_RETRO,
        name_zh="复古黑金半调网点",
        description="将普通连续色调照片转换为满足制板工艺极限的半调网点/线雕矩阵，在黑金沉金上还原明暗层次。",
        solder_mask_color="黑色",
        silkscreen_color="白色",
        surface_finish="沉金 (ENIG 1U'')",
        recommended_thickness_mm=1.6,
        copper_layers=2,
        uses_color_silkscreen=False,
        recommended_coupons=["2-4层沉金EDA专用券", "每月免费打样券"],
        min_copper_feature_mm=0.20,
        min_silk_feature_mm=0.18,
        phase="phase1",
    ),
    CraftPresetId.CYBER_TRANSLUCENT: CraftPreset(
        id=CraftPresetId.CYBER_TRANSLUCENT,
        name_zh="赛博 FR-4 透光画",
        description=(
            "双面去铜 + 双面阻焊开窗形成高透光区，其余区域黑油+铜皮遮光，适合薄板背光氛围画。"
        ),
        solder_mask_color="黑色",
        silkscreen_color="白色",
        surface_finish="沉金 / 无铅喷锡",
        recommended_thickness_mm=0.8,
        copper_layers=2,
        uses_color_silkscreen=False,
        recommended_coupons=["每月免费打样券(0.8mm板厚)"],
        min_copper_feature_mm=0.20,
        min_silk_feature_mm=0.18,
        phase="phase1",
    ),
}


def get_preset(preset_id: CraftPresetId | str) -> CraftPreset:
    key = CraftPresetId(preset_id) if isinstance(preset_id, str) else preset_id
    return CRAFT_PRESETS[key]


def list_presets() -> list[CraftPreset]:
    return list(CRAFT_PRESETS.values())
