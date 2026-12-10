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
