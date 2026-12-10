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
        # True 5-tone physical PCB contrast: no-copper black vs elevated copper-backed dark relief
        base_substrate = np.array([12, 13, 16], dtype=np.uint8)
        copper_under_mask = np.array([34, 37, 44], dtype=np.uint8)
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


def _render_side_layers_rgba(
    geom: BoardVectorGeometry,
    preset_id: CraftPresetId,
    *,
    side: str,
    ppmm: float = 18.0,
    source_rgb: np.ndarray | None = None,
    min_feature_mm: float = 0.18,
) -> dict[str, Image.Image]:
    """Render transparent RGBA board cutout, stackup layers, PBR maps & DFM heatmap."""
    unmirror_x = side == "back" and geom.mirrored_back_once
    out_w = max(64, int(round(geom.width_mm * ppmm)))
    out_h = max(64, int(round(geom.height_mm * ppmm)))
    ss = 2 if max(out_w, out_h) * 2 <= 4400 else 1
    width_px = out_w * ss
    height_px = out_h * ss
    scale_px_per_mil = (ppmm * ss) / MM_TO_MIL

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

    is_white_mask = preset_id == CraftPresetId.WHITE_COLOR_SILK
    if is_white_mask:
        base_substrate = np.array([240, 242, 245], dtype=np.uint8)
        copper_under_mask = np.array([246, 248, 250], dtype=np.uint8)
        silk_color = np.array([22, 24, 28], dtype=np.uint8)
    else:
        # Distinct 5-tone physical PCB tones:
        # 1) no-copper matte black (#0D0E11) vs 2) copper-backed satin dark relief (#24272F)
        base_substrate = np.array([13, 14, 17], dtype=np.uint8)
        copper_under_mask = np.array([36, 39, 47], dtype=np.uint8)
        silk_color = np.array([246, 245, 240], dtype=np.uint8)

    # Layer 1: Substrate / solder mask (opaque board body with real copper-under-mask relief!)
    substrate_rgb = np.zeros((height_px, width_px, 3), dtype=np.uint8)
    substrate_rgb[:, :] = base_substrate
    if not is_white_mask:
        # Only reveal subtle copper-black relief when copper doesn't cover 98% of the whole board
        # (so classic full-copper designs keep deep obsidian matte black while 5-tone/palette pop!)
        board_area = max(1, int(np.count_nonzero(board_mask)))
        copper_cov = int(np.count_nonzero(cv2.bitwise_and(copper_mask, board_mask))) / board_area
        if copper_cov < 0.90:
            substrate_rgb[copper_mask > 0] = copper_under_mask
    else:
        substrate_rgb[copper_mask > 0] = copper_under_mask

    if color_rgb is not None:
        resized_color = cv2.resize(
            color_rgb, (width_px, height_px), interpolation=cv2.INTER_LANCZOS4
        )
        if unmirror_x:
            resized_color = np.ascontiguousarray(resized_color[:, ::-1, :])
        substrate_rgb[board_mask > 0] = resized_color[board_mask > 0]

    # Layer 2: Exposed ENIG gold or bare FR-4 window
    gold_tex = _make_enig_gold_texture(height_px, width_px)
    exposed_gold = cv2.bitwise_and(cv2.bitwise_and(copper_mask, solder_open), board_mask)
    bare_fr4 = cv2.bitwise_and(
        cv2.bitwise_and(solder_open, cv2.bitwise_not(copper_mask)), board_mask
    )

    gold_rgb = np.zeros((height_px, width_px, 3), dtype=np.uint8)
    gold_rgb[exposed_gold > 0] = gold_tex[exposed_gold > 0]
    gold_alpha = exposed_gold.copy()
    if preset_id == CraftPresetId.CYBER_TRANSLUCENT:
        gold_rgb[bare_fr4 > 0] = np.array([248, 210, 110], dtype=np.uint8)
        gold_alpha = cv2.bitwise_or(gold_alpha, bare_fr4)
    elif np.any(bare_fr4 > 0):
        # Realistic matte olive-amber bare FR-4 fiberglass window for 5-tone physical PCB art
        gold_rgb[bare_fr4 > 0] = np.array([124, 112, 72], dtype=np.uint8)
        gold_alpha = cv2.bitwise_or(gold_alpha, bare_fr4)

    # Layer 3: Silkscreen
    printable_silk = cv2.bitwise_and(
        cv2.bitwise_and(silk_mask, cv2.bitwise_not(solder_open)), board_mask
    )
    silk_rgb = np.zeros((height_px, width_px, 3), dtype=np.uint8)
    silk_rgb[printable_silk > 0] = silk_color

    # Composite full cutout
    comp_rgb = substrate_rgb.copy()
    comp_rgb[exposed_gold > 0] = gold_tex[exposed_gold > 0]
    if preset_id == CraftPresetId.CYBER_TRANSLUCENT:
        comp_rgb[bare_fr4 > 0] = np.array([248, 210, 110], dtype=np.uint8)
    else:
        comp_rgb[bare_fr4 > 0] = np.array([124, 112, 72], dtype=np.uint8)
    comp_rgb[printable_silk > 0] = silk_color

    # Physical PBR Maps for Three.js MeshPhysicalMaterial (5 genuine physical surfaces!)
    metal_map = np.full((height_px, width_px), 8, dtype=np.uint8)
    metal_map[copper_mask > 0] = 24 if not is_white_mask else 8
    metal_map[exposed_gold > 0] = 250
    metal_map[printable_silk > 0] = 0
    metal_map[bare_fr4 > 0] = 0

    rough_map = np.full((height_px, width_px), 208 if not is_white_mask else 150, dtype=np.uint8)
    rough_map[copper_mask > 0] = 148 if not is_white_mask else 142
    rough_map[exposed_gold > 0] = 42  # mirror-brushed ENIG gold
    rough_map[printable_silk > 0] = 136  # satin screen-printed ink
    rough_map[bare_fr4 > 0] = 205 if preset_id != CraftPresetId.CYBER_TRANSLUCENT else 120

    bump_map = np.full((height_px, width_px), 70, dtype=np.uint8)
    bump_map[copper_mask > 0] = 144  # tactile copper foil relief under solder mask
    bump_map[exposed_gold > 0] = 166
    bump_map[bare_fr4 > 0] = 26  # recessed bare FR-4 opening
    bump_map[printable_silk > 0] = 232  # raised white silkscreen ink

    emissive_rgb = np.zeros((height_px, width_px, 3), dtype=np.uint8)
    if preset_id == CraftPresetId.CYBER_TRANSLUCENT:
        emissive_rgb[bare_fr4 > 0] = np.array([255, 200, 92], dtype=np.uint8)

    # Real DFM Thin-Line Risk Heatmap (distanceTransform < min_feature_mm)
    px_per_mm_ss = ppmm * ss
    half_min_px = max(1.0, (min_feature_mm * 0.48) * px_per_mm_ss)
    dfm_risk = np.zeros((height_px, width_px), dtype=np.uint8)
    for layer_m in (printable_silk, exposed_gold):
        if np.any(layer_m > 0):
            dist = cv2.distanceTransform((layer_m > 0).astype(np.uint8), cv2.DIST_L2, 5)
            # Local stroke half-width approx via skeleton/thin mask check
            thin = (layer_m > 0) & (dist < half_min_px)
            # Exclude clean edges of thick areas by eroding dist > half_min_px first
            thick_core = cv2.dilate(
                (dist >= half_min_px).astype(np.uint8) * 255,
                cv2.getStructuringElement(
                    cv2.MORPH_ELLIPSE,
                    (int(round(half_min_px * 2.4)) | 1, int(round(half_min_px * 2.4)) | 1),
                ),
            )
            truly_thin = thin & (thick_core == 0)
            dfm_risk[truly_thin] = 255
    if np.any(dfm_risk > 0):
        dfm_risk = cv2.dilate(dfm_risk, np.ones((3, 3), dtype=np.uint8), iterations=1)
    dfm_rgb = np.zeros((height_px, width_px, 3), dtype=np.uint8)
    dfm_rgb[dfm_risk > 0] = np.array([248, 86, 86], dtype=np.uint8)

    # Aligned source image for 2D CAD split-screen wipe compare.
    # Note: source_rgb is already in physical right-reading orientation (never mirrored),
    # whereas vector back_silk/back_solder were mirrored once for fabrication and un-mirrored
    # above; therefore source_rgb MUST NOT be flipped again here.
    aligned_src_rgb: np.ndarray | None = None
    if source_rgb is not None:
        aligned_src_rgb = cv2.resize(
            source_rgb, (width_px, height_px), interpolation=cv2.INTER_LANCZOS4
        )

    # Crop tightly to board bbox
    ys, xs = np.where(board_mask > 0)
    if len(xs) > 0 and len(ys) > 0:
        x0, x1 = int(xs.min()), int(xs.max()) + 1
        y0, y1 = int(ys.min()), int(ys.max()) + 1
    else:
        x0, y0, x1, y1 = 0, 0, width_px, height_px

    def _finalize_rgba(rgb: np.ndarray, alpha: np.ndarray) -> Image.Image:
        c_rgb = rgb[y0:y1, x0:x1]
        c_a = alpha[y0:y1, x0:x1]
        if ss > 1:
            dw = max(32, int(round(c_rgb.shape[1] / ss)))
            dh = max(32, int(round(c_rgb.shape[0] / ss)))
            c_rgb = cv2.resize(c_rgb, (dw, dh), interpolation=cv2.INTER_AREA)
            c_a = cv2.resize(c_a, (dw, dh), interpolation=cv2.INTER_AREA)
        return Image.fromarray(np.dstack([c_rgb, c_a]), mode="RGBA")

    def _finalize_gray(gray: np.ndarray) -> Image.Image:
        c_g = gray[y0:y1, x0:x1]
        if ss > 1:
            dw = max(32, int(round(c_g.shape[1] / ss)))
            dh = max(32, int(round(c_g.shape[0] / ss)))
            c_g = cv2.resize(c_g, (dw, dh), interpolation=cv2.INTER_AREA)
        return Image.fromarray(c_g, mode="L")

    def _finalize_rgb(rgb: np.ndarray) -> Image.Image:
        c_rgb = rgb[y0:y1, x0:x1]
        if ss > 1:
            dw = max(32, int(round(c_rgb.shape[1] / ss)))
            dh = max(32, int(round(c_rgb.shape[0] / ss)))
            c_rgb = cv2.resize(c_rgb, (dw, dh), interpolation=cv2.INTER_AREA)
        return Image.fromarray(c_rgb, mode="RGB")

    out_imgs: dict[str, Image.Image] = {
        "cutout": _finalize_rgba(comp_rgb, board_mask),
        "substrate": _finalize_rgba(substrate_rgb, board_mask),
        "gold": _finalize_rgba(gold_rgb, gold_alpha),
        "silk": _finalize_rgba(silk_rgb, printable_silk),
        "metalness": _finalize_gray(metal_map),
        "roughness": _finalize_gray(rough_map),
        "bump": _finalize_gray(bump_map),
        "emissive": _finalize_rgb(emissive_rgb),
        "dfm_heatmap": _finalize_rgba(dfm_rgb, dfm_risk),
    }
    if aligned_src_rgb is not None:
        out_imgs["source"] = _finalize_rgba(aligned_src_rgb, board_mask)
    return out_imgs


