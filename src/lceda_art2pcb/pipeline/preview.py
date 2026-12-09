"""v5 4K Supersampled anti-aliased physical PCB preview renderer from native vector geometry."""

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
        y = -y_mil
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
    """Rasterize each polygon independently (outer minus its own holes) then OR onto layer.

    Uses crisp high-res rasterization (caller supplies 2x supersampled grid) so nested islands
    are always preserved and thin black hairlines never shatter into pixel dots.
    """
    mask = np.zeros((height_px, width_px), dtype=np.uint8)
    for poly in polys:
        ext = _mil_to_px_pts(
            poly.outer_mil,
            width_mil=width_mil,
            scale_px_per_mil=scale_px_per_mil,
            unmirror_x=unmirror_x,
        )
        if len(ext) < 3:
            continue
        if not poly.holes_mil:
            cv2.fillPoly(mask, [ext], 255)
        else:
            layer = np.zeros((height_px, width_px), dtype=np.uint8)
            cv2.fillPoly(layer, [ext], 255)
            for hole in poly.holes_mil:
                h_pts = _mil_to_px_pts(
                    hole,
                    width_mil=width_mil,
                    scale_px_per_mil=scale_px_per_mil,
                    unmirror_x=unmirror_x,
                )
                if len(h_pts) >= 3:
                    cv2.fillPoly(layer, [h_pts], 0)
            cv2.bitwise_or(mask, layer, dst=mask)
    return mask


def _make_enig_gold_texture(height_px: int, width_px: int) -> np.ndarray:
    """Create a realistic warm brushed metallic ENIG gold finish."""
    yy, xx = np.mgrid[0:height_px, 0:width_px].astype(np.float32)
    diag = xx / max(1, width_px) * 0.65 + yy / max(1, height_px) * 0.35
    sheen = 0.5 + 0.5 * np.sin((diag * 2.2 - 0.25) * np.pi)
    sheen = 0.84 + 0.16 * sheen

    r = np.clip(220.0 * sheen, 0, 255)
    g = np.clip(178.0 * sheen, 0, 255)
    b = np.clip(58.0 * sheen, 0, 255)
    return np.stack([r, g, b], axis=-1).astype(np.uint8)


