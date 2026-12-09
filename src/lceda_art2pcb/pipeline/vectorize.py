"""v5 High-precision vectorization via Rust `vtracer` Bezier splines -> JLCEDA Pro (mil, Y-up).

Converts binary craft masks into silky-smooth, corner-preserving cubic Bezier SVG paths via
`visioncortex/vtracer`, adaptively tessellates curves to sub-10-micron chord accuracy, and
normalizes every polygon with CW exteriors and CCW interior holes in Y-up JLCEDA mil space.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

import cv2
import numpy as np
import vtracer
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from shapely.validation import make_valid

from lceda_art2pcb.domain.models import CraftPresetId
from lceda_art2pcb.pipeline.layer_split import CraftMasks, DfmCleanupStats
from lceda_art2pcb.pipeline.preprocess import PreparedArtwork

MM_TO_MIL = 1000.0 / 25.4

_SVG_TOKEN_RE = re.compile(
    r"[MmLlHhVvCcSsQqTtZz]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?"
)
_TRANSLATE_RE = re.compile(
    r"translate\(\s*([-+]?(?:\d*\.\d+|\d+\.?))\s*(?:[,\s]\s*([-+]?(?:\d*\.\d+|\d+\.?)))?\s*\)"
)


@dataclass
class EdaPolygonPath:
    """Single polygon (exterior + optional interior holes) in JLCEDA Pro PCB mil coordinates."""

    outer_mil: list[tuple[float, float]]
    holes_mil: list[list[tuple[float, float]]] = field(default_factory=list)

    @property
    def vertex_count(self) -> int:
        return len(self.outer_mil) + sum(len(h) for h in self.holes_mil)

    @property
    def approx_outer_area(self) -> float:
        if len(self.outer_mil) < 3:
            return 0.0
        pts = np.asarray(self.outer_mil, dtype=np.float64)
        x, y = pts[:, 0], pts[:, 1]
        return float(0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))

    def to_lceda_complex_polygon(self) -> list[list[float | str]]:
        """Serialize to JLCEDA Pro `TPcbComplexPolygon` array (`[x0, y0, 'L', x1, y1, ...]`)."""
        paths: list[list[float | str]] = [_ring_to_l_path(self.outer_mil)]
        for hole in self.holes_mil:
            paths.append(_ring_to_l_path(hole))
        return paths


@dataclass
class BoardVectorGeometry:
    """Complete native vector representation ready for `.eprj3` writing and preview rendering."""

    width_mm: float
    height_mm: float
    width_mil: float
    height_mil: float
    outline_mil: list[tuple[float, float]]
    lanyard_hole_mil: tuple[float, float, float] | None  # (cx_mil, cy_mil, diam_mil)
    front_copper: list[EdaPolygonPath]
    front_solder_open: list[EdaPolygonPath]
    front_silk: list[EdaPolygonPath]
    back_copper: list[EdaPolygonPath] = field(default_factory=list)
    back_solder_open: list[EdaPolygonPath] = field(default_factory=list)
    back_silk: list[EdaPolygonPath] = field(default_factory=list)
    front_color_rgb: np.ndarray | None = None
    back_color_rgb: np.ndarray | None = None
    mirrored_back_once: bool = True
    front_dfm_stats: DfmCleanupStats | None = None
    back_dfm_stats: DfmCleanupStats | None = None

    def summary(self) -> dict[str, int | float | bool]:
        return {
            "width_mm": round(self.width_mm, 3),
            "height_mm": round(self.height_mm, 3),
            "width_mil": round(self.width_mil, 2),
            "height_mil": round(self.height_mil, 2),
            "outline_vertices": len(self.outline_mil),
            "has_lanyard_hole": self.lanyard_hole_mil is not None,
            "front_copper_polys": len(self.front_copper),
            "front_solder_open_polys": len(self.front_solder_open),
            "front_silk_polys": len(self.front_silk),
            "back_copper_polys": len(self.back_copper),
            "back_solder_open_polys": len(self.back_solder_open),
            "back_silk_polys": len(self.back_silk),
            "total_vertices": (
                len(self.outline_mil)
                + sum(p.vertex_count for p in self.front_copper)
                + sum(p.vertex_count for p in self.front_solder_open)
                + sum(p.vertex_count for p in self.front_silk)
                + sum(p.vertex_count for p in self.back_copper)
                + sum(p.vertex_count for p in self.back_solder_open)
                + sum(p.vertex_count for p in self.back_silk)
            ),
            "mirrored_back_once": self.mirrored_back_once,
        }


def _ring_to_l_path(ring: list[tuple[float, float]]) -> list[float | str]:
    pts = list(ring)
    if pts and pts[0] != pts[-1]:
        pts.append(pts[0])
    path: list[float | str] = [pts[0][0], pts[0][1], "L"]
    for x, y in pts[1:]:
        path.extend((x, y))
    return path


def _mm_ring_to_mil(
    coords: list[tuple[float, float]],
    *,
    width_mm: float,
    mirror_x: bool,
) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for x_mm, y_mm in coords:
        mx = (width_mm - x_mm) if mirror_x else x_mm
        out.append((round(mx * MM_TO_MIL, 2), round(-y_mm * MM_TO_MIL, 2)))
    if len(out) >= 2 and out[0] != out[-1]:
        out.append(out[0])
    return out


def _extract_polygons(geom: object) -> list[Polygon]:
    if isinstance(geom, Polygon):
        return [geom] if not geom.is_empty else []
    if hasattr(geom, "geoms"):
        out: list[Polygon] = []
        for sub in geom.geoms:
            out.extend(_extract_polygons(sub))
        return out
    return []


def _point_line_dist(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> float:
    dx, dy = bx - ax, by - ay
    denom = math.hypot(dx, dy)
    if denom < 1e-9:
        return math.hypot(px - ax, py - ay)
    return abs(dy * px - dx * py + bx * ay - by * ax) / denom


def _sample_cubic_bezier(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    tol_px: float,
) -> list[tuple[float, float]]:
    """Adaptively tessellate a cubic Bezier segment within `tol_px` flatness error."""
    d1 = _point_line_dist(p1[0], p1[1], p0[0], p0[1], p3[0], p3[1])
    d2 = _point_line_dist(p2[0], p2[1], p0[0], p0[1], p3[0], p3[1])
    flat_err = max(d1, d2)
    chord = math.hypot(p3[0] - p0[0], p3[1] - p0[1])

    if flat_err <= tol_px or chord < tol_px * 1.5:
        return [p3]

    steps = min(14, max(2, int(math.ceil(math.sqrt(flat_err / max(tol_px, 1e-4)) * 1.35))))
    pts: list[tuple[float, float]] = []
    x0, y0 = p0
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1.0 - t
        mt2 = mt * mt
        t2 = t * t
        a = mt2 * mt
        b = 3.0 * mt2 * t
        c = 3.0 * mt * t2
        d = t2 * t
        pts.append((a * x0 + b * x1 + c * x2 + d * x3, a * y0 + b * y1 + c * y2 + d * y3))
    return pts


def _parse_svg_path_to_rings_px(
    d_attr: str,
    *,
    tx: float = 0.0,
    ty: float = 0.0,
    tol_px: float = 0.25,
) -> list[list[tuple[float, float]]]:
    """Fast pure-Python SVG path parser supporting vtracer's M/L/H/V/C/S/Q/Z spline output."""
    tokens = _SVG_TOKEN_RE.findall(d_attr)
    if not tokens:
        return []

    rings: list[list[tuple[float, float]]] = []
    curr_ring: list[tuple[float, float]] = []
    cx, cy = 0.0, 0.0
    sx, sy = 0.0, 0.0
    last_ctrl: tuple[float, float] | None = None
    cmd = ""
    idx = 0
    n = len(tokens)

    def _next_f() -> float:
        nonlocal idx
        val = float(tokens[idx])
        idx += 1
        return val

    def _is_cmd(tok: str) -> bool:
        return len(tok) == 1 and tok.isalpha()

    while idx < n:
        if _is_cmd(tokens[idx]):
            cmd = tokens[idx]
            idx += 1
            if cmd in ("Z", "z"):
                if len(curr_ring) >= 3:
                    if curr_ring[0] != curr_ring[-1]:
                        curr_ring.append(curr_ring[0])
                    rings.append(curr_ring)
                curr_ring = []
                cx, cy = sx, sy
                last_ctrl = None
                continue

        if not cmd:
            break

        if cmd in ("M", "m"):
            if len(curr_ring) >= 3:
                if curr_ring[0] != curr_ring[-1]:
                    curr_ring.append(curr_ring[0])
                rings.append(curr_ring)
            x, y = _next_f(), _next_f()
            if cmd == "m":
                cx, cy = cx + x, cy + y
            else:
                cx, cy = x, y
            sx, sy = cx, cy
            curr_ring = [(cx + tx, cy + ty)]
            last_ctrl = None
            # Subsequent coordinate pairs after M/m are implicit L/l commands per SVG spec.
            cmd = "l" if cmd == "m" else "L"
        elif cmd in ("L", "l"):
            x, y = _next_f(), _next_f()
            cx, cy = (cx + x, cy + y) if cmd == "l" else (x, y)
            curr_ring.append((cx + tx, cy + ty))
            last_ctrl = None
        elif cmd in ("H", "h"):
            x = _next_f()
            cx = (cx + x) if cmd == "h" else x
            curr_ring.append((cx + tx, cy + ty))
            last_ctrl = None
        elif cmd in ("V", "v"):
            y = _next_f()
            cy = (cy + y) if cmd == "v" else y
            curr_ring.append((cx + tx, cy + ty))
            last_ctrl = None
        elif cmd in ("C", "c"):
            x1, y1 = _next_f(), _next_f()
            x2, y2 = _next_f(), _next_f()
            x3, y3 = _next_f(), _next_f()
            if cmd == "c":
                p1 = (cx + x1, cy + y1)
                p2 = (cx + x2, cy + y2)
                p3 = (cx + x3, cy + y3)
            else:
                p1, p2, p3 = (x1, y1), (x2, y2), (x3, y3)
            sampled = _sample_cubic_bezier((cx, cy), p1, p2, p3, tol_px)
            curr_ring.extend((px + tx, py + ty) for px, py in sampled)
            cx, cy = p3
            last_ctrl = p2
        elif cmd in ("S", "s"):
            x2, y2 = _next_f(), _next_f()
            x3, y3 = _next_f(), _next_f()
            if last_ctrl is not None:
                p1 = (2.0 * cx - last_ctrl[0], 2.0 * cy - last_ctrl[1])
            else:
                p1 = (cx, cy)
            if cmd == "s":
                p2 = (cx + x2, cy + y2)
                p3 = (cx + x3, cy + y3)
            else:
                p2, p3 = (x2, y2), (x3, y3)
            sampled = _sample_cubic_bezier((cx, cy), p1, p2, p3, tol_px)
            curr_ring.extend((px + tx, py + ty) for px, py in sampled)
            cx, cy = p3
            last_ctrl = p2
        elif cmd in ("Q", "q"):
            qx, qy = _next_f(), _next_f()
            x3, y3 = _next_f(), _next_f()
            if cmd == "q":
                qp = (cx + qx, cy + qy)
                p3 = (cx + x3, cy + y3)
            else:
                qp, p3 = (qx, qy), (x3, y3)
            # Elevate quadratic Bezier to exact cubic Bezier.
            p1 = (cx + (2.0 / 3.0) * (qp[0] - cx), cy + (2.0 / 3.0) * (qp[1] - cy))
            p2 = (p3[0] + (2.0 / 3.0) * (qp[0] - p3[0]), p3[1] + (2.0 / 3.0) * (qp[1] - p3[1]))
            sampled = _sample_cubic_bezier((cx, cy), p1, p2, p3, tol_px)
            curr_ring.extend((px + tx, py + ty) for px, py in sampled)
            cx, cy = p3
            last_ctrl = qp
        else:
            break

    if len(curr_ring) >= 3:
        if curr_ring[0] != curr_ring[-1]:
            curr_ring.append(curr_ring[0])
        rings.append(curr_ring)
    return rings


