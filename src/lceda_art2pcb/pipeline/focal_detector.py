"""Grounded-SAM AI Focal Point Detector (`VLM Vision + MobileSAM` with Zero-API Local Fallback).

Solves the hardest aesthetic problem in anime Black-Gold ENIG PCB art:
"What are the true eye-catching focal points (eyes, glowing props, drinks, emblems,
or one hero character in a multi-character scene)?"

- When `ART2PCB_VLM_API_KEY` (OpenAI-compatible VLM: DeepSeek / GLM-4V / Qwen-VL / GPT-4o)
  or `GEMINI_API_KEY` is configured, asks the VLM to propose 2..5 semantic focal points
  with normalized coordinates, then grounds each point into an exact MobileSAM contour!
- When NO API key is configured (zero-API offline mode), combines local anime eye detection
  (`dghs-imgutils/detect_eyes`), multi-character detection (`detect_person`), and CIE Lab
  luminous focal-prop clustering, grounding every candidate directly through MobileSAM!
"""

from __future__ import annotations

import base64
import io
import json
import os
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from lceda_art2pcb.pipeline.sam_segment import segment_object_by_points
from lceda_art2pcb.pipeline.semantic_gold import (
    detect_anime_eye_boxes,
    extract_anime_eye_gold_mask,
)


@dataclass
class FocalCandidate:
    """One grounded semantic focal-point region ready for 1-click ENIG gold toggling."""

    id: str
    label: str
    category: str  # "eye" | "prop" | "character" | "emblem"
    reason: str
    x_norm: float
    y_norm: float
    coverage_ratio: float
    recommended: bool
    backend: str
    mask_b64: str
    overlay_b64: str


def _encode_mask_and_overlay(mask: np.ndarray) -> tuple[str, str]:
    h, w = mask.shape
    overlay = np.zeros((h, w, 4), dtype=np.uint8)
    sel = mask > 127
    overlay[sel] = np.array([235, 190, 72, 118], dtype=np.uint8)
    if np.any(sel):
        edge = cv2.subtract(
            cv2.dilate(mask, np.ones((5, 5), dtype=np.uint8)),
            cv2.erode(mask, np.ones((3, 3), dtype=np.uint8)),
        )
        overlay[edge > 0] = np.array([255, 224, 112, 245], dtype=np.uint8)

    buf_m = io.BytesIO()
    Image.fromarray(mask, mode="L").save(buf_m, format="PNG")
    mask_b64 = "data:image/png;base64," + base64.b64encode(buf_m.getvalue()).decode("ascii")

    buf_o = io.BytesIO()
    Image.fromarray(overlay, mode="RGBA").save(buf_o, format="PNG")
    overlay_b64 = "data:image/png;base64," + base64.b64encode(buf_o.getvalue()).decode("ascii")
    return mask_b64, overlay_b64


def _query_vlm_focal_points(rgb: np.ndarray) -> list[dict] | None:
    """Optional multi-vendor VLM focal-point proposer (OpenAI-compatible Vision API)."""
    api_key = os.getenv("ART2PCB_VLM_API_KEY", "").strip()
    base_url = os.getenv("ART2PCB_VLM_BASE_URL", "").strip()
    model = os.getenv("ART2PCB_VLM_MODEL", "").strip()
    if not (api_key and base_url and model):
        return None

    try:
        import requests

        im = Image.fromarray(rgb)
        im.thumbnail((768, 768))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=85)
        b64_img = base64.b64encode(buf.getvalue()).decode("ascii")

        prompt = (
            "You are a master Black-Gold ENIG PCB art director. Inspect this anime illustration "
            "and identify 2 to 4 restrained, high-aesthetic ENIG gold focal points (e.g. glowing "
            "eyes, glowing drinks/weapons, floating cards, collar bell/emblem, or one character "
            "if multiple characters exist). NEVER pick hair, skin, or full clothing.\n"
            "Return ONLY a JSON array of objects with keys: "
            '{"label": "short Chinese name", "category": "eye|prop|emblem|character", '
            '"x_norm": 0.0..1.0, "y_norm": 0.0..1.0, "reason": "short Chinese reason"}.'
        )
        resp = requests.post(
            f"{base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "temperature": 0.2,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"},
                            },
                        ],
                    }
                ],
            },
            timeout=25,
        )
        if not resp.ok:
            return None
        text = resp.json()["choices"][0]["message"]["content"]
        start = text.find("[")
        end = text.rfind("]")
        if start == -1 or end == -1:
            return None
        parsed = json.loads(text[start : end + 1])
        return parsed if isinstance(parsed, list) else None
    except Exception:
        return None


