"""PCB-DFM-aware prompt engineering for semantic decluttering & tri-tone woodcut stylization."""

from __future__ import annotations

from dataclasses import dataclass

from lceda_art2pcb.domain.models import CraftPresetId


@dataclass(frozen=True)
class PcbStylizeBrief:
    """Structured prompt + manufacturing constraints ready for any image-editing AI backend."""

    preset_id: CraftPresetId
    board_width_mm: float
    board_height_mm: float
    min_printable_line_mm: float
    aspect_ratio_hint: str
    prompt: str
    negative_constraints: list[str]


def _format_aspect_ratio(width_mm: float, height_mm: float) -> str:
    ratio = width_mm / max(height_mm, 1e-6)
    if abs(ratio - 16 / 9) < 0.12:
        return "16:9 horizontal"
    if abs(ratio - 9 / 16) < 0.08:
        return "9:16 vertical"
    if abs(ratio - 1.0) < 0.08:
        return "1:1 square"
    if abs(ratio - 4 / 3) < 0.08:
        return "4:3 horizontal"
    if abs(ratio - 3 / 4) < 0.06:
        return "3:4 vertical"
    return f"{width_mm:.1f}:{height_mm:.1f}"


def build_pcb_stylize_prompt(
    preset_id: CraftPresetId,
    *,
    board_width_mm: float = 100.0,
    board_height_mm: float = 56.0,
    min_feature_mm: float = 0.22,
    side: str = "front",
    extra_instructions: str | None = None,
) -> PcbStylizeBrief:
    """Generate a manufacturing-aware AI image-editing prompt for busy/complex user inputs.

    Unlike naive CV edge filters, this brief directs multimodal image editors (e.g. Google
    Nano Banana / Gemini Image, Flux, Qwen-Image, ComfyUI) to perform semantic decluttering:
    removing unprintable micro-text, busy background fog/lace noise, and soft gradients, while
    re-inking subjects into bold, manufacturable 3-tone PCB woodcut geometry.
    """
    aspect = _format_aspect_ratio(board_width_mm, board_height_mm)
    min_line = max(0.20, min_feature_mm)
    min_text_mm = round(max(1.8, min_line * 8.0), 1)

    if preset_id == CraftPresetId.BLACK_GOLD_ENIG:
        prompt = (
            f"Redraw and edit the input image ({side} side) into an ultra-crisp, museum-grade "
            f"3-color flat vector woodcut / manga ink artwork engineered specifically for "
            f"physical Black-Gold ENIG PCB silkscreen manufacturing "
            f"({board_width_mm:.0f} x {board_height_mm:.0f} mm board, {aspect} framing).\n\n"
            "STRICT 3-COLOR PALETTE (ZERO gradients, ZERO gray tones, ZERO soft glows, "
            "ZERO halftones, ZERO extra colors):\n"
            "1. PURE JET BLACK (#000000) — Matte black solder mask: bold, decisive, tapered "
            f"calligraphic ink outlines (clean minimum stroke thickness >= {min_line:.2f} mm "
            f"on a {board_width_mm:.0f} mm card), expressive solid black eyes/eyelashes/pupils, "
            "clean dramatic woodcut shadow blocks, and solid dark clothing/backdrops.\n"
            "2. PURE CRISP WARM WHITE (#FBF9F4) — White silkscreen ink: clean lit subject skin, "
            "lit hair, lit light-colored clothing/wings, clean empty background canvas, and crisp "
            "white lettering inside compact corner studio badges.\n"
            "3. FLAT SOLID METALLIC GOLD (#C99A2E) — Exposed ENIG gold plating, used with HIGH "
            "RESTRAINT (5%–15% of area ONLY): apply ONLY to hero display typography, metallic "
            "hairpins/stars/jewelry/chains/buckles, and primary focal emblems. NEVER apply gold "
            "to hair, skin, faces, or dark fabric shadows.\n\n"
            "SEMANTIC DECLUTTERING FOR PHYSICAL PCB MANUFACTURABILITY:\n"
            "- Remove all faint background textures, swirling fog/smoke, low-contrast geometric "
            "facets, lens flares, and outer text glow halos.\n"
            f"- Remove all microscopic unprintable fine print, watermarks, and copyright text "
            f"smaller than ~{min_text_mm} mm tall on the finished board.\n"
            "- Simplify busy lace, mesh, and soft color gradients into bold, clean, flat "
            "black-and-white graphic shapes with zero stippling, speckles, or hairline scratches.\n"
            "- NEVER invent extra woodcut hatching, feather lines, or decorative textures inside "
            "originally smooth solid dark silhouettes; keep flat dark masses clean jet black.\n"
            "- Preserve the exact subject identity, pose, facial expression, composition, and "
            f"exact {aspect} framing of the original image."
        )
        negatives = [
            "gradients",
            "gray midtones",
            "outer glow halo",
            "microscopic copyright text",
            "stippling or speckles",
            "fragile hairlines thinner than 0.20mm",
            "gold bleeding onto skin or hair",
        ]
    elif preset_id == CraftPresetId.HALFTONE_RETRO:
        prompt = (
            f"Clean and simplify the input image ({side} side) for a {board_width_mm:.0f} x "
            f"{board_height_mm:.0f} mm high-contrast monochrome halftone PCB print ({aspect}): "
            "boost tonal separation between deep blacks and crisp highlights, declutter messy "
            "background noise and tiny unreadable text, and sharpen primary subject contours."
        )
        negatives = ["muddy low-contrast midtones", "microscopic text", "blurry edges"]
    else:
        prompt = (
            f"Clean and upscale the input image ({side} side) for a {board_width_mm:.0f} x "
            f"{board_height_mm:.0f} mm vibrant white-solder-mask color silkscreen PCB ({aspect}): "
            "remove stray watermarks or microscopic corner clutter, boost color clarity and edge "
            "crispness while preserving exact character likeness and composition."
        )
        negatives = ["watermarks", "compression artifacts", "blurry edges"]

    if extra_instructions:
        prompt = f"{prompt}\n\nADDITIONAL ART DIRECTION:\n{extra_instructions.strip()}"

    return PcbStylizeBrief(
        preset_id=preset_id,
        board_width_mm=board_width_mm,
        board_height_mm=board_height_mm,
        min_printable_line_mm=min_line,
        aspect_ratio_hint=aspect,
        prompt=prompt,
        negative_constraints=negatives,
    )
