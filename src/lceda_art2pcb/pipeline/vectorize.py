"""Convert binary craft masks into clean JLCEDA Pro native vector polygons (mil, Y-up)."""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.polygon import orient
from shapely.validation import make_valid

from lceda_art2pcb.pipeline.layer_split import CraftMasks, DfmCleanupStats
from lceda_art2pcb.pipeline.preprocess import PreparedArtwork

MM_TO_MIL = 1000.0 / 25.4


@dataclass
class EdaPolygonPath:
    """Single polygon (exterior + optional interior holes) in JLCEDA Pro PCB mil coordinates."""

    outer_mil: list[tuple[float, float]]
    holes_mil: list[list[tuple[float, float]]] = field(default_factory=list)

    @property
    def vertex_count(self) -> int:
        return len(self.outer_mil) + sum(len(h) for h in self.holes_mil)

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


def _shapely_to_eda_polygons(
    geom: Polygon | MultiPolygon,
    *,
    width_mm: float,
    mirror_x: bool,
    simplify_mm: float = 0.025,
    min_area_mm2: float = 0.015,
) -> list[EdaPolygonPath]:
    """Normalize a Shapely geometry into CW-outer / CCW-hole JLCEDA mil polygons."""
    if geom.is_empty:
        return []
    valid = make_valid(geom)
    geoms = [valid] if isinstance(valid, Polygon) else list(getattr(valid, "geoms", []))

    results: list[EdaPolygonPath] = []
    for g in geoms:
        if not isinstance(g, Polygon) or g.is_empty or g.area < min_area_mm2:
            continue
        simp = g.simplify(simplify_mm, preserve_topology=True)
        sub_geoms = [simp] if isinstance(simp, Polygon) else list(getattr(simp, "geoms", []))
        for sg in sub_geoms:
            if not isinstance(sg, Polygon) or sg.is_empty or sg.area < min_area_mm2:
                continue
            # Convert coordinates to Y-up PCB mil space BEFORE orienting so CW/CCW is exact.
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
            mil_poly = make_valid(Polygon(ext_mil, holes_mil))
            mil_parts = (
                [mil_poly]
                if isinstance(mil_poly, Polygon)
                else [p for p in getattr(mil_poly, "geoms", []) if isinstance(p, Polygon)]
            )
            for part in mil_parts:
                if part.is_empty or part.area < 1.0:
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
    return results


def mask_to_eda_polygons(
    mask: np.ndarray,
    *,
    ppmm: float,
    width_mm: float,
    mirror_x: bool = False,
    simplify_mm: float = 0.03,
    min_area_mm2: float = 0.02,
) -> list[EdaPolygonPath]:
    """Extract outer + hole contours from a binary 0/255 mask into JLCEDA Pro polygons."""
    binary = (mask > 0).astype(np.uint8) * 255
    if int(np.count_nonzero(binary)) == 0:
        return []

    contours, hierarchy = cv2.findContours(binary, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if not contours or hierarchy is None:
        return []

    hier = hierarchy[0]
    min_area_px = max(4.0, min_area_mm2 * ppmm * ppmm)
    results: list[EdaPolygonPath] = []

    for idx, cnt in enumerate(contours):
        # Only process top-level outer contours (parent == -1); attach direct children as holes.
        if hier[idx][3] != -1:
            continue
        if cv2.contourArea(cnt) < min_area_px or len(cnt) < 3:
            continue

        outer_mm = [(float(pt[0][0]) / ppmm, float(pt[0][1]) / ppmm) for pt in cnt]
        holes_mm: list[list[tuple[float, float]]] = []
        child_idx = int(hier[idx][2])
        while child_idx != -1:
            child_cnt = contours[child_idx]
            if cv2.contourArea(child_cnt) >= min_area_px and len(child_cnt) >= 3:
                holes_mm.append(
                    [(float(pt[0][0]) / ppmm, float(pt[0][1]) / ppmm) for pt in child_cnt]
                )
            child_idx = int(hier[child_idx][0])

        poly = Polygon(outer_mm, holes_mm)
        results.extend(
            _shapely_to_eda_polygons(
                poly,
                width_mm=width_mm,
                mirror_x=mirror_x,
                simplify_mm=simplify_mm,
                min_area_mm2=min_area_mm2,
            )
        )
    return results


def vectorize_artwork(
    front_art: PreparedArtwork,
    front_masks: CraftMasks,
    *,
    back_art: PreparedArtwork | None = None,
    back_masks: CraftMasks | None = None,
    mirror_back_once: bool = True,
    simplify_mm: float = 0.03,
) -> BoardVectorGeometry:
    """Convert prepared artwork and split masks into complete JLCEDA Pro vector geometry."""
    width_mm = front_art.width_mm
    height_mm = front_art.height_mm
    width_mil = round(width_mm * MM_TO_MIL, 2)
    height_mil = round(height_mm * MM_TO_MIL, 2)

    # Board outline polyline (closed, CW in Y-up PCB space).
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
    front_solder = mask_to_eda_polygons(
        front_masks.solder_mask_open,
        ppmm=front_art.ppmm,
        width_mm=width_mm,
        mirror_x=False,
        simplify_mm=simplify_mm,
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
        back_solder = mask_to_eda_polygons(
            back_masks.solder_mask_open,
            ppmm=back_art.ppmm,
            width_mm=width_mm,
            mirror_x=mirror_back_once,
            simplify_mm=simplify_mm,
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
        # Even single-sided art gets a clean balanced bottom copper plane to prevent PCB warping.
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