def _find_luminous_focal_prop_seeds(
    rgb: np.ndarray,
    safe_mask: np.ndarray,
    eye_boxes: list[tuple[int, int, int, int, float]],
) -> list[tuple[float, float, str]]:
    """Find compact high-chroma luminous focal props (cups, glowing gems, floating cards)."""
    h, w = rgb.shape[:2]
    total_px = max(1, int(np.count_nonzero(safe_mask)))
    smooth = cv2.bilateralFilter(rgb, d=7, sigmaColor=24, sigmaSpace=16)
    hsv = cv2.cvtColor(smooth, cv2.COLOR_RGB2HSV)
    lab = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB).astype(np.float32)

    hue = hsv[:, :, 0].astype(np.float32)
    sat = hsv[:, :, 1].astype(np.float32) / 255.0
    val = hsv[:, :, 2].astype(np.float32) / 255.0
    l_ch = lab[:, :, 0]
    chroma = np.hypot(lab[:, :, 1] - 128.0, lab[:, :, 2] - 128.0)

    # Strict skin guard
    is_skin = (
        ((hue <= 20.0) | (hue >= 172.0))
        & (sat >= 0.06)
        & (sat <= 0.44)
        & (l_ch >= 152.0)
        & (val >= 0.62)
    )
    # Exclude eye regions (already handled by eye detector!)
    eye_excl = np.zeros((h, w), dtype=np.uint8)
    for x0, y0, x1, y1, _ in eye_boxes:
        cv2.rectangle(
            eye_excl,
            (max(0, x0 - 12), max(0, y0 - 12)),
            (min(w, x1 + 12), min(h, y1 + 12)),
            255,
            -1,
        )

    # Luminous vivid focal pixels (e.g. neon pink glowing drinks, red floating cards, bright sparks)
    vivid = (
        (safe_mask > 0)
        & (eye_excl == 0)
        & ~is_skin
        & (sat >= 0.44)
        & (val >= 0.62)
        & (l_ch >= 125.0)
        & (chroma >= 44.0)
    ).astype(np.uint8) * 255

    k = max(5, int(round(min(h, w) * 0.012)) | 1)
    vivid = cv2.morphologyEx(
        vivid, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    )
    vivid = cv2.morphologyEx(
        vivid, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    )

    num_l, labels, stats, centroids = cv2.connectedComponentsWithStats(vivid, connectivity=8)
    scored: list[tuple[float, float, float, str]] = []
    min_prop = int(total_px * 0.0025)
    max_prop = int(total_px * 0.065)  # Reject huge hair/background slabs!

    for lid in range(1, num_l):
        area = int(stats[lid, cv2.CC_STAT_AREA])
        if not (min_prop <= area <= max_prop):
            continue
        x, y, bw, bh, _ = stats[lid]
        # Reject bottom edge / thin border strips
        if (y + bh) >= int(h * 0.96) and area > int(total_px * 0.015):
            continue
        comp_mask = labels == lid
        mean_chroma = float(np.mean(chroma[comp_mask]))
        mean_l = float(np.mean(l_ch[comp_mask]))
        # Score favors ultra-vivid luminous props (neon drinks, cards, glowing gems)
        score = mean_chroma * 1.4 + (mean_l - 120.0) * 0.6
        cx, cy = float(centroids[lid][0]) / max(1, w - 1), float(centroids[lid][1]) / max(1, h - 1)
        pos_tag = "上方" if cy < 0.35 else "中部" if cy < 0.68 else "下方"
        scored.append((score, cx, cy, f"高光吸睛道具（{pos_tag}）"))

    scored.sort(key=lambda item: item[0], reverse=True)
    # Keep up to 3 spatially distinct prop seeds
    picked: list[tuple[float, float, str]] = []
    for _, cx, cy, name in scored:
        if any(abs(cx - px) < 0.14 and abs(cy - py) < 0.14 for px, py, _ in picked):
            continue
        picked.append((cx, cy, name))
        if len(picked) >= 3:
            break
    return picked


