"""Real 13.56MHz NFC planar spiral antenna generator (NTAG215 / NTAG213 compatible).

Computes a physically accurate rectangular planar spiral inductor using the modified
Wheeler / Mohan formula, generates closed copper + solder-mask opening masks & native
EDA geometry, and enforces:
1. Automatic front-side RF copper keepout (+1.8mm) so front copper eddy currents never
   block 13.56MHz magnetic coupling (while keeping front matte-black mask + white silk intact).
2. Automatic back-side decorative copper clearance (+0.8mm) so antenna turns never short
   against decorative copper fills (preserving native JLCEDA Pro DRC = 0).
3. Two SMD solder pads (`NTAG215` 50pF tag IC) with solder-mask openings.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np
from pydantic import BaseModel, Field


class NfcAntennaSpec(BaseModel):
    """Configurable physical parameters for a 13.56MHz NFC planar spiral antenna."""

    enabled: bool = True
    side: str = Field(default="back", pattern="^(front|back)$")
    cx_norm: float = Field(default=0.5, ge=0.15, le=0.85)
    cy_norm: float = Field(default=0.72, ge=0.15, le=0.85)
    outer_width_mm: float = Field(default=38.0, ge=18.0, le=65.0)
    outer_height_mm: float = Field(default=26.0, ge=14.0, le=55.0)
    turns: int = Field(default=7, ge=3, le=9)
    trace_width_mm: float = Field(default=0.35, ge=0.25, le=1.0)
    spacing_mm: float = Field(default=0.35, ge=0.25, le=1.0)
    expose_gold_coil: bool = True  # Expose coil as mirror ENIG gold (cyberpunk tactical look!)
    chip_package: str = "NTAG215 (50pF)"


@dataclass
class NfcAntennaDesign:
    """Rasterized masks + physical RF telemetry for a generated 13.56MHz NFC antenna."""

    spec: NfcAntennaSpec
    coil_copper_mask: np.ndarray  # uint8 (H, W), 0/255 on antenna side (un-mirrored physical view)
    coil_solder_open_mask: np.ndarray  # uint8 (H, W), SMD pads + optional exposed gold coil
    same_side_keepout_mask: np.ndarray  # uint8 (H, W), clears decorative copper around antenna
    opposite_side_rf_keepout_mask: np.ndarray  # uint8 (H, W), clears front copper for RF field
    inductance_uh: float
    resonant_mhz_50pf: float
    actual_width_mm: float
    actual_height_mm: float
    pad_centers_mm: list[tuple[float, float]]

    def telemetry(self) -> dict[str, float | int | str | bool]:
        return {
            "enabled": self.spec.enabled,
            "side": self.spec.side,
            "chip": self.spec.chip_package,
            "turns": self.spec.turns,
            "outer_mm": f"{self.actual_width_mm:.1f}×{self.actual_height_mm:.1f}",
            "trace_space_mm": f"{self.spec.trace_width_mm:.2f}/{self.spec.spacing_mm:.2f}",
            "inductance_uh": self.inductance_uh,
            "resonant_mhz_50pf": self.resonant_mhz_50pf,
            "expose_gold_coil": self.spec.expose_gold_coil,
        }


def _estimate_planar_inductance_uh(
    w_mm: float,
    h_mm: float,
    turns: int,
    trace_mm: float,
    space_mm: float,
) -> float:
    """Modified Wheeler formula (Mohan et al., IEEE JSSC) for planar rectangular spiral (uH)."""
    pitch = trace_mm + space_mm
    d_out = 0.5 * (w_mm + h_mm)
    d_in = max(2.0, d_out - 2.0 * turns * pitch)
    d_avg = 0.5 * (d_out + d_in)
    rho = (d_out - d_in) / max(1e-3, d_out + d_in)
    # Constants for square/rectangular spiral: K1 = 2.34, K2 = 2.75
    mu0 = 4.0 * math.pi * 1e-7  # H/m
    l_henry = 2.34 * mu0 * (turns**2) * (d_avg * 1e-3) / (1.0 + 2.75 * rho)
    # Gentle aspect-ratio correction for rectangular coils
    aspect = max(w_mm, h_mm) / max(1.0, min(w_mm, h_mm))
    l_henry *= 1.0 - 0.04 * min(2.0, aspect - 1.0)
    return round(l_henry * 1e6, 2)


def generate_nfc_antenna_design(
    board_width_mm: float,
    board_height_mm: float,
    width_px: int,
    height_px: int,
    ppmm: float,
    spec: NfcAntennaSpec,
) -> NfcAntennaDesign:
    """Generate physical 13.56MHz NFC spiral copper, SMD pads, and dual-side RF keepout masks."""
    # Clamp outer coil dimensions cleanly inside safe board margin (3.5mm perimeter)
    max_w = max(14.0, board_width_mm - 7.0)
    max_h = max(12.0, board_height_mm - 7.0)
    actual_w = min(spec.outer_width_mm, max_w)
    actual_h = min(spec.outer_height_mm, max_h)

    pitch = spec.trace_width_mm + spec.spacing_mm
    max_turns = max(2, int((min(actual_w, actual_h) - 6.0) / (2.0 * pitch)))
    turns = min(spec.turns, max_turns)

    cx_mm = max(
        actual_w * 0.5 + 3.0,
        min(board_width_mm - actual_w * 0.5 - 3.0, spec.cx_norm * board_width_mm),
    )
    cy_mm = max(
        actual_h * 0.5 + 3.0,
        min(board_height_mm - actual_h * 0.5 - 3.0, spec.cy_norm * board_height_mm),
    )

    coil_copper = np.zeros((height_px, width_px), dtype=np.uint8)
    coil_solder = np.zeros((height_px, width_px), dtype=np.uint8)
    same_keepout = np.zeros((height_px, width_px), dtype=np.uint8)
    opp_keepout = np.zeros((height_px, width_px), dtype=np.uint8)

    def _mm_to_px(x_mm: float, y_mm: float) -> tuple[int, int]:
        return (
            max(0, min(width_px - 1, int(round(x_mm * ppmm)))),
            max(0, min(height_px - 1, int(round(y_mm * ppmm)))),
        )

    trace_px = max(2, int(round(spec.trace_width_mm * ppmm)))

    # Build continuous rectangular spiral polyline (starting from outer pad, winding inward)
    pts_mm: list[tuple[float, float]] = []
    half_w = actual_w * 0.5
    half_h = actual_h * 0.5

    # Leave a small 3.2mm pad bay along the bottom-center edge of the outermost turn
    bay_half = 2.0
    pts_mm.append((cx_mm + bay_half, cy_mm + half_h))
    for t in range(turns):
        off = t * pitch
        left = cx_mm - half_w + off
        right = cx_mm + half_w - off
        top = cy_mm - half_h + off
        bot = cy_mm + half_h - off
        next_bot = cy_mm + half_h - (t + 1) * pitch
        if right <= left + 2.0 or bot <= top + 2.0:
            break
        pts_mm.append((right, bot))
        pts_mm.append((right, top))
        pts_mm.append((left, top))
        if t < turns - 1:
            pts_mm.append((left, next_bot))
            pts_mm.append((cx_mm + bay_half, next_bot))
        else:
            pts_mm.append((left, bot))
            pts_mm.append((cx_mm - bay_half, bot))

    if len(pts_mm) >= 2:
        poly_px = np.array([_mm_to_px(x, y) for x, y in pts_mm], dtype=np.int32)
        cv2.polylines(
            coil_copper,
            [poly_px],
            isClosed=False,
            color=255,
            thickness=trace_px,
            lineType=cv2.LINE_8,
        )

    # Add two crisp SMD pads for NTAG215 tag IC (outer start & inner lead-out pad)
    pad_w_px = max(4, int(round(1.6 * ppmm)))
    pad_h_px = max(3, int(round(1.1 * ppmm)))
    pad1_mm = (cx_mm + bay_half, cy_mm + half_h)
    pad2_mm = (cx_mm - bay_half, cy_mm + half_h - (turns - 1) * pitch)
    pad_centers_mm = [pad1_mm, pad2_mm]

    for px_mm, py_mm in pad_centers_mm:
        px, py = _mm_to_px(px_mm, py_mm)
        cv2.rectangle(
            coil_copper,
            (px - pad_w_px // 2, py - pad_h_px // 2),
            (px + pad_w_px // 2, py + pad_h_px // 2),
            255,
            -1,
        )
        # Always open solder mask on the two SMD IC pads so NTAG215 can be soldered!
        cv2.rectangle(
            coil_solder,
            (px - pad_w_px // 2 - 1, py - pad_h_px // 2 - 1),
            (px + pad_w_px // 2 + 1, py + pad_h_px // 2 + 1),
            255,
            -1,
        )

    if spec.expose_gold_coil:
        coil_solder = cv2.bitwise_or(coil_solder, coil_copper)

    # Same-side clearance keepout: keeps decorative back copper >= 0.85mm away from antenna (DRC=0!)
    pad_clr = 0.85
    sk_p0 = _mm_to_px(cx_mm - half_w - pad_clr, cy_mm - half_h - pad_clr)
    sk_p1 = _mm_to_px(cx_mm + half_w + pad_clr, cy_mm + half_h + pad_clr)
    cv2.rectangle(same_keepout, sk_p0, sk_p1, 255, -1)

    # Opposite-side RF keepout: removes front copper over coil (+1.8mm) so 13.56MHz field passes!
    rf_pad = 1.8
    rf_p0 = _mm_to_px(cx_mm - half_w - rf_pad, cy_mm - half_h - rf_pad)
    rf_p1 = _mm_to_px(cx_mm + half_w + rf_pad, cy_mm + half_h + rf_pad)
    cv2.rectangle(opp_keepout, rf_p0, rf_p1, 255, -1)

    ind_uh = _estimate_planar_inductance_uh(
        actual_w, actual_h, turns, spec.trace_width_mm, spec.spacing_mm
    )
    # f0 = 1 / (2*pi*sqrt(L*C)) for C = 50pF (NTAG215)
    l_h = max(1e-9, ind_uh * 1e-6)
    c_f = 50e-12
    f0_mhz = round(1.0 / (2.0 * math.pi * math.sqrt(l_h * c_f)) / 1e6, 2)

    return NfcAntennaDesign(
        spec=spec,
        coil_copper_mask=coil_copper,
        coil_solder_open_mask=coil_solder,
        same_side_keepout_mask=same_keepout,
        opposite_side_rf_keepout_mask=opp_keepout,
        inductance_uh=ind_uh,
        resonant_mhz_50pf=f0_mhz,
        actual_width_mm=round(actual_w, 2),
        actual_height_mm=round(actual_h, 2),
        pad_centers_mm=pad_centers_mm,
    )