def render_studio_layers(
    geom: BoardVectorGeometry,
    preset_id: CraftPresetId,
    output_dir: str | Path,
    *,
    ppmm: float = 18.0,
    front_source_rgb: np.ndarray | None = None,
    back_source_rgb: np.ndarray | None = None,
    min_feature_mm: float = 0.18,
) -> dict[str, Path]:
    """Export transparent RGBA board cutouts, PBR textures, DFM heatmaps & stackup layers."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    saved: dict[str, Path] = {}

    for key, img in _render_side_layers_rgba(
        geom,
        preset_id,
        side="front",
        ppmm=ppmm,
        source_rgb=front_source_rgb,
        min_feature_mm=min_feature_mm,
    ).items():
        p = out / f"front_{key}.png"
        img.save(p)
        saved[f"front_{key}"] = p

    has_back_art = bool(geom.back_solder_open or geom.back_silk or geom.back_color_rgb is not None)
    if has_back_art:
        for key, img in _render_side_layers_rgba(
            geom,
            preset_id,
            side="back",
            ppmm=ppmm,
            source_rgb=back_source_rgb,
            min_feature_mm=min_feature_mm,
        ).items():
            p = out / f"back_{key}.png"
            img.save(p)
            saved[f"back_{key}"] = p

    return saved
