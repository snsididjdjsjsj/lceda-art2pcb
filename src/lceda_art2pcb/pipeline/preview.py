"""Single-source-of-truth physical material preview renderer from native vector geometry."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from lceda_art2pcb.domain.models import CraftPresetId
from lceda_art2pcb.pipeline.vectorize import MM_TO_MIL, BoardVectorGeometry, EdaPolygonPath


def _mil_to_px_pts(
    pts_mil: list[tuple[float, float]],
    *,
    width_mil: float,
    scale_px_per_mil: float,
    unmirror_x: bool,
) -> np.ndarray:
    mapped = []
    for x_mil, y_mil in pts_mil:
        x = (width_mil - x_mil) if unmirror_x else x_mil
        y = -y_mil  # Convert Y-up PCB coords back to downward image coords
        mapped.append((int(round(x * scale_px_per_mil)), int(round(y * scale_px_per_mil))))
    return np.asarray(mapped, dtype=np.int32)


def _rasterize_eda_polys(
    polys: list[EdaPolygonPath],
    *,
    width_px: int,
    height_px: int,
    width_mil: float,
    scale_px_per_mil: float,
    unmirror_x: bool,
) -> np.ndarray:
    mask = np.zeros((height_px, width_px), dtype=np.uint8)
    for poly in polys:
        ext = _mil_to_px_pts(
            poly.outer_mil,
            width_mil=width_mil,
            scale_px_per_mil=scale_px_per_mil,
            unmirror_x=unmirror_x,
        )
        if len(ext) >= 3:
            cv2.fillPoly(mask, [ext], 255)
        for hole in poly.holes_mil:
            h_pts = _mil_to_px_pts(
                hole,
                width_mil=width_mil,
                scale_px_per_mil=scale_px_per_mil,
                unmirror_x=unmirror_x,
            )
            if len(h_pts) >= 3:
                cv2.fillPoly(mask, [h_pts], 0)
    return mask


def _make_enig_gold_texture(height_px: int, width_px: int) -> np.ndarray:
    """Create a subtle warm brushed metallic ENIG gold sheen gradient."""
    yy, xx = np.mgrid[0:height_px, 0:width_px].astype(np.float32)
    diag = (xx / max(1, width_px) * 0.65 + yy / max(1, height_px) * 0.35)
    sheen = 0.5 + 0.5 * np.sin((diag * 2.4 - 0.3) * np.pi)
    sheen = 0.72 + 0.28 * sheen

    # Rich ENIG gold RGB base (#DFBE62 modulated by soft specular sheen)
    r = np.clip(226.0 * sheen, 0, 255)
    g = np.clip(188.0 * sheen, 0, 255)
    b = np.clip(88.0 * sheen, 0, 255)
    return np.stack([r, g, b], axis=-1).astype(np.uint8)


def _render_single_side(
    geom: BoardVectorGeometry,
    preset_id: CraftPresetId,
    *,
    side: str,
    ppmm: float,
) -> Image.Image:
    unmirror_x = side == "back" and geom.mirrored_back_once
    width_px = max(64, int(round(geom.width_mm * ppmm)))
    height_px = max(64, int(round(geom.height_mm * ppmm)))
    scale_px_per_mil = ppmm / MM_TO_MIL

    # 1. Board outline alpha mask
    board_mask = np.zeros((height_px, width_px), dtype=np.uint8)
    outline_pts = _mil_to_px_pts(
        geom.outline_mil,
        width_mil=geom.width_mil,
        scale_px_per_mil=scale_px_per_mil,
        unmirror_x=unmirror_x,
    )
    if len(outline_pts) >= 3:
        cv2.fillPoly(board_mask, [outline_pts], 255)

    # Punch lanyard hole cleanly through the board mask
    hole_mask = np.zeros((height_px, width_px), dtype=np.uint8)
    if geom.lanyard_hole_mil is not None:
        hx_mil, hy_mil, hd_mil = geom.lanyard_hole_mil
        hx = (geom.width_mil - hx_mil) if unmirror_x else hx_mil
        hy = -hy_mil
        cx_px = int(round(hx * scale_px_per_mil))
        cy_px = int(round(hy * scale_px_per_mil))
        r_px = max(2, int(round((hd_mil / 2.0) * scale_px_per_mil)))
        cv2.circle(hole_mask, (cx_px, cy_px), r_px, 255, thickness=-1, lineType=cv2.LINE_AA)
        board_mask = cv2.bitwise_and(board_mask, cv2.bitwise_not(hole_mask))

    copper_polys = geom.front_copper if side == "front" else geom.back_copper
    solder_polys = geom.front_solder_open if side == "front" else geom.back_solder_open
    silk_polys = geom.front_silk if side == "front" else geom.back_silk
    color_rgb = geom.front_color_rgb if side == "front" else geom.back_color_rgb

    copper_mask = _rasterize_eda_polys(
        copper_polys,
        width_px=width_px,
        height_px=height_px,
        width_mil=geom.width_mil,
        scale_px_per_mil=scale_px_per_mil,
        unmirror_x=unmirror_x,
    )
    solder_open = _rasterize_eda_polys(
        solder_polys,
        width_px=width_px,
        height_px=height_px,
        width_mil=geom.width_mil,
        scale_px_per_mil=scale_px_per_mil,
        unmirror_x=unmirror_x,
    )
    silk_mask = _rasterize_eda_polys(
        silk_polys,
        width_px=width_px,
        height_px=height_px,
        width_mil=geom.width_mil,
        scale_px_per_mil=scale_px_per_mil,
        unmirror_x=unmirror_x,
    )

    # 2. Composite physical PCB layers
    is_white_mask = preset_id == CraftPresetId.WHITE_COLOR_SILK
    if is_white_mask:
        base_substrate = np.array([236, 238, 241], dtype=np.uint8)
        copper_under_mask = np.array([246, 247, 249], dtype=np.uint8)
        silk_color = np.array([30, 34, 42], dtype=np.uint8)
    else:
        base_substrate = np.array([22, 25, 30], dtype=np.uint8)
        copper_under_mask = np.array([30, 34, 41], dtype=np.uint8)
        silk_color = np.array([242, 244, 247], dtype=np.uint8)

    img = np.zeros((height_px, width_px, 3), dtype=np.uint8)
    img[:, :] = base_substrate
    img[copper_mask > 0] = copper_under_mask

    # Optional color silkscreen layer (white_color_silk preset)
    if color_rgb is not None:
        resized_color = cv2.resize(color_rgb, (width_px, height_px), interpolation=cv2.INTER_AREA)
        if unmirror_x:
            resized_color = np.ascontiguousarray(resized_color[:, ::-1, :])
        img[board_mask > 0] = resized_color[board_mask > 0]

    # Exposed ENIG gold where copper + solder mask opening overlap
    gold_tex = _make_enig_gold_texture(height_px, width_px)
    exposed_gold = cv2.bitwise_and(copper_mask, solder_open)
    img[exposed_gold > 0] = gold_tex[exposed_gold > 0]

    # Bare FR-4 where solder mask opens without copper underneath
    bare_fr4 = cv2.bitwise_and(solder_open, cv2.bitwise_not(copper_mask))
    img[bare_fr4 > 0] = np.array([154, 146, 108], dtype=np.uint8)

    # Monochrome silkscreen ink on top of solder mask (never over exposed gold)
    printable_silk = cv2.bitwise_and(silk_mask, cv2.bitwise_not(solder_open))
    img[printable_silk > 0] = silk_color

    # Subtle edge bevel highlight along board perimeter
    edge = cv2.Canny(board_mask, 50, 150)
    img[edge > 0] = np.clip(img[edge > 0].astype(np.int32) + 28, 0, 255).astype(np.uint8)

    rgba_board = np.dstack([img, board_mask])
    board_pil = Image.fromarray(rgba_board, mode="RGBA")

    # 3. Place board onto clean precision studio backdrop with soft drop shadow
    pad = max(36, int(round(max(width_px, height_px) * 0.08)))
    studio_w = width_px + pad * 2
    studio_h = height_px + pad * 2
    bg_color = (240, 243, 248, 255) if not is_white_mask else (26, 30, 38, 255)
    canvas = Image.new("RGBA", (studio_w, studio_h), bg_color)

    shadow = Image.new("RGBA", (studio_w, studio_h), (0, 0, 0, 0))
    shadow_alpha = Image.fromarray((board_mask * 0.35).astype(np.uint8), mode="L")
    shadow.paste((0, 0, 0, 255), (pad + 6, pad + 10), mask=shadow_alpha)
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=12))

    canvas = Image.alpha_composite(canvas, shadow)
    canvas.paste(board_pil, (pad, pad), mask=board_pil)

    # Subtle caption footer
    draw = ImageDraw.Draw(canvas)
    label_color = (60, 68, 82, 255) if not is_white_mask else (200, 208, 220, 255)
    side_tag = "FRONT (Top)" if side == "front" else "BACK (Physical View)"
    caption = (
        f"LCEDA-Art2PCB  |  {preset_id.value}  |  {side_tag}  |  "
        f"{geom.width_mm:.1f} x {geom.height_mm:.1f} mm"
    )
    draw.text((pad, studio_h - max(22, pad // 2)), caption, fill=label_color)
    return canvas.convert("RGB")


def render_physical_preview(
    geom: BoardVectorGeometry,
    preset_id: CraftPresetId,
    output_dir: str | Path,
    *,
    ppmm: float = 12.0,
) -> dict[str, Path]:
    """Render front (and back) physical PCB preview images directly from vector geometry."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    front_img = _render_single_side(geom, preset_id, side="front", ppmm=ppmm)
    front_path = out / "01_front_preview.png"
    front_img.save(front_path)

    paths: dict[str, Path] = {"front": front_path}

    has_back_art = bool(geom.back_solder_open or geom.back_silk or geom.back_color_rgb is not None)
    if has_back_art:
        back_img = _render_single_side(geom, preset_id, side="back", ppmm=ppmm)
        back_path = out / "02_back_preview.png"
        back_img.save(back_path)
        paths["back"] = back_path

    return paths
