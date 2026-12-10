"""Image normalization, AI foreground cutout (rembg isnet-anime), board outline & lanyard hole."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import unary_union

from lceda_art2pcb.domain.models import BoardConfig, BoardShape

# 36 px/mm (~914 DPI): 4K-class working grid matching gallery-grade woodcut & PCB engraving.
DEFAULT_PPMM = 36.0


@dataclass
class PreparedArtwork:
    """Normalized physical-grid artwork and validated board outline geometry."""

    width_mm: float
    height_mm: float
    ppmm: float
    rgb: np.ndarray  # H x W x 3 uint8
    subject_mask: np.ndarray  # H x W uint8 (0 or 255)
    board_mask: np.ndarray  # H x W uint8 (0 or 255)
    board_polygon_mm: Polygon
    safe_copper_polygon_mm: Polygon
    lanyard_hole_mm: tuple[float, float, float] | None  # (cx_mm, cy_mm, diameter_mm)
    cutout_backend: str

    @property
    def height_px(self) -> int:
        return int(self.rgb.shape[0])

    @property
    def width_px(self) -> int:
        return int(self.rgb.shape[1])


@lru_cache(maxsize=2)
def _get_rembg_session(model_name: str) -> Any:
    from rembg import new_session

    return new_session(model_name)


def _make_rounded_rect_mm(width_mm: float, height_mm: float, radius_mm: float) -> Polygon:
    r = max(0.0, min(radius_mm, min(width_mm, height_mm) * 0.45))
    if r <= 1e-4:
        return box(0.0, 0.0, width_mm, height_mm)
    inner = box(r, r, width_mm - r, height_mm - r)
    return inner.buffer(r, quad_segs=16)


def _rasterize_polygon(poly: Polygon, width_px: int, height_px: int, ppmm: float) -> np.ndarray:
    mask = np.zeros((height_px, width_px), dtype=np.uint8)
    if poly.is_empty:
        return mask

    geoms = [poly] if isinstance(poly, Polygon) else list(poly.geoms)
    for g in geoms:
        if not isinstance(g, Polygon) or g.is_empty:
            continue
        ext = np.round(np.asarray(g.exterior.coords, dtype=np.float64) * ppmm).astype(np.int32)
        cv2.fillPoly(mask, [ext], 255)
        for interior in g.interiors:
            hole = np.round(np.asarray(interior.coords, dtype=np.float64) * ppmm).astype(np.int32)
            cv2.fillPoly(mask, [hole], 0)
    return mask


def _extract_subject_alpha(
    pil_img: Image.Image, *, need_cutout: bool
) -> tuple[np.ndarray, str]:
    """Extract foreground mask (0/255) using alpha channel, rembg (isnet-anime), or fallback."""
    rgba = pil_img.convert("RGBA")
    arr = np.asarray(rgba)
    alpha = arr[:, :, 3]
    h, w = alpha.shape[:2]

    # 1. Existing transparent PNG alpha channel takes highest priority.
    transparent_ratio = float(np.mean(alpha < 128))
    opaque_ratio = float(np.mean(alpha >= 128))
    if transparent_ratio > 0.03 and opaque_ratio > 0.05:
        return np.where(alpha >= 128, 255, 0).astype(np.uint8), "alpha"

    if not need_cutout:
        return np.full((h, w), 255, dtype=np.uint8), "full_frame"

    # 2. Local AI cutout via rembg (prefer cached `isnet-anime` for crisp anime/illustration art).
    try:
        from rembg import remove as rembg_remove

        u2net_dir = Path.home() / ".u2net"
        preferred = "isnet-anime" if (u2net_dir / "isnet-anime.onnx").is_file() else "u2net"
        session = _get_rembg_session(preferred)
        cut = rembg_remove(rgba, session=session)
        cut_alpha = np.asarray(cut.convert("RGBA"))[:, :, 3]
        fg = np.where(cut_alpha >= 96, 255, 0).astype(np.uint8)
        fg_ratio = float(np.mean(fg > 0))
        if 0.04 < fg_ratio < 0.98:
            # Fill interior holes so subject cutout never punches a hole through a face/clothing.
            contours, _ = cv2.findContours(fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            filled = np.zeros_like(fg)
            if contours:
                max_area = max(cv2.contourArea(c) for c in contours)
                for c in contours:
                    if cv2.contourArea(c) >= max_area * 0.04:
                        cv2.drawContours(filled, [c], -1, 255, thickness=cv2.FILLED)
            return filled, f"rembg:{preferred}"
    except Exception:
        pass

    # 3. Deterministic border-color fallback when rembg/model is unavailable.
    rgb = arr[:, :, :3].astype(np.float32)
    border_pixels = np.concatenate(
        [rgb[0, :, :], rgb[-1, :, :], rgb[:, 0, :], rgb[:, -1, :]], axis=0
    )
    bg_color = np.median(border_pixels, axis=0)
    dist = np.linalg.norm(rgb - bg_color[None, None, :], axis=2)
    border_dist = np.linalg.norm(border_pixels - bg_color[None, :], axis=1)
    thresh = max(18.0, float(np.percentile(border_dist, 92)) + 14.0)
    fg = (dist > thresh).astype(np.uint8) * 255
    k = max(3, int(round(min(h, w) * 0.012)) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, kernel)
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, kernel)

    # Always fill interior holes in fallback mode too.
    contours, _ = cv2.findContours(fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros_like(fg)
    if contours:
        largest = max(contours, key=cv2.contourArea)
        cv2.drawContours(filled, [largest], -1, 255, thickness=cv2.FILLED)
    fg_ratio = float(np.mean(filled > 0))
    if fg_ratio < 0.05 or fg_ratio > 0.97:
        return np.full((h, w), 255, dtype=np.uint8), "full_frame"
    return filled, "auto_fg"


def _largest_polygon(geom: Polygon | MultiPolygon) -> Polygon:
    if isinstance(geom, Polygon):
        return geom
    polys = [g for g in geom.geoms if isinstance(g, Polygon) and not g.is_empty]
    if not polys:
        return Polygon()
    return max(polys, key=lambda p: p.area)


def _compute_lanyard_hole(
    board_poly: Polygon,
    hole_diameter_mm: float,
    width_mm: float,
    height_mm: float,
) -> tuple[Polygon, tuple[float, float, float]]:
    """Place a gravity-balanced lanyard hole above the centroid X with safe wall thickness."""
    r_hole = hole_diameter_mm / 2.0
    wall_mm = 2.0
    cx = float(board_poly.centroid.x)

    minx, miny, maxx, maxy = board_poly.bounds
    ray = LineString([(cx, miny - 5.0), (cx, maxy + 5.0)])
    hit = board_poly.intersection(ray)
    y_top = miny if hit.is_empty else float(hit.bounds[1])

    # Place ear just overlapping the top edge so it looks like a proper keychain lug.
    cy = max(r_hole + wall_mm, y_top - r_hole * 0.25)
    cy = min(height_mm - r_hole - wall_mm, cy)
    cx = max(r_hole + wall_mm, min(width_mm - r_hole - wall_mm, cx))

    ear_ring = Point(cx, cy).buffer(r_hole + wall_mm, quad_segs=20)
    updated_board = _largest_polygon(unary_union([board_poly, ear_ring]))
    # Smooth the neck junction between ear lug and board body.
    updated_board = _largest_polygon(
        updated_board.buffer(1.2, quad_segs=12).buffer(-1.2, quad_segs=12)
    )
    updated_board = _largest_polygon(updated_board.intersection(box(0.0, 0.0, width_mm, height_mm)))
    return updated_board, (round(cx, 3), round(cy, 3), round(hole_diameter_mm, 3))


def _fit_image_to_canvas(
    pil_img: Image.Image,
    subject_alpha: np.ndarray,
    width_px: int,
    height_px: int,
    pad_top_px: int,
    pad_side_px: int,
    fit_mode: str,
    *,
    art_scale: float = 1.0,
    art_offset_x: float = 0.0,
    art_offset_y: float = 0.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Place source RGB + subject mask onto target physical pixel canvas with optional framing."""
    rgb_src = np.asarray(pil_img.convert("RGB"))
    src_h, src_w = rgb_src.shape[:2]
    eff_scale = max(0.55, min(1.8, float(art_scale)))

    if fit_mode == "cover":
        base_scale = max(width_px / src_w, height_px / src_h)
        scale = base_scale * eff_scale
        new_w = max(1, int(round(src_w * scale)))
        new_h = max(1, int(round(src_h * scale)))
        interp = cv2.INTER_LANCZOS4 if scale > 1.0 else cv2.INTER_AREA
        resized_rgb = cv2.resize(rgb_src, (new_w, new_h), interpolation=interp)
        resized_mask = cv2.resize(subject_alpha, (new_w, new_h), interpolation=cv2.INTER_NEAREST)

        # Sample border median color so zooming out fills margins seamlessly
        border_px = np.concatenate(
            [rgb_src[0, :], rgb_src[-1, :], rgb_src[:, 0], rgb_src[:, -1]], axis=0
        )
        bg_fill = np.median(border_px, axis=0).astype(np.uint8)
        canvas_rgb = np.empty((height_px, width_px, 3), dtype=np.uint8)
        canvas_rgb[:, :] = bg_fill
        canvas_mask = np.zeros((height_px, width_px), dtype=np.uint8)

        dx_px = int(round(float(art_offset_x) * width_px))
        dy_px = int(round(float(art_offset_y) * height_px))
        dst_x0 = (width_px - new_w) // 2 + dx_px
        dst_y0 = (height_px - new_h) // 2 + dy_px

        src_x0 = max(0, -dst_x0)
        src_y0 = max(0, -dst_y0)
        out_x0 = max(0, dst_x0)
        out_y0 = max(0, dst_y0)
        copy_w = min(new_w - src_x0, width_px - out_x0)
        copy_h = min(new_h - src_y0, height_px - out_y0)
        if copy_w > 0 and copy_h > 0:
            canvas_rgb[out_y0 : out_y0 + copy_h, out_x0 : out_x0 + copy_w] = resized_rgb[
                src_y0 : src_y0 + copy_h, src_x0 : src_x0 + copy_w
            ]
            canvas_mask[out_y0 : out_y0 + copy_h, out_x0 : out_x0 + copy_w] = resized_mask[
                src_y0 : src_y0 + copy_h, src_x0 : src_x0 + copy_w
            ]
        return canvas_rgb, canvas_mask

    # "contain" mode: crop tightly to the AI cutout subject bbox so the keychain fills the board!
    ys, xs = np.where(subject_alpha > 0)
    if len(xs) > 0 and len(ys) > 0:
        x_min, x_max = int(xs.min()), int(xs.max()) + 1
        y_min, y_max = int(ys.min()), int(ys.max()) + 1
        rgb_src = rgb_src[y_min:y_max, x_min:x_max]
        subject_alpha = subject_alpha[y_min:y_max, x_min:x_max]
        src_h, src_w = rgb_src.shape[:2]

    avail_w = max(16, width_px - 2 * pad_side_px)
    avail_h = max(16, height_px - pad_top_px - pad_side_px)
    scale = min(avail_w / src_w, avail_h / src_h)
    new_w = max(1, int(round(src_w * scale)))
    new_h = max(1, int(round(src_h * scale)))

    interp = cv2.INTER_LANCZOS4 if scale > 1.0 else cv2.INTER_AREA
    resized_rgb = cv2.resize(rgb_src, (new_w, new_h), interpolation=interp)
    resized_mask = cv2.resize(subject_alpha, (new_w, new_h), interpolation=cv2.INTER_NEAREST)

    canvas_rgb = np.full((height_px, width_px, 3), 255, dtype=np.uint8)
    canvas_mask = np.zeros((height_px, width_px), dtype=np.uint8)
    ox = (width_px - new_w) // 2
    oy = pad_top_px + (avail_h - new_h) // 2
    canvas_rgb[oy : oy + new_h, ox : ox + new_w] = resized_rgb
    canvas_mask[oy : oy + new_h, ox : ox + new_w] = resized_mask
    return canvas_rgb, canvas_mask