def _shapely_to_eda_polygons(
    geom: Polygon | MultiPolygon,
    *,
    width_mm: float,
    mirror_x: bool,
    simplify_mm: float = 0.008,
    min_area_mm2: float = 0.003,
) -> list[EdaPolygonPath]:
    """Normalize a Shapely geometry into CW-outer / CCW-hole JLCEDA mil polygons."""
    if geom.is_empty:
        return []
    valid = make_valid(geom)

    results: list[EdaPolygonPath] = []
    for g in _extract_polygons(valid):
        if g.area < min_area_mm2:
            continue
        simp = g.simplify(simplify_mm, preserve_topology=True) if simplify_mm > 0 else g
        for sg in _extract_polygons(simp):
            if sg.area < min_area_mm2:
                continue
            ext_mil = _mm_ring_to_mil(
                list(sg.exterior.coords), width_mm=width_mm, mirror_x=mirror_x
            )
            holes_mil = [
                _mm_ring_to_mil(list(h.coords), width_mm=width_mm, mirror_x=mirror_x)
                for h in sg.interiors
                if Polygon(h).area >= min_area_mm2
            ]
            if len(ext_mil) < 4:
                continue
            outer_p = make_valid(Polygon(ext_mil))
            if holes_mil:
                hole_polys = [make_valid(Polygon(h)) for h in holes_mil if len(h) >= 4]
                if hole_polys:
                    outer_p = outer_p.difference(unary_union(hole_polys))
            for part in _extract_polygons(make_valid(outer_p)):
                if part.area < 0.8:
                    continue
                # sign=-1.0 in Y-up math space -> CW exterior, CCW interior holes.
                oriented = orient(part, sign=-1.0)
                outer_pts = [
                    (round(float(x), 2), round(float(y), 2)) for x, y in oriented.exterior.coords
                ]
                hole_pts = [
                    [(round(float(x), 2), round(float(y), 2)) for x, y in hole.coords]
                    for hole in oriented.interiors
                ]
                results.append(EdaPolygonPath(outer_mil=outer_pts, holes_mil=hole_pts))
    results.sort(key=lambda p: p.approx_outer_area, reverse=True)
    return results