def detect_grounded_focal_points(
    rgb: np.ndarray,
    safe_mask: np.ndarray,
    *,
    ppmm: float = 14.0,
) -> list[FocalCandidate]:
    """Detect high-aesthetic PCB ENIG gold focal candidates and ground them via MobileSAM."""
    h, w = rgb.shape[:2]
    total_px = max(1, int(np.count_nonzero(safe_mask)))
    candidates: list[FocalCandidate] = []

    # 1) Try live Multi-Vendor VLM API first if configured
    vlm_items = _query_vlm_focal_points(rgb)
    if vlm_items:
        for idx, item in enumerate(vlm_items[:5]):
            try:
                nx = max(0.02, min(0.98, float(item.get("x_norm", 0.5))))
                ny = max(0.02, min(0.98, float(item.get("y_norm", 0.5))))
                seg = segment_object_by_points(rgb, [(nx, ny, 1)], safe_mask=safe_mask)
                if seg.coverage_ratio < 0.0005 or seg.coverage_ratio > 0.38:
                    continue
                mask_b64, overlay_b64 = _encode_mask_and_overlay(seg.mask)
                candidates.append(
                    FocalCandidate(
                        id=f"vlm_{idx}",
                        label=str(item.get("label", f"AI 吸睛点 #{idx + 1}"))[:24],
                        category=str(item.get("category", "prop")),
                        reason=str(item.get("reason", "VLM 视觉语义推荐"))[:48],
                        x_norm=round(nx, 4),
                        y_norm=round(ny, 4),
                        coverage_ratio=seg.coverage_ratio,
                        recommended=seg.coverage_ratio <= 0.15,
                        backend=f"vlm+{seg.backend}",
                        mask_b64=mask_b64,
                        overlay_b64=overlay_b64,
                    )
                )
            except Exception:
                continue
        if candidates:
            return candidates

    # 2) Zero-API Local Grounded-SAM Engine (Eyes + Multi-Character + Luminous Focal Props!)
    eye_boxes = detect_anime_eye_boxes(rgb)
    if eye_boxes:
        eye_mask = extract_anime_eye_gold_mask(
            rgb, np.zeros((h, w), dtype=np.uint8), safe_mask, ppmm=ppmm
        )
        cov = round(float(np.count_nonzero(eye_mask)) / total_px, 4)
        if cov > 0.0002:
            mask_b64, overlay_b64 = _encode_mask_and_overlay(eye_mask)
            cx = float(np.mean([(b[0] + b[2]) / 2.0 for b in eye_boxes])) / max(1, w)
            cy = float(np.mean([(b[1] + b[3]) / 2.0 for b in eye_boxes])) / max(1, h)
            candidates.append(
                FocalCandidate(
                    id="local_eyes",
                    label=f"角色瞳孔（检测到 {len(eye_boxes)} 只眼）",
                    category="eye",
                    reason="黑金板最经典克制点睛部位",
                    x_norm=round(cx, 4),
                    y_norm=round(cy, 4),
                    coverage_ratio=cov,
                    recommended=True,
                    backend="detect_eyes",
                    mask_b64=mask_b64,
                    overlay_b64=overlay_b64,
                )
            )

    # 2B) Luminous focal props grounded directly with MobileSAM!
    prop_seeds = _find_luminous_focal_prop_seeds(rgb, safe_mask, eye_boxes)
    for idx, (nx, ny, name) in enumerate(prop_seeds):
        seg = segment_object_by_points(rgb, [(nx, ny, 1)], safe_mask=safe_mask)
        # Keep only clean compact objects (reject if MobileSAM grabbed whole background/character)
        if not (0.002 <= seg.coverage_ratio <= 0.16):
            continue
        mask_b64, overlay_b64 = _encode_mask_and_overlay(seg.mask)
        candidates.append(
            FocalCandidate(
                id=f"local_prop_{idx}",
                label=f"{name} #{idx + 1}",
                category="prop",
                reason="高饱和发光视觉焦点 · MobileSAM 精准抠取",
                x_norm=round(nx, 4),
                y_norm=round(ny, 4),
                coverage_ratio=seg.coverage_ratio,
                recommended=seg.coverage_ratio <= 0.08,
                backend=f"local+{seg.backend}",
                mask_b64=mask_b64,
                overlay_b64=overlay_b64,
            )
        )

    # 2C) Multi-character detector (`detect_person`): offer per-character gold when 2+ exist
    try:
        from imgutils.detect import detect_person

        persons = [
            (box, float(score))
            for box, _, score in detect_person(Image.fromarray(rgb))
            if float(score) >= 0.45
        ]
        if len(persons) >= 2:
            for pidx, ((x0, y0, x1, y1), _) in enumerate(persons[:3]):
                cx = max(0.05, min(0.95, ((x0 + x1) * 0.5) / max(1, w)))
                cy = max(0.05, min(0.95, ((y0 + y1) * 0.45) / max(1, h)))
                seg = segment_object_by_points(rgb, [(cx, cy, 1)], safe_mask=safe_mask)
                if 0.04 <= seg.coverage_ratio <= 0.60:
                    mask_b64, overlay_b64 = _encode_mask_and_overlay(seg.mask)
                    candidates.append(
                        FocalCandidate(
                            id=f"local_char_{pidx}",
                            label=f"独立角色主体 #{pidx + 1}",
                            category="character",
                            reason="多角色对比 · 单人全金方案",
                            x_norm=round(cx, 4),
                            y_norm=round(cy, 4),
                            coverage_ratio=seg.coverage_ratio,
                            recommended=False,
                            backend=f"detect_person+{seg.backend}",
                            mask_b64=mask_b64,
                            overlay_b64=overlay_b64,
                        )
                    )
    except Exception:
        pass

    return candidates
