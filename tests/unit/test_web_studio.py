"""Unit tests for LCEDA-Art2PCB Studio Web API, Plugin Registry, and PBR/DFM Layer Exporter."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from lceda_art2pcb.domain.models import BoardConfig, CraftPresetId
from lceda_art2pcb.pipeline import (
    prepare_artwork,
    render_studio_layers,
    split_craft_layers,
    vectorize_artwork,
)
from lceda_art2pcb.plugins import get_plugin_registry_snapshot
from lceda_art2pcb.web.app import create_app


def test_plugin_registry_exposes_crafts_providers_addons_and_stages() -> None:
    snap = get_plugin_registry_snapshot()
    assert len(snap["crafts"]) == 4
    assert len(snap["ai_providers"]) >= 3
    assert len(snap["addons"]) >= 5
    assert len(snap["pipeline_stages"]) == 5


def test_render_studio_layers_exports_full_pbr_maps_and_dfm_heatmap(tmp_path: Path) -> None:
    img = Image.new("RGB", (600, 360), (250, 250, 250))
    draw = ImageDraw.Draw(img)
    draw.rectangle((40, 40, 220, 320), fill=(15, 15, 18))
    draw.ellipse((280, 90, 480, 270), fill=(215, 175, 55))
    src = tmp_path / "sample.png"
    img.save(src)

    board = BoardConfig(width_mm=90.0, height_mm=54.0, thickness_mm=1.6)
    art = prepare_artwork(src, board, ppmm=12.0)
    masks = split_craft_layers(art, CraftPresetId.BLACK_GOLD_ENIG, min_feature_mm=0.18)
    geom = vectorize_artwork(art, masks)
    out = render_studio_layers(
        geom,
        CraftPresetId.BLACK_GOLD_ENIG,
        tmp_path / "pbr",
        ppmm=12.0,
        front_source_rgb=art.rgb,
        min_feature_mm=0.18,
    )

    for key in (
        "front_cutout",
        "front_substrate",
        "front_gold",
        "front_silk",
        "front_metalness",
        "front_roughness",
        "front_bump",
        "front_emissive",
        "front_dfm_heatmap",
        "front_source",
    ):
        assert key in out and out[key].exists() and out[key].stat().st_size > 100

    # Regression: back_source must remain right-reading (aligned with un-mirrored back_cutout)
    import numpy as np

    geom_dual = vectorize_artwork(
        art, masks, back_art=art, back_masks=masks, mirror_back_once=True
    )
    out_dual = render_studio_layers(
        geom_dual,
        CraftPresetId.BLACK_GOLD_ENIG,
        tmp_path / "pbr_dual",
        ppmm=12.0,
        front_source_rgb=art.rgb,
        back_source_rgb=art.rgb,
        min_feature_mm=0.18,
    )
    src_back = np.asarray(Image.open(out_dual["back_source"]).convert("L"))
    cut_back = np.asarray(Image.open(out_dual["back_cutout"]).convert("L"))
    # Dark rectangle is on the LEFT half of `sample.png`, so left half must be darker than right!
    mid = src_back.shape[1] // 2
    assert float(src_back[:, :mid].mean()) < float(src_back[:, mid:].mean())
    assert float(cut_back[:, :mid].mean()) < float(cut_back[:, mid:].mean())


def test_web_studio_api_endpoints_and_live_preview(tmp_path: Path) -> None:
    app = create_app()
    client = TestClient(app)

    r_plugins = client.get("/api/plugins")
    assert r_plugins.status_code == 200
    assert len(r_plugins.json()["crafts"]) == 4

    r_pf = client.post(
        "/api/preflight",
        json={"preset_id": "black_gold_enig", "width_mm": 125, "height_mm": 90, "auto_fix": True},
    )
    assert r_pf.status_code == 200
    assert r_pf.json()["spec"]["board"]["width_mm"] == 100.0
    assert r_pf.json()["report"]["passed"] is True

    r_st = client.post(
        "/api/stylize",
        json={
            "preset_id": "cyber_translucent",
            "mode": "generate",
            "syntax": "novelai_v5",
            "subject": "cyberpunk anime girl",
        },
    )
    assert r_st.status_code == 200
    body = r_st.json()
    assert "{" in body["prompt"]
    assert body["character_prompt"]
    assert body["undesired_content"]

    # Verify /api/upload detects vertical portrait orientation & suggests vertical board_mm
    portrait = Image.new("RGB", (600, 1000), (245, 245, 245))
    portrait_path = tmp_path / "vertical.png"
    portrait.save(portrait_path)
    with portrait_path.open("rb") as fh:
        r_up = client.post("/api/upload", files={"file": ("vertical.png", fh, "image/png")})
    assert r_up.status_code == 200
    up = r_up.json()
    assert up["orientation"] == "portrait"
    assert up["suggested_board_mm"][1] == 100.0
    assert up["suggested_board_mm"][0] == 60.0


def test_gold_strategies_eyedropper_and_brush_overrides(tmp_path: Path) -> None:
    import numpy as np

    from lceda_art2pcb.domain.models import GoldStrategy

    # Synthetic anime-like portrait: white skin/bg, dark hair/dress, vibrant pink drink accent
    img = Image.new("RGB", (480, 640), (248, 248, 250))
    draw = ImageDraw.Draw(img)
    draw.rectangle((40, 260, 220, 600), fill=(22, 22, 26))  # dark outfit
    draw.ellipse((270, 120, 410, 260), fill=(248, 72, 168))  # vibrant pink glowing drink!
    src = tmp_path / "pink_accent.png"
    img.save(src)

    board = BoardConfig(width_mm=60.0, height_mm=80.0, thickness_mm=1.6)
    art = prepare_artwork(src, board, ppmm=10.0)

    m_none = split_craft_layers(
        art, CraftPresetId.BLACK_GOLD_ENIG, gold_strategy=GoldStrategy.NONE
    )
    assert m_none.dfm_stats.gold_ratio == 0.0

    m_frame = split_craft_layers(
        art, CraftPresetId.BLACK_GOLD_ENIG, gold_strategy=GoldStrategy.FRAME_ONLY
    )
    assert m_frame.dfm_stats.gold_ratio > 0.005

    m_hero = split_craft_layers(
        art, CraftPresetId.BLACK_GOLD_ENIG, gold_strategy=GoldStrategy.HERO_CHROMA
    )
    assert m_hero.dfm_stats.gold_ratio > 0.01

    # Eyedropper picks exact pink RGB(248, 72, 168) -> maps pink circle to gold
    m_pick = split_craft_layers(
        art, CraftPresetId.BLACK_GOLD_ENIG, gold_target_rgb=(248, 72, 168), gold_tolerance=30.0
    )
    assert m_pick.dfm_stats.gold_ratio > 0.01

    # Brush add + eraser remove
    h, w = art.board_mask.shape
    add_m = np.zeros((h, w), dtype=np.uint8)
    add_m[60:110, 60:110] = 255
    m_add = split_craft_layers(
        art,
        CraftPresetId.BLACK_GOLD_ENIG,
        gold_strategy=GoldStrategy.NONE,
        gold_add_mask=add_m,
    )
    assert m_add.dfm_stats.gold_ratio > 0.002

    m_erased = split_craft_layers(
        art,
        CraftPresetId.BLACK_GOLD_ENIG,
        gold_target_rgb=(248, 72, 168),
        gold_erase_mask=np.full((h, w), 255, dtype=np.uint8),
    )
    assert m_erased.dfm_stats.gold_ratio == 0.0


def test_palette_remapper_five_tone_stackup_and_mobilesam_api(tmp_path: Path) -> None:
    import numpy as np

    from lceda_art2pcb.domain.models import GoldStrategy

    # 5 distinct vertical tonal/color bands (deep black, dark gray, mid olive, vibrant pink, white)
    img = Image.new("RGB", (500, 300), (246, 246, 246))
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, 99, 300), fill=(15, 15, 18))
    draw.rectangle((100, 0, 199, 300), fill=(82, 82, 88))
    draw.rectangle((200, 0, 299, 300), fill=(136, 132, 120))
    draw.rectangle((300, 0, 399, 300), fill=(242, 76, 168))
    src = tmp_path / "five_bands.png"
    img.save(src)

    board = BoardConfig(width_mm=80.0, height_mm=48.0, thickness_mm=1.6)
    art = prepare_artwork(src, board, ppmm=10.0)

    # 1) Palette K-Means material remapper
    m_pal = split_craft_layers(
        art,
        CraftPresetId.BLACK_GOLD_ENIG,
        gold_strategy=GoldStrategy.PALETTE_MAP,
        palette_k=5,
        palette_map=["black", "copper_black", "bare_fr4", "gold", "white"],
        preserve_lineart=False,
    )
    assert m_pal.dfm_stats.detected_input_style == "palette_material_map"
    assert m_pal.dfm_stats.gold_ratio > 0.08
    assert m_pal.dfm_stats.white_ratio > 0.08
    # Bare FR-4 band must have solder_mask_open=255 AND copper_mask=0!
    bare_fr4 = (m_pal.solder_mask_open > 0) & (m_pal.copper_mask == 0)
    assert int(np.count_nonzero(bare_fr4)) > 200

    # 2) rei512/img2pcb 5-Tone physical PCB luminance stackup
    m_5tone = split_craft_layers(
        art,
        CraftPresetId.BLACK_GOLD_ENIG,
        gold_strategy=GoldStrategy.TONE_5_LEVEL,
        tone_thresholds=[50, 105, 150, 200],
        preserve_lineart=False,
    )
    assert m_5tone.dfm_stats.detected_input_style == "five_tone_physical_pcb"
    assert m_5tone.dfm_stats.gold_ratio > 0.05
    assert m_5tone.dfm_stats.white_ratio > 0.08
    assert int(np.count_nonzero((m_5tone.solder_mask_open > 0) & (m_5tone.copper_mask == 0))) > 200

    # 3) FastAPI /api/palette + /api/segment/point (MobileSAM ONNX!)
    app = create_app()
    client = TestClient(app)

    r_pal = client.post(
        "/api/palette",
        json={"front_path": str(src), "width_mm": 80.0, "height_mm": 48.0, "palette_k": 5},
    )
    assert r_pal.status_code == 200
    pal_body = r_pal.json()
    assert pal_body["ok"] is True
    assert len(pal_body["swatches"]) == 5
    assert len(pal_body["default_materials"]) == 5

    # Click inside the vibrant pink band (x=0.70, y=0.50)
    r_seg = client.post(
        "/api/segment/point",
        json={
            "front_path": str(src),
            "width_mm": 80.0,
            "height_mm": 48.0,
            "points": [{"x": 0.70, "y": 0.50, "label": 1}],
        },
    )
    assert r_seg.status_code == 200
    seg_body = r_seg.json()
    assert seg_body["ok"] is True
    assert seg_body["backend"] in ("mobilesam_onnx", "fallback_lab_region")
    assert seg_body["coverage_ratio"] > 0.05
    assert seg_body["mask_b64"].startswith("data:image/png;base64,")
    assert seg_body["overlay_b64"].startswith("data:image/png;base64,")
