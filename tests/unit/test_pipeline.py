"""Unit tests for the offline PCB art pipeline (preprocess, split, vectorize, preview)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from shapely.geometry import Polygon

from lceda_art2pcb.domain.models import BoardConfig, BoardShape, CraftPresetId
from lceda_art2pcb.pipeline import (
    analyze_image_complexity,
    audit_artwork_quality,
    prepare_artwork,
    render_physical_preview,
    split_craft_layers,
    vectorize_artwork,
)
from lceda_art2pcb.pipeline.vectorize import mask_to_eda_polygons
from lceda_art2pcb.stylize import build_pcb_stylize_prompt, get_stylizer_provider


def _create_synthetic_artwork(path: Path, *, with_noise: bool = False) -> Path:
    img = Image.new("RGB", (1200, 800), (242, 242, 246))
    draw = ImageDraw.Draw(img)
    # Crisp dark ink outlines + vivid focal accent emblem (high chroma -> ENIG gold)
    draw.ellipse((300, 140, 900, 660), fill=(248, 245, 242), outline=(18, 18, 22), width=10)
    draw.rectangle((440, 280, 760, 520), fill=(235, 75, 145), outline=(18, 18, 22), width=8)
    if with_noise:
        arr = np.asarray(img).copy()
        rng = np.random.default_rng(42)
        for _ in range(120):
            x = int(rng.integers(40, 1160))
            y = int(rng.integers(40, 760))
            arr[y : y + 3, x : x + 3] = 10
        img = Image.fromarray(arr)
    img.save(path)
    return path


def _create_transparent_badge(path: Path) -> Path:
    img = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((70, 70, 330, 330), fill=(230, 120, 150, 255))
    draw.ellipse((130, 130, 270, 270), fill=(255, 240, 200, 255))
    img.save(path)
    return path


def test_black_gold_enig_pipeline_with_dfm_noise_cleanup(tmp_path: Path) -> None:
    src = _create_synthetic_artwork(tmp_path / "noisy.png", with_noise=True)
    board = BoardConfig(width_mm=60.0, height_mm=40.0, corner_radius_mm=1.5)
    art = prepare_artwork(src, board, ppmm=20.0)
    masks = split_craft_layers(art, CraftPresetId.BLACK_GOLD_ENIG, min_feature_mm=0.25)
    geom = vectorize_artwork(art, masks)

    assert len(geom.outline_mil) >= 4
    assert len(geom.front_copper) >= 1
    assert len(geom.front_solder_open) >= 1
    assert len(geom.front_silk) >= 1
    # Verify noisy 3x3 speckles in the outer margin were cleanly eliminated.
    h, w = masks.silkscreen_mask.shape
    top_margin = masks.silkscreen_mask[int(h * 0.08) : int(h * 0.14), int(w * 0.08) : int(w * 0.92)]
    assert float(np.mean(top_margin > 0)) > 0.97
    audit = audit_artwork_quality(art, masks, geom)
    assert audit.score >= 70.0
    assert audit.edge_preservation >= 0.55
    # Verify outer polygon orientation is CW in Y-up PCB space (exterior signed area < 0)
    outline_poly = Polygon(geom.outline_mil)
    assert outline_poly.is_valid
    assert not outline_poly.exterior.is_ccw

    previews = render_physical_preview(geom, CraftPresetId.BLACK_GOLD_ENIG, tmp_path / "out")
    assert previews["front"].is_file()


def test_halftone_retro_generates_drc_safe_dots(tmp_path: Path) -> None:
    src = _create_synthetic_artwork(tmp_path / "photo.png")
    board = BoardConfig(width_mm=50.0, height_mm=50.0, corner_radius_mm=2.0)
    art = prepare_artwork(src, board, ppmm=12.0)
    masks = split_craft_layers(art, CraftPresetId.HALFTONE_RETRO, min_feature_mm=0.20)
    geom = vectorize_artwork(art, masks)

    assert masks.dfm_stats.halftone_dots_kept > 50
    assert len(geom.front_solder_open) > 50
    previews = render_physical_preview(geom, CraftPresetId.HALFTONE_RETRO, tmp_path / "out_ht")
    assert previews["front"].is_file()


def test_contour_white_color_silk_with_centroid_lanyard_hole(tmp_path: Path) -> None:
    src = _create_transparent_badge(tmp_path / "badge.png")
    board = BoardConfig(
        width_mm=65.0,
        height_mm=65.0,
        shape=BoardShape.CONTOUR,
        add_lanyard_hole=True,
        hole_diameter_mm=3.2,
    )
    art = prepare_artwork(src, board, ppmm=12.0)
    assert art.cutout_backend == "alpha"
    assert art.lanyard_hole_mm is not None
    hx, hy, hd = art.lanyard_hole_mm
    assert hd == 3.2
    # Centroid of symmetric circle should sit near horizontal center
    assert abs(hx - 32.5) < 3.0

    masks = split_craft_layers(art, CraftPresetId.WHITE_COLOR_SILK, min_feature_mm=0.18)
    geom = vectorize_artwork(art, masks)
    assert geom.lanyard_hole_mil is not None
    assert geom.front_color_rgb is not None
    previews = render_physical_preview(geom, CraftPresetId.WHITE_COLOR_SILK, tmp_path / "out_cs")
    assert previews["front"].is_file()


def test_double_sided_back_mirror_once(tmp_path: Path) -> None:
    front = _create_synthetic_artwork(tmp_path / "f.png")
    # Asymmetric back image: bright block strictly on the LEFT half
    back_img = Image.new("RGB", (400, 300), (15, 15, 15))
    draw = ImageDraw.Draw(back_img)
    draw.rectangle((40, 80, 140, 220), fill=(245, 245, 245))
    back = tmp_path / "b.png"
    back_img.save(back)

    board = BoardConfig(width_mm=60.0, height_mm=45.0)
    f_art = prepare_artwork(front, board, ppmm=12.0)
    f_masks = split_craft_layers(f_art, CraftPresetId.BLACK_GOLD_ENIG)
    b_art = prepare_artwork(back, board, ppmm=12.0)
    b_masks = split_craft_layers(b_art, CraftPresetId.BLACK_GOLD_ENIG)

    geom = vectorize_artwork(
        f_art, f_masks, back_art=b_art, back_masks=b_masks, mirror_back_once=True
    )
    # Source block was on the LEFT (x < width/2), so mirrored PCB coords sit on the RIGHT.
    all_back_polys = geom.back_solder_open + geom.back_silk
    assert len(all_back_polys) >= 1
    xs = [x for p in all_back_polys for x, _ in p.outer_mil]
    assert np.mean(xs) > geom.width_mil * 0.5

    previews = render_physical_preview(geom, CraftPresetId.BLACK_GOLD_ENIG, tmp_path / "out_ds")
    assert previews["front"].is_file()
    assert previews["back"].is_file()


def test_nested_island_inside_hole_is_preserved() -> None:
    """Regression test: nested white islands inside black outlines must never be erased."""
    mask = np.zeros((300, 300), dtype=np.uint8)
    # Outer white box (depth 0)
    mask[20:280, 20:280] = 255
    # Black outline hole inside (depth 1)
    mask[60:240, 60:240] = 0
    # Nested white island inside the black hole (depth 2)
    mask[100:200, 100:200] = 255

    polys = mask_to_eda_polygons(mask, ppmm=10.0, width_mm=30.0)
    # Must preserve BOTH the outer frame (with hole) AND the inner nested island!
    assert len(polys) == 2
    assert len(polys[0].holes_mil) == 1
    assert len(polys[1].holes_mil) == 0


def test_tritone_ai_woodcut_zero_loss_separation(tmp_path: Path) -> None:
    """Verify 3-color (Black/White/Gold) AI woodcut masters route to zero-loss Lab separation."""
    img = Image.new("RGB", (1000, 560), (251, 249, 244))
    draw = ImageDraw.Draw(img)
    # Bold black woodcut silhouette + clean flat metallic gold emblem & banner
    draw.rectangle((40, 40, 960, 520), outline=(8, 8, 10), width=16)
    draw.ellipse((140, 120, 440, 440), fill=(10, 10, 12))
    draw.ellipse((210, 190, 370, 370), fill=(201, 154, 46))
    draw.rectangle((560, 160, 860, 360), fill=(201, 154, 46), outline=(10, 10, 12), width=12)
    src = tmp_path / "tritone.png"
    img.save(src)

    board = BoardConfig(width_mm=100.0, height_mm=56.0, corner_radius_mm=1.5)
    art = prepare_artwork(src, board, ppmm=16.0)
    comp = analyze_image_complexity(art.rgb, art.board_mask, CraftPresetId.BLACK_GOLD_ENIG)
    assert comp.input_kind == "tritone_pcb_master"
    assert not comp.recommend_ai_stylize

    masks = split_craft_layers(art, CraftPresetId.BLACK_GOLD_ENIG, min_feature_mm=0.18)
    assert masks.dfm_stats.detected_input_style == "tritone_pcb_master"
    assert 0.10 < masks.dfm_stats.gold_ratio < 0.35
    geom = vectorize_artwork(art, masks)
    audit = audit_artwork_quality(art, masks, geom)
    assert audit.passed
    assert audit.score >= 92.0
    assert audit.thin_black_ratio < 0.15


def test_stylize_prompt_and_host_agent_handoff(tmp_path: Path) -> None:
    src = _create_synthetic_artwork(tmp_path / "busy.png")
    brief = build_pcb_stylize_prompt(
        CraftPresetId.BLACK_GOLD_ENIG,
        board_width_mm=100.0,
        board_height_mm=56.0,
        side="front",
    )
    assert "3-COLOR" in brief.prompt
    assert "100 x 56 mm" in brief.prompt

    provider = get_stylizer_provider("host_agent")
    res = provider.stylize(src, brief, tmp_path / "out" / "01_front.png")
    assert res.status == "handoff_required"
    assert res.prompt_file is not None and res.prompt_file.is_file()
