"""Image normalization, foreground cutout, board outline, and centroid lanyard hole."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import unary_union

from lceda_art2pcb.domain.models import BoardConfig, BoardShape

DEFAULT_PPMM = 20.0  # 20 px/mm (~508 DPI): fast and well beyond 0.15 mm PCB feature limits.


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


def _extract_subject_alpha(pil_img: Image.Image) -> tuple[np.ndarray, str]:
    """Extract foreground mask (0/255) using alpha channel, optional rembg, or border floodfill."""
    rgba = pil_img.convert("RGBA")
    arr = np.asarray(rgba)
    alpha = arr[:, :, 3]

    # 1. If image already has a meaningful transparent background, trust it directly.
    transparent_ratio = float(np.mean(alpha < 128))
    opaque_ratio = float(np.mean(alpha >= 128))
    if transparent_ratio > 0.03 and opaque_ratio > 0.05:
        return np.where(alpha >= 128, 255, 0).astype(np.uint8), "alpha"

    # 2. Try optional local AI cutout (`rembg`) if installed.
    try:
        from rembg import remove as rembg_remove  # type: ignore[import-not-found]

        cut = rembg_remove(rgba)
        cut_alpha = np.asarray(cut.convert("RGBA"))[:, :, 3]
        if float(np.mean(cut_alpha >= 128)) > 0.05:
            return np.where(cut_alpha >= 128, 255, 0).astype(np.uint8), "rembg"
    except Exception:
        pass

    # 3. Deterministic border-color background separation fallback (zero external downloads).
    rgb = arr[:, :, :3].astype(np.float32)
    h, w = rgb.shape[:2]
    border_pixels = np.concatenate(
        [rgb[0, :, :], rgb[-1, :, :], rgb[:, 0, :], rgb[:, -1, :]], axis=0
    )
    bg_color = np.median(border_pixels, axis=0)
    dist = np.linalg.norm(rgb - bg_color[None, None, :], axis=2)

    # Adaptive distance threshold based on border variance.
    border_dist = np.linalg.norm(border_pixels - bg_color[None, :], axis=1)
    thresh = max(18.0, float(np.percentile(border_dist, 92)) + 14.0)
    fg = (dist > thresh).astype(np.uint8) * 255

    # Clean noise and keep connected foreground regions that don't collapse to empty.
    k = max(3, int(round(min(h, w) * 0.008)) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, kernel)
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, kernel)

    fg_ratio = float(np.mean(fg > 0))
    if fg_ratio < 0.04 or fg_ratio > 0.97:
        # Fallback: treat whole image as subject if background isn't separable.
        return np.full((h, w), 255, dtype=np.uint8), "full_frame"
    return fg, "auto_fg"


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

    # Intersect vertical line x=cx with board polygon to find top edge y_top.
    minx, miny, maxx, maxy = board_poly.bounds
    ray = LineString([(cx, miny - 5.0), (cx, maxy + 5.0)])
    hit = board_poly.intersection(ray)
    if hit.is_empty:
        y_top = miny
    else:
        y_top = float(hit.bounds[1])

    cy = y_top + r_hole + wall_mm
    # Ensure hole center stays inside canvas and has solid surrounding FR-4 ring.
    cy = max(r_hole + wall_mm, min(height_mm - r_hole - wall_mm, cy))
    cx = max(r_hole + wall_mm, min(width_mm - r_hole - wall_mm, cx))

    ear_ring = Point(cx, cy).buffer(r_hole + wall_mm, quad_segs=16)
    updated_board = _largest_polygon(unary_union([board_poly, ear_ring]))
    # Keep within declared board bounding box so free-coupon size limit is never violated.
    updated_board = _largest_polygon(updated_board.intersection(box(0.0, 0.0, width_mm, height_mm)))
    return updated_board, (round(cx, 3), round(cy, 3), round(hole_diameter_mm, 3))


def _fit_image_to_canvas(
    pil_img: Image.Image,
    subject_alpha: np.ndarray,
    width_px: int,
    height_px: int,
    pad_px: int,
    fit_mode: str,
) -> tuple[np.ndarray, np.ndarray]:
    """Place source RGB + subject mask onto target physical pixel canvas."""
    rgb_src = np.asarray(pil_img.convert("RGB"))
    src_h, src_w = rgb_src.shape[:2]

    if fit_mode == "cover":
        scale = max(width_px / src_w, height_px / src_h)
        new_w = max(1, int(round(src_w * scale)))
        new_h = max(1, int(round(src_h * scale)))
        resized_rgb = cv2.resize(rgb_src, (new_w, new_h), interpolation=cv2.INTER_AREA)
        resized_mask = cv2.resize(subject_alpha, (new_w, new_h), interpolation=cv2.INTER_NEAREST)
        x0 = (new_w - width_px) // 2
        y0 = (new_h - height_px) // 2
        return (
            resized_rgb[y0 : y0 + height_px, x0 : x0 + width_px].copy(),
            resized_mask[y0 : y0 + height_px, x0 : x0 + width_px].copy(),
        )

    # "contain" mode (used for contour cutouts): crop tight to subject bbox, then pad cleanly.
    ys, xs = np.where(subject_alpha > 0)
    if len(xs) > 0 and len(ys) > 0:
        x_min, x_max = int(xs.min()), int(xs.max()) + 1
        y_min, y_max = int(ys.min()), int(ys.max()) + 1
        rgb_src = rgb_src[y_min:y_max, x_min:x_max]
        subject_alpha = subject_alpha[y_min:y_max, x_min:x_max]
        src_h, src_w = rgb_src.shape[:2]

    avail_w = max(16, width_px - 2 * pad_px)
    avail_h = max(16, height_px - 2 * pad_px)
    scale = min(avail_w / src_w, avail_h / src_h)
    new_w = max(1, int(round(src_w * scale)))
    new_h = max(1, int(round(src_h * scale)))

    resized_rgb = cv2.resize(rgb_src, (new_w, new_h), interpolation=cv2.INTER_AREA)
    resized_mask = cv2.resize(subject_alpha, (new_w, new_h), interpolation=cv2.INTER_NEAREST)

    canvas_rgb = np.full((height_px, width_px, 3), 255, dtype=np.uint8)
    canvas_mask = np.zeros((height_px, width_px), dtype=np.uint8)
    ox = (width_px - new_w) // 2
    oy = (height_px - new_h) // 2
    canvas_rgb[oy : oy + new_h, ox : ox + new_w] = resized_rgb
    canvas_mask[oy : oy + new_h, ox : ox + new_w] = resized_mask
    return canvas_rgb, canvas_mask


def prepare_artwork(
    image_path: str | Path,
    board: BoardConfig,
    *,
    ppmm: float = DEFAULT_PPMM,
    contour_pad_mm: float = 2.5,
) -> PreparedArtwork:
    """Load an image and produce aligned physical canvas + closed board outline."""
    path = Path(image_path)
    if not path.is_file():
        raise FileNotFoundError(f"输入图片不存在: {path}")

    with Image.open(path) as raw_img:
        pil_img = ImageOps.exif_transpose(raw_img).copy()

    width_px = max(32, int(round(board.width_mm * ppmm)))
    height_px = max(32, int(round(board.height_mm * ppmm)))

    subject_alpha_src, backend = _extract_subject_alpha(pil_img)

    if board.shape == BoardShape.ROUNDED_RECT:
        rgb, subject_mask = _fit_image_to_canvas(
            pil_img, subject_alpha_src, width_px, height_px, pad_px=0, fit_mode="cover"
        )
        board_poly = _make_rounded_rect_mm(board.width_mm, board.height_mm, board.corner_radius_mm)
    else:
        # Leave room for contour padding + optional lanyard hole at the top.
        hole_extra = (board.hole_diameter_mm + 2.0) if board.add_lanyard_hole else 0.0
        extra_pad_mm = contour_pad_mm + hole_extra
        pad_px = int(round(extra_pad_mm * ppmm))
        rgb, subject_mask = _fit_image_to_canvas(
            pil_img, subject_alpha_src, width_px, height_px, pad_px=pad_px, fit_mode="contain"
        )
        # Convert subject mask to smooth closed contour polygon in mm.
        contours, _ = cv2.findContours(subject_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        polys: list[Polygon] = []
        for cnt in contours:
            if cv2.contourArea(cnt) < (ppmm * ppmm * 1.0):
                continue
            pts = cnt.reshape(-1, 2).astype(np.float64) / ppmm
            if len(pts) >= 3:
                poly = Polygon(pts).buffer(0)
                if not poly.is_empty:
                    polys.append(_largest_polygon(poly))

        if polys:
            merged = unary_union(polys)
            # Dilate outward to wrap the subject smoothly, then smooth sharp concavities.
            smooth_r = max(1.0, min(board.corner_radius_mm, 3.0))
            padded = merged.buffer(contour_pad_mm, quad_segs=12)
            smoothed = padded.buffer(smooth_r, quad_segs=12).buffer(-smooth_r, quad_segs=12)
            board_poly = _largest_polygon(smoothed)
            # Fill interior holes in the outer contour so board outline is a single closed loop.
            board_poly = Polygon(board_poly.exterior)
            board_poly = _largest_polygon(
                board_poly.intersection(box(0.0, 0.0, board.width_mm, board.height_mm))
            )
            board_poly = Polygon(board_poly.exterior).simplify(0.08, preserve_topology=True)
        else:
            board_poly = _make_rounded_rect_mm(
                board.width_mm, board.height_mm, board.corner_radius_mm
            )

    lanyard_hole: tuple[float, float, float] | None = None
    if board.add_lanyard_hole:
        board_poly, lanyard_hole = _compute_lanyard_hole(
            board_poly, board.hole_diameter_mm, board.width_mm, board.height_mm
        )

    safe_poly = board_poly.buffer(-board.edge_margin_mm, quad_segs=12)
    if lanyard_hole is not None:
        hx, hy, hd = lanyard_hole
        safe_poly = safe_poly.difference(Point(hx, hy).buffer(hd / 2.0 + 0.5, quad_segs=16))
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
