"""Unit tests for native .eprj3 geometry serialization, order card generation & modify deltas."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw

from lceda_art2pcb.bridge.project_builder import (
    LAYER_TOP_SOLDER,
    MAX_BATCH_BYTES,
    _chunk_fill_items,
    _generate_order_card_md,
    _serialize_fill_item,
)
from lceda_art2pcb.domain.models import (
    BoardConfig,
    CraftPresetId,
    DesignSpec,
    DrcSummary,
    PreflightReport,
    VerificationReport,
)
from lceda_art2pcb.pipeline import prepare_artwork, split_craft_layers, vectorize_artwork
from lceda_art2pcb.pipeline.vectorize import EdaPolygonPath


def test_serialize_fill_item_simple_and_complex() -> None:
    simple = EdaPolygonPath(outer_mil=[(0.0, 0.0), (100.0, 0.0), (100.0, -100.0), (0.0, 0.0)])
    item_s = _serialize_fill_item(LAYER_TOP_SOLDER, simple)
    assert item_s["layer"] == LAYER_TOP_SOLDER
    assert item_s["complex"] is False
    assert item_s["path"][2] == "L"

    complex_p = EdaPolygonPath(
        outer_mil=[(0.0, 0.0), (200.0, 0.0), (200.0, -200.0), (0.0, -200.0), (0.0, 0.0)],
        holes_mil=[[(50.0, -50.0), (50.0, -150.0), (150.0, -150.0), (150.0, -50.0), (50.0, -50.0)]],
    )
    item_c = _serialize_fill_item(LAYER_TOP_SOLDER, complex_p)
    assert item_c["complex"] is True
    assert len(item_c["paths"]) == 2


def test_generate_order_card_contains_required_beginner_fields(tmp_path: Path) -> None:
    img = Image.new("RGB", (600, 360), (251, 249, 244))
    draw = ImageDraw.Draw(img)
    draw.rectangle((40, 40, 560, 320), outline=(10, 10, 12), width=12)
    draw.ellipse((200, 100, 400, 260), fill=(201, 154, 46))
    front = tmp_path / "front.png"
    img.save(front)

    spec = DesignSpec(
        project_name="Demo_Card",
        preset_id=CraftPresetId.BLACK_GOLD_ENIG,
        board=BoardConfig(width_mm=90.0, height_mm=54.0, corner_radius_mm=1.5),
        front_image=front,
        back_image=front,
    )
    art = prepare_artwork(front, spec.board, ppmm=12.0)
    masks = split_craft_layers(art, spec.preset_id)
    geom = vectorize_artwork(art, masks, back_art=art, back_masks=masks)

    report = VerificationReport(
        overall="PASS",
        project_path=str(tmp_path / "Demo_Card.eprj3"),
        lceda_version="JLCEDA Pro 4.1.126",
        format_valid=True,
        reopen_verified=True,
        drc=DrcSummary(ran=True, passed=True, error_count=0),
        preflight=PreflightReport(passed=True, applied_fixes=["COUPON_SIZE: 120x72 -> 100x60"]),
    )
    md = _generate_order_card_md(spec, geom, report, has_color_silk_png=False)

    assert "Demo_Card" in md
    assert "黑色" in md
    assert "沉金" in md
    assert "0 errors" in md
    assert "单次生产镜像" in md
    assert "COUPON_SIZE" in md
    # Ensure json serialization of report stays clean
    assert json.loads(report.model_dump_json())["overall"] == "PASS"


def test_chunk_fill_items_respects_byte_budget() -> None:
    # Build synthetic fills whose serialized size exceeds MAX_BATCH_BYTES in aggregate.
    big_ring = [(float(i), -float(i % 10)) for i in range(600)]
    items = [
        {"layer": LAYER_TOP_SOLDER, "complex": False, "path": [0, 0, "L", *sum(big_ring, ())]}
        for _ in range(120)
    ]
    batches = _chunk_fill_items(items)
    assert len(batches) > 1
    assert sum(len(b) for b in batches) == len(items)
    for b in batches:
        encoded_size = len(json.dumps(b, separators=(",", ":")).encode("utf-8"))
        assert encoded_size <= MAX_BATCH_BYTES + 20_000
