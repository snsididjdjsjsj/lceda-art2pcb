"""Convert binary craft masks into clean JLCEDA Pro native vector polygons (mil, Y-up)."""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from shapely.validation import make_valid

from lceda_art2pcb.domain.models import CraftPresetId
from lceda_art2pcb.pipeline.layer_split import CraftMasks, DfmCleanupStats
from lceda_art2pcb.pipeline.preprocess import PreparedArtwork

MM_TO_MIL = 1000.0 / 25.4


def _chaikin_smooth_closed_ring(
    pts: list[tuple[float, float]],
    *,
    iterations: int = 1,
    sharp_cos_threshold: float = 0.35,
) -> list[tuple[float, float]]:
    """Angle-preserving Chaikin sub-pixel curve smoothing for closed contour rings.

    Smooths pixel staircase edges into flowing Illustrator-like curves while preserving
    crisp serif/architectural corners (turning angle > ~70 deg).
    """
    if len(pts) < 4 or iterations <= 0:
        return pts
    ring = list(pts[:-1] if pts[0] == pts[-1] else pts)
    if len(ring) < 4:
        return pts

    for _ in range(iterations):
        n = len(ring)
        nxt: list[tuple[float, float]] = []
        for i in range(n):
            p_prev = ring[(i - 1) % n]
            p_curr = ring[i]
            p_next = ring[(i + 1) % n]

            v1x, v1y = p_curr[0] - p_prev[0], p_curr[1] - p_prev[1]
            v2x, v2y = p_next[0] - p_curr[0], p_next[1] - p_curr[1]
            l1 = (v1x * v1x + v1y * v1y) ** 0.5
            l2 = (v2x * v2x + v2y * v2y) ** 0.5

            # Preserve genuine sharp corners (e.g. font serifs, star tips, square badges).
            if l1 > 1e-6 and l2 > 1e-6:
                cos_ang = (v1x * v2x + v1y * v2y) / (l1 * l2)
                if cos_ang < sharp_cos_threshold and (l1 > 0.14 or l2 > 0.14):
                    nxt.append(p_curr)
                    continue

            q = (0.75 * p_curr[0] + 0.25 * p_next[0], 0.75 * p_curr[1] + 0.25 * p_next[1])
            r = (0.25 * p_curr[0] + 0.75 * p_next[0], 0.25 * p_curr[1] + 0.75 * p_next[1])
            nxt.append(q)
            nxt.append(r)
        ring = nxt

    if ring and ring[0] != ring[-1]:
        ring.append(ring[0])
    return ring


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


def _shapely_to_eda_polygons(
    geom: Polygon | MultiPolygon,
    *,
    width_mm: float,
    mirror_x: bool,
    simplify_mm: float = 0.012,
    min_area_mm2: float = 0.005,
) -> list[EdaPolygonPath]:
    """Normalize a Shapely geometry into CW-outer / CCW-hole JLCEDA mil polygons."""
    if geom.is_empty:
        return []
    valid = make_valid(geom)

    results: list[EdaPolygonPath] = []
    for g in _extract_polygons(valid):
        if g.area < min_area_mm2:
            continue
        simp = g.simplify(simplify_mm, preserve_topology=True)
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
                if part.area < 1.0:
                    continue
                # sign=-1.0 in Y-up math space -> CW exterior, CCW interior holes!
                oriented = orient(part, sign=-1.0)
                outer_pts = [
                    (round(float(x), 2), round(float(y), 2)) for x, y in oriented.exterior.coords
                ]
                hole_pts = [
                    [(round(float(x), 2), round(float(y), 2)) for x, y in hole.coords]
                    for hole in oriented.interiors
                ]
                results.append(EdaPolygonPath(outer_mil=outer_pts, holes_mil=hole_pts))
    # Sort largest exterior first so nested islands always render cleanly on top of outer holes!
    results.sort(key=lambda p: p.approx_outer_area, reverse=True)
    return results


def mask_to_eda_polygons(
    mask: np.ndarray,
    *,
    ppmm: float,
    width_mm: float,
    mirror_x: bool = False,
    simplify_mm: float = 0.012,
    min_area_mm2: float = 0.005,
) -> list[EdaPolygonPath]:
    """Extract ALL nesting levels (outer + holes + nested islands) safely via RETR_TREE."""
    binary = (mask > 0).astype(np.uint8) * 255
    if int(np.count_nonzero(binary)) == 0:
        return []

    contours, hierarchy = cv2.findContours(binary, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    if not contours or hierarchy is None:
        return []

    hier = hierarchy[0]
    min_area_px = max(3.0, min_area_mm2 * ppmm * ppmm)

    # Compute nesting depth for every contour: even depth (0, 2, 4...) = solid outer ring,
    # odd depth (1, 3, 5...) = interior hole belonging to its immediate even-depth parent!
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
        if len(outer_mm) >= 6:
            outer_mm = _chaikin_smooth_closed_ring(outer_mm, iterations=1)
        outer_poly = make_valid(Polygon(outer_mm))
        if outer_poly.is_empty:
            continue

        # Collect direct odd-depth child contours as holes of this solid ring.
        hole_polys: list[Polygon] = []
        child_idx = int(hier[idx][2])
        while child_idx != -1:
            child_cnt = contours[child_idx]
            if cv2.contourArea(child_cnt) >= min_area_px and len(child_cnt) >= 3:
                h_mm = [(float(pt[0][0]) / ppmm, float(pt[0][1]) / ppmm) for pt in child_cnt]
                if len(h_mm) >= 6:
                    h_mm = _chaikin_smooth_closed_ring(h_mm, iterations=1)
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


def vectorize_artwork(
    front_art: PreparedArtwork,
    front_masks: CraftMasks,
    *,
    back_art: PreparedArtwork | None = None,
    back_masks: CraftMasks | None = None,
    mirror_back_once: bool = True,
    simplify_mm: float = 0.012,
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
        simplify_mm=0.02,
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

    front_copper = _shapely_to_eda_polygons(
        front_art.safe_copper_polygon_mm,
        width_mm=width_mm,
        mirror_x=False,
        simplify_mm=0.02,
        min_area_mm2=0.5,
    )
    solder_simplify = (
        max(simplify_mm, 0.042)
        if front_masks.preset_id == CraftPresetId.HALFTONE_RETRO
        else simplify_mm
    )
    front_solder = mask_to_eda_polygons(
        front_masks.solder_mask_open,
        ppmm=front_art.ppmm,
        width_mm=width_mm,
        mirror_x=False,
        simplify_mm=solder_simplify,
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

    if back_art is not None and back_masks is not None:
        back_copper = _shapely_to_eda_polygons(
            front_art.safe_copper_polygon_mm,
            width_mm=width_mm,
            mirror_x=False,
            simplify_mm=0.02,
            min_area_mm2=0.5,
        )
        back_solder_simplify = (
            max(simplify_mm, 0.042)
            if back_masks.preset_id == CraftPresetId.HALFTONE_RETRO
            else simplify_mm
        )
        back_solder = mask_to_eda_polygons(
            back_masks.solder_mask_open,
            ppmm=back_art.ppmm,
            width_mm=width_mm,
            mirror_x=mirror_back_once,
            simplify_mm=back_solder_simplify,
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