def _render_single_side(
    geom: BoardVectorGeometry,
    preset_id: CraftPresetId,
    *,
    side: str,
    ppmm: float,
    supersample: int = 2,
) -> Image.Image:
    unmirror_x = side == "back" and geom.mirrored_back_once
    out_w = max(64, int(round(geom.width_mm * ppmm)))
    out_h = max(64, int(round(geom.height_mm * ppmm)))

    # Cap supersampling grid to keep memory modest while giving crisp 4x MSAA anti-aliasing!
    ss = supersample if max(out_w, out_h) * supersample <= 7600 else 1
    width_px = out_w * ss
    height_px = out_h * ss
    scale_px_per_mil = (ppmm * ss) / MM_TO_MIL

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

    if geom.lanyard_hole_mil is not None:
        hx_mil, hy_mil, hd_mil = geom.lanyard_hole_mil
        hx = (geom.width_mil - hx_mil) if unmirror_x else hx_mil
        hy = -hy_mil
        cx_px = int(round(hx * scale_px_per_mil))
        cy_px = int(round(hy * scale_px_per_mil))
        r_px = max(2, int(round((hd_mil / 2.0) * scale_px_per_mil)))
        cv2.circle(board_mask, (cx_px, cy_px), r_px, 0, thickness=-1, lineType=cv2.LINE_AA)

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

    # 2. Composite physical PCB layers at full supersampled resolution
    is_white_mask = preset_id == CraftPresetId.WHITE_COLOR_SILK
    if is_white_mask:
        base_substrate = np.array([238, 240, 243], dtype=np.uint8)
        copper_under_mask = np.array([247, 248, 250], dtype=np.uint8)
        silk_color = np.array([22, 26, 32], dtype=np.uint8)
    else:
        base_substrate = np.array([14, 16, 19], dtype=np.uint8)
        copper_under_mask = np.array([16, 18, 22], dtype=np.uint8)
        silk_color = np.array([248, 247, 242], dtype=np.uint8)

    img = np.zeros((height_px, width_px, 3), dtype=np.uint8)
    img[:, :] = base_substrate
    img[copper_mask > 0] = copper_under_mask

    if color_rgb is not None:
        resized_color = cv2.resize(
            color_rgb, (width_px, height_px), interpolation=cv2.INTER_LANCZOS4
        )
        if unmirror_x:
            resized_color = np.ascontiguousarray(resized_color[:, ::-1, :])
        img[board_mask > 0] = resized_color[board_mask > 0]

    gold_tex = _make_enig_gold_texture(height_px, width_px)
    exposed_gold = cv2.bitwise_and(copper_mask, solder_open)
    img[exposed_gold > 0] = gold_tex[exposed_gold > 0]

    bare_fr4 = cv2.bitwise_and(solder_open, cv2.bitwise_not(copper_mask))
    if preset_id == CraftPresetId.CYBER_TRANSLUCENT:
        # Warm luminous backlit FR-4 amber-gold glow for 0.8mm translucent light-art boards!
        img[bare_fr4 > 0] = np.array([248, 214, 118], dtype=np.uint8)
    else:
        img[bare_fr4 > 0] = np.array([154, 146, 108], dtype=np.uint8)

    printable_silk = cv2.bitwise_and(silk_mask, cv2.bitwise_not(solder_open))
    img[printable_silk > 0] = silk_color

    # 3. Tightly crop to actual board mask bbox, then downsample supersample -> 4K anti-aliased!
    ys, xs = np.where(board_mask > 0)
    if len(xs) > 0 and len(ys) > 0:
        x0, x1 = int(xs.min()), int(xs.max()) + 1
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        img = img[y0:y1, x0:x1]
        board_mask = board_mask[y0:y1, x0:x1]

    if ss > 1:
        dw = max(32, int(round(img.shape[1] / ss)))
        dh = max(32, int(round(img.shape[0] / ss)))
        img = cv2.resize(img, (dw, dh), interpolation=cv2.INTER_AREA)
        board_mask = cv2.resize(board_mask, (dw, dh), interpolation=cv2.INTER_AREA)

    crop_h, crop_w = img.shape[:2]
    rgba_board = np.dstack([img, board_mask])
    board_pil = Image.fromarray(rgba_board, mode="RGBA")

    pad = max(60, int(round(max(crop_w, crop_h) * 0.055)))
    studio_w = crop_w + pad * 2
    studio_h = crop_h + pad * 2
    bg_color = (234, 238, 245, 255) if not is_white_mask else (24, 28, 36, 255)
    canvas = Image.new("RGBA", (studio_w, studio_h), bg_color)

    shadow = Image.new("RGBA", (studio_w, studio_h), (0, 0, 0, 0))
    shadow_alpha = Image.fromarray(
        (board_mask.astype(np.float32) * 0.28).astype(np.uint8), mode="L"
    )
    shadow.paste((0, 0, 0, 255), (pad + 6, pad + 12), mask=shadow_alpha)
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=16))

    canvas = Image.alpha_composite(canvas, shadow)
    canvas.paste(board_pil, (pad, pad), mask=board_pil)

    draw = ImageDraw.Draw(canvas)
    label_color = (64, 72, 86, 255) if not is_white_mask else (196, 206, 220, 255)
    side_tag = "FRONT (Top)" if side == "front" else "BACK (Physical View)"
    caption = (
        f"LCEDA-Art2PCB  |  {preset_id.value}  |  {side_tag}  |  "
        f"{geom.width_mm:.1f} x {geom.height_mm:.1f} mm"
    )
    draw.text((pad, studio_h - max(30, pad // 2)), caption, fill=label_color)
    return canvas.convert("RGB")


def render_physical_preview(
    geom: BoardVectorGeometry,
    preset_id: CraftPresetId,
    output_dir: str | Path,
    *,
    ppmm: float = 32.0,
) -> dict[str, Path]:
    """Render 4K-class supersampled front (and back) physical PCB preview images from geometry."""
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