def _mask_to_eda_polygons_vtracer(
    binary: np.ndarray,
    *,
    ppmm: float,
    width_mm: float,
    mirror_x: bool,
    simplify_mm: float,
    min_area_mm2: float,
    is_halftone: bool = False,
) -> list[EdaPolygonPath]:
    """Trace binary mask via Rust `visioncortex/vtracer` cubic Bezier splines."""
    h, w = binary.shape
    # vtracer binary mode traces DARK pixels as foreground -> invert binary mask.
    rgba = np.empty((h, w, 4), dtype=np.uint8)
    inv = (255 - binary)[:, :, None]
    rgba[:, :, :3] = inv
    rgba[:, :, 3] = 255

    min_speckle = max(1, int(round(min_area_mm2 * ppmm * ppmm * 0.5)))
    cfg = vtracer.Config(
        clustering="binary",
        mode="spline",
        filter_speckle=min(min_speckle, 4) if not is_halftone else 2,
        corner_threshold=55 if not is_halftone else 75,
        length_threshold=2.4 if not is_halftone else 4.0,
        max_iterations=10,
        splice_threshold=45,
        path_precision=2,
    )
    svg = vtracer.convert_pixels(rgba.tobytes(), w, h, cfg)
    root = ET.fromstring(svg)

    tol_px = max(0.18, (simplify_mm if is_halftone else max(0.007, simplify_mm)) * ppmm)
    results: list[EdaPolygonPath] = []

    for el in root.iter():
        if not el.tag.endswith("path"):
            continue
        d_attr = el.attrib.get("d", "")
        if not d_attr:
            continue

        tx, ty = 0.0, 0.0
        tf = el.attrib.get("transform", "")
        if tf:
            m = _TRANSLATE_RE.search(tf)
            if m:
                tx = float(m.group(1))
                ty = float(m.group(2) or 0.0)

        rings_px = _parse_svg_path_to_rings_px(d_attr, tx=tx, ty=ty, tol_px=tol_px)
        if not rings_px:
            continue

        # Convert pixel rings to mm polygons; largest ring is exterior, remaining are holes.
        ring_polys: list[Polygon] = []
        for r_px in rings_px:
            if len(r_px) < 4:
                continue
            r_mm = [(x / ppmm, y / ppmm) for x, y in r_px]
            p = make_valid(Polygon(r_mm))
            if not p.is_empty and p.area >= min_area_mm2:
                ring_polys.append(p)

        if not ring_polys:
            continue

        ring_polys.sort(key=lambda p: p.area, reverse=True)
        outer_poly = ring_polys[0]
        hole_polys = ring_polys[1:]
        solid = outer_poly.difference(unary_union(hole_polys)) if hole_polys else outer_poly

        # Bezier sampling already enforces `tol_px`, so only apply light post-simplify.
        post_simp = simplify_mm * 0.55 if not is_halftone else simplify_mm
        results.extend(
            _shapely_to_eda_polygons(
                solid,
                width_mm=width_mm,
                mirror_x=mirror_x,
                simplify_mm=post_simp,
                min_area_mm2=min_area_mm2,
            )
        )

    results.sort(key=lambda p: p.approx_outer_area, reverse=True)
    return results