def prepare_artwork(
    image_path: str | Path,
    board: BoardConfig,
    *,
    ppmm: float = DEFAULT_PPMM,
    contour_pad_mm: float = 2.2,
    art_scale: float = 1.0,
    art_offset_x: float = 0.0,
    art_offset_y: float = 0.0,
) -> PreparedArtwork:
    """Load an image and produce aligned high-res physical canvas + closed board outline."""
    path = Path(image_path)
    if not path.is_file():
        raise FileNotFoundError(f"输入图片不存在: {path}")

    with Image.open(path) as raw_img:
        pil_img = ImageOps.exif_transpose(raw_img).copy()

    width_px = max(32, int(round(board.width_mm * ppmm)))
    height_px = max(32, int(round(board.height_mm * ppmm)))

    need_cutout = board.shape == BoardShape.CONTOUR
    subject_alpha_src, backend = _extract_subject_alpha(pil_img, need_cutout=need_cutout)

    if board.shape == BoardShape.ROUNDED_RECT:
        rgb, subject_mask = _fit_image_to_canvas(
            pil_img,
            subject_alpha_src,
            width_px,
            height_px,
            pad_top_px=0,
            pad_side_px=0,
            fit_mode="cover",
            art_scale=art_scale,
            art_offset_x=art_offset_x,
            art_offset_y=art_offset_y,
        )
        board_poly = _make_rounded_rect_mm(board.width_mm, board.height_mm, board.corner_radius_mm)
    else:
        pad_side_px = int(round((contour_pad_mm + 0.6) * ppmm))
        hole_top = (board.hole_diameter_mm + 3.2) if board.add_lanyard_hole else 0.0
        pad_top_px = int(round((contour_pad_mm + 0.6 + hole_top) * ppmm))
        rgb, subject_mask = _fit_image_to_canvas(
            pil_img,
            subject_alpha_src,
            width_px,
            height_px,
            pad_top_px=pad_top_px,
            pad_side_px=pad_side_px,
            fit_mode="contain",
        )
        # Clean subject_mask cleanly onto white background outside mask for crisp color silk edges.
        rgb[subject_mask == 0] = 255

        contours, _ = cv2.findContours(subject_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        polys: list[Polygon] = []
        for cnt in contours:
            if cv2.contourArea(cnt) < (ppmm * ppmm * 1.5):
                continue
            pts = cnt.reshape(-1, 2).astype(np.float64) / ppmm
            if len(pts) >= 3:
                poly = Polygon(pts).buffer(0)
                if not poly.is_empty:
                    polys.append(_largest_polygon(poly))

        if polys:
            merged = unary_union(polys)
            smooth_r = max(1.2, min(board.corner_radius_mm, 2.5))
            padded = merged.buffer(contour_pad_mm, quad_segs=14)
            smoothed = padded.buffer(smooth_r, quad_segs=14).buffer(-smooth_r, quad_segs=14)
            board_poly = _largest_polygon(smoothed)
            board_poly = Polygon(board_poly.exterior)
            board_poly = _largest_polygon(
                board_poly.intersection(box(0.0, 0.0, board.width_mm, board.height_mm))
            )
            board_poly = Polygon(board_poly.exterior).simplify(0.06, preserve_topology=True)
        else:
            board_poly = _make_rounded_rect_mm(
                board.width_mm, board.height_mm, board.corner_radius_mm
            )

    lanyard_hole: tuple[float, float, float] | None = None
    if board.add_lanyard_hole:
        board_poly, lanyard_hole = _compute_lanyard_hole(
            board_poly, board.hole_diameter_mm, board.width_mm, board.height_mm
        )

    safe_poly = board_poly.buffer(-board.edge_margin_mm, quad_segs=14)
    if lanyard_hole is not None:
        hx, hy, hd = lanyard_hole
        safe_poly = safe_poly.difference(Point(hx, hy).buffer(hd / 2.0 + 0.55, quad_segs=18))
    safe_copper = _largest_polygon(safe_poly) if not safe_poly.is_empty else board_poly

    board_mask = _rasterize_polygon(board_poly, width_px, height_px, ppmm)
    return PreparedArtwork(
        width_mm=board.width_mm,
        height_mm=board.height_mm,
        ppmm=ppmm,
        rgb=rgb,
        subject_mask=subject_mask,
        board_mask=board_mask,
        board_polygon_mm=board_poly,
        safe_copper_polygon_mm=safe_copper,
        lanyard_hole_mm=lanyard_hole,
        cutout_backend=backend,
    )
