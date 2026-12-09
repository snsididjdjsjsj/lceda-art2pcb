"""Unit tests for FastMCP tools, board appearance writer, outline gate & translucent craft."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from PIL import Image, ImageDraw

from lceda_art2pcb.bridge.project_builder import (
    _apply_craft_appearance_to_epcb2,
    verify_closed_board_outline,
)
from lceda_art2pcb.domain.models import BoardConfig, CraftPresetId, DesignSpec
from lceda_art2pcb.mcp import create_mcp_server
from lceda_art2pcb.pipeline import prepare_artwork, split_craft_layers, vectorize_artwork


def test_fastmcp_server_registers_all_expected_tools() -> None:
    server = create_mcp_server()
    tool_names = {t.name for t in server._tool_manager.list_tools()}
    expected = {
        "lceda_doctor",
        "list_craft_presets",
        "preflight_check",
        "stylize_artwork",
        "preview_artwork",
        "build_pcb_project",
        "modify_pcb_project",
        "verify_pcb_project",
        "open_in_lceda",
    }
    assert expected.issubset(tool_names)

    # Also verify live MCP tool invocation returns valid JSON with auto-fix scaling!
    result = asyncio.run(
        server.call_tool(
            "preflight_check", {"width_mm": 125.0, "height_mm": 90.0, "auto_fix": True}
        )
    )
    payload = json.loads(result.content[0].text)
    assert payload["spec"]["board"]["width_mm"] == 100.0
    assert payload["spec"]["board"]["height_mm"] == 72.0
    assert payload["report"]["passed"] is True


def test_apply_craft_appearance_sets_black_or_white_board_color(tmp_path: Path) -> None:
    epcb2 = tmp_path / "PCB1.epcb2"
    epcb2.write_text(
        '{"type":"LAYER_PHYS","ticket":1,"id":"[\\"LAYER_PHYS\\",361]"}||'
        '{"material":"FR4","thickness":59.449,"permittivity":4.5}|\n'
        '{"type":"D3_ATTRIBUTE","ticket":2,"id":"D3_ATTRIBUTE"}||'
        '{"materials":"substrate_yellow","silkTechnology":"standardSilk",'
        '"backgroundColor":"#000000","boardColor":"blue","sprayColor":"gold"}|\n',
        encoding="utf-8",
    )

    spec_black = DesignSpec(
        project_name="BlackBoard",
        preset_id=CraftPresetId.BLACK_GOLD_ENIG,
        board=BoardConfig(thickness_mm=1.6),
    )
    _apply_craft_appearance_to_epcb2(epcb2, spec_black)
    txt = epcb2.read_text(encoding="utf-8")
    assert '"boardColor":"black"' in txt
    assert '"sprayColor":"gold"' in txt

    spec_white = DesignSpec(
        project_name="WhiteBoard",
        preset_id=CraftPresetId.WHITE_COLOR_SILK,
        board=BoardConfig(thickness_mm=0.8),
    )
    _apply_craft_appearance_to_epcb2(epcb2, spec_white)
    txt2 = epcb2.read_text(encoding="utf-8")
    assert '"boardColor":"white"' in txt2
    assert '"silkTechnology":"colorSilk"' in txt2
    assert '"thickness":27.953' in txt2


def test_verify_closed_board_outline_rejects_open_polyline(tmp_path: Path) -> None:
    good = tmp_path / "good.epcb2"
    good.write_text(
        '{"type":"POLY","ticket":1,"id":"p1"}||'
        '{"layerId":11,"path":[0,0,"L",1000,0,1000,-600,0,-600,0,0]}|\n',
        encoding="utf-8",
    )
    ok_g, _ = verify_closed_board_outline(good)
    assert ok_g

    broken = tmp_path / "broken.epcb2"
    broken.write_text(
        '{"type":"POLY","ticket":1,"id":"p1"}||'
        '{"layerId":11,"path":[0,0,"L",1000,0,1000,-600]}|\n',
        encoding="utf-8",
    )
    ok_b, msg_b = verify_closed_board_outline(broken)
    assert not ok_b
    assert "未闭合" in msg_b


def test_cyber_translucent_carves_copper_and_opens_dual_solder_mask(tmp_path: Path) -> None:
    img = Image.new("RGB", (800, 500), (15, 15, 18))
    draw = ImageDraw.Draw(img)
    draw.ellipse((200, 100, 600, 400), fill=(248, 248, 250))
    src = tmp_path / "backlit.png"
    img.save(src)

    board = BoardConfig(width_mm=80.0, height_mm=50.0, thickness_mm=0.8)
    art = prepare_artwork(src, board, ppmm=12.0)
    masks = split_craft_layers(art, CraftPresetId.CYBER_TRANSLUCENT, min_feature_mm=0.20)
    geom = vectorize_artwork(art, masks)

    assert len(geom.front_copper) >= 1
    assert len(geom.front_solder_open) >= 1
    assert len(geom.back_solder_open) == len(geom.front_solder_open)
    assert geom.front_copper[0].holes_mil  # Translucent window carved out of copper!
    assert json.dumps(geom.summary())


def test_novelai_v5_prompt_compiler_covers_all_crafts_without_sd_syntax(tmp_path: Path) -> None:
    import re

    from lceda_art2pcb.stylize import (
        HostAgentPromptProvider,
        build_pcb_stylize_prompt,
    )

    sd_weight_pattern = re.compile(r"\([a-zA-Z0-9_ ]+:\d+(?:\.\d+)?\)")

    for preset in CraftPresetId:
        brief = build_pcb_stylize_prompt(
            preset,
            board_width_mm=100.0,
            board_height_mm=56.0,
            mode="generate",
            syntax="novelai_v5",
            subject="silver-haired anime girl, red eyes, gothic ribbons",
        )
        assert brief.mode == "generate"
        assert brief.syntax == "novelai_v5"
        assert brief.character_prompt and "silver-haired anime girl" in brief.character_prompt
        assert brief.undesired_content and len(brief.undesired_content) > 20
        assert "ultra complexity" not in brief.prompt.lower()
        assert not sd_weight_pattern.search(brief.prompt), f"SD syntax leaked in {preset}"
        assert "{" in brief.prompt or "::" in brief.prompt

    # Verify HostAgentPromptProvider handles text-to-image (source_image=None) cleanly
    brief_bg = build_pcb_stylize_prompt(
        CraftPresetId.BLACK_GOLD_ENIG,
        mode="generate",
        syntax="novelai_v5",
        subject="white-haired shrine maiden",
    )
    out_img = tmp_path / "nai_master.png"
    res = HostAgentPromptProvider().stylize(None, brief_bg, out_img)
    assert res.status == "handoff_required"
    assert res.prompt_file is not None and res.prompt_file.exists()
    data = json.loads(res.prompt_file.read_text(encoding="utf-8"))
    assert data["mode"] == "generate"
    assert data["syntax"] == "novelai_v5"
    assert data["source_image"] is None
    assert data["character_prompt"] and "white-haired shrine maiden" in data["character_prompt"]
    assert data["undesired_content"]


def test_mcp_stylize_artwork_supports_text_to_pcb_novelai_v5(tmp_path: Path) -> None:
    server = create_mcp_server()
    out_path = tmp_path / "mcp_nai.png"
    result = asyncio.run(
        server.call_tool(
            "stylize_artwork",
            {
                "output_image_path": str(out_path),
                "preset": "cyber_translucent",
                "mode": "generate",
                "syntax": "novelai_v5",
                "subject": "cyberpunk anime girl with glowing halo",
                "width_mm": 80.0,
                "height_mm": 50.0,
            },
        )
    )
    payload = json.loads(result.content[0].text)
    assert payload["mode"] == "generate"
    assert payload["syntax"] == "novelai_v5"
    assert payload["status"] == "handoff_required"
    assert payload["character_prompt"] and "cyberpunk anime girl" in payload["character_prompt"]
    assert payload["undesired_content"]
    assert Path(payload["prompt_file"]).exists()