def _mask_to_eda_polygons_opencv_fallback(
    binary: np.ndarray,
    *,
    ppmm: float,
    width_mm: float,
    mirror_x: bool,
    simplify_mm: float,
    min_area_mm2: float,
) -> list[EdaPolygonPath]:
    """Deterministic OpenCV RETR_TREE fallback if vtracer is unavailable."""
    contours, hierarchy = cv2.findContours(binary, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    if not contours or hierarchy is None:
        return []

    hier = hierarchy[0]
    min_area_px = max(3.0, min_area_mm2 * ppmm * ppmm)

    depths: list[int] = []
    for i in range(len(contours)):
        d = 0
        parent = int(hier[i][3])
        while parent != -1:
            d += 1
            parent = int(hier[parent][3])
        depths.append(d)

    results: list[EdaPolygonPath] = []
    for idx, cnt in enumerate(contours):
        if depths[idx] % 2 != 0:
            continue
        if cv2.contourArea(cnt) < min_area_px or len(cnt) < 3:
            continue

        outer_mm = [(float(pt[0][0]) / ppmm, float(pt[0][1]) / ppmm) for pt in cnt]
        outer_poly = make_valid(Polygon(outer_mm))
        if outer_poly.is_empty:
            continue

        hole_polys: list[Polygon] = []
        child_idx = int(hier[idx][2])
        while child_idx != -1:
            child_cnt = contours[child_idx]
            if cv2.contourArea(child_cnt) >= min_area_px and len(child_cnt) >= 3:
                h_mm = [(float(pt[0][0]) / ppmm, float(pt[0][1]) / ppmm) for pt in child_cnt]
                hp = make_valid(Polygon(h_mm))
                if not hp.is_empty:
                    hole_polys.append(hp)
            child_idx = int(hier[child_idx][0])

        solid = outer_poly.difference(unary_union(hole_polys)) if hole_polys else outer_poly
        results.extend(
            _shapely_to_eda_polygons(
                solid,
                width_mm=width_mm,
                mirror_x=mirror_x,
                simplify_mm=simplify_mm,
                min_area_mm2=min_area_mm2,
            )
        )

    results.sort(key=lambda p: p.approx_outer_area, reverse=True)
    return results


def mask_to_eda_polygons(
    mask: np.ndarray,
    *,
    ppmm: float,
    width_mm: float,
    mirror_x: bool = False,
    simplify_mm: float = 0.008,
    min_area_mm2: float = 0.003,
    is_halftone: bool = False,
) -> list[EdaPolygonPath]:
    """Convert binary mask into smooth Bezier-traced JLCEDA mil polygons (all nesting preserved)."""
    binary = (mask > 0).astype(np.uint8) * 255
    if int(np.count_nonzero(binary)) == 0:
        return []
    try:
        return _mask_to_eda_polygons_vtracer(
            binary,
            ppmm=ppmm,
            width_mm=width_mm,
            mirror_x=mirror_x,
            simplify_mm=simplify_mm,
            min_area_mm2=min_area_mm2,
            is_halftone=is_halftone,
        )
    except Exception:
        return _mask_to_eda_polygons_opencv_fallback(
            binary,
            ppmm=ppmm,
            width_mm=width_mm,
            mirror_x=mirror_x,
            simplify_mm=simplify_mm,
            min_area_mm2=min_area_mm2,
        )


def vectorize_artwork(
    front_art: PreparedArtwork,
    front_masks: CraftMasks,
    *,
    back_art: PreparedArtwork | None = None,
    back_masks: CraftMasks | None = None,
    mirror_back_once: bool = True,
    simplify_mm: float = 0.009,
) -> BoardVectorGeometry:
    """Convert prepared artwork and split masks into complete JLCEDA Pro vector geometry."""
    width_mm = front_art.width_mm
    height_mm = front_art.height_mm
    width_mil = round(width_mm * MM_TO_MIL, 2)
    height_mil = round(height_mm * MM_TO_MIL, 2)

    outline_polys = _shapely_to_eda_polygons(
        front_art.board_polygon_mm,
        width_mm=width_mm,
        mirror_x=False,
        simplify_mm=0.015,
        min_area_mm2=1.0,
    )
    outline_mil = outline_polys[0].outer_mil if outline_polys else []

    lanyard_mil: tuple[float, float, float] | None = None
    if front_art.lanyard_hole_mm is not None:
        hx, hy, hd = front_art.lanyard_hole_mm
        lanyard_mil = (
            round(hx * MM_TO_MIL, 2),
            round(-hy * MM_TO_MIL, 2),
            round(hd * MM_TO_MIL, 2),
        )

    if front_masks.preset_id == CraftPresetId.CYBER_TRANSLUCENT:
        # Backlit FR-4 craft carves translucent windows out of BOTH top & bottom copper planes
        # and opens BOTH top & bottom solder masks in exact alignment!
        front_copper = mask_to_eda_polygons(
            front_masks.copper_mask,
            ppmm=front_art.ppmm,
            width_mm=width_mm,
            mirror_x=False,
            simplify_mm=max(simplify_mm, 0.015),
        )
    else:
        front_copper = _shapely_to_eda_polygons(
            front_art.safe_copper_polygon_mm,
            width_mm=width_mm,
            mirror_x=False,
            simplify_mm=0.015,
            min_area_mm2=0.5,
        )
    front_is_ht = front_masks.preset_id == CraftPresetId.HALFTONE_RETRO
    front_solder = mask_to_eda_polygons(
        front_masks.solder_mask_open,
        ppmm=front_art.ppmm,
        width_mm=width_mm,
        mirror_x=False,
        simplify_mm=max(simplify_mm, 0.040) if front_is_ht else simplify_mm,
        is_halftone=front_is_ht,
    )
    front_silk = mask_to_eda_polygons(
        front_masks.silkscreen_mask,
        ppmm=front_art.ppmm,
        width_mm=width_mm,
        mirror_x=False,
        simplify_mm=simplify_mm,
    )

    back_copper: list[EdaPolygonPath] = []
    back_solder: list[EdaPolygonPath] = []
    back_silk: list[EdaPolygonPath] = []
    back_color: np.ndarray | None = None

    if front_masks.preset_id == CraftPresetId.CYBER_TRANSLUCENT:
        # Align bottom copper cutout + bottom solder mask opening identically with front window!
        back_copper = list(front_copper)
        back_solder = list(front_solder)
    elif back_art is not None and back_masks is not None:
        back_copper = _shapely_to_eda_polygons(
            front_art.safe_copper_polygon_mm,
            width_mm=width_mm,
            mirror_x=False,
            simplify_mm=0.015,
            min_area_mm2=0.5,
        )
        back_is_ht = back_masks.preset_id == CraftPresetId.HALFTONE_RETRO
        back_solder = mask_to_eda_polygons(
            back_masks.solder_mask_open,
            ppmm=back_art.ppmm,
            width_mm=width_mm,
            mirror_x=mirror_back_once,
            simplify_mm=max(simplify_mm, 0.040) if back_is_ht else simplify_mm,
            is_halftone=back_is_ht,
        )
        back_silk = mask_to_eda_polygons(
            back_masks.silkscreen_mask,
            ppmm=back_art.ppmm,
            width_mm=width_mm,
            mirror_x=mirror_back_once,
            simplify_mm=simplify_mm,
        )
        if back_masks.color_silk_rgb is not None:
            back_color = (
                np.ascontiguousarray(back_masks.color_silk_rgb[:, ::-1, :])
                if mirror_back_once
                else back_masks.color_silk_rgb.copy()
            )
    else:
        back_copper = list(front_copper)

    return BoardVectorGeometry(
        width_mm=width_mm,
        height_mm=height_mm,
        width_mil=width_mil,
        height_mil=height_mil,
        outline_mil=outline_mil,
        lanyard_hole_mil=lanyard_mil,
        front_copper=front_copper,
        front_solder_open=front_solder,
        front_silk=front_silk,
        back_copper=back_copper,
        back_solder_open=back_solder,
        back_silk=back_silk,
        front_color_rgb=front_masks.color_silk_rgb,
        back_color_rgb=back_color,
        mirrored_back_once=mirror_back_once,
        front_dfm_stats=front_masks.dfm_stats,
        back_dfm_stats=back_masks.dfm_stats if back_masks is not None else None,
    )
