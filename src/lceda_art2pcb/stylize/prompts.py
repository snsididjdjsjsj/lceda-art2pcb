"""PCB-DFM-aware prompt compiler for Anime Text-to-PCB (NovelAI V5 / Multimodal) & I2I Editing."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from lceda_art2pcb.domain.models import CraftPresetId

PromptMode = Literal["edit", "generate"]
PromptSyntax = Literal["natural", "novelai_v5"]


@dataclass(frozen=True)
class PcbStylizeBrief:
    """Structured prompt + manufacturing constraints ready for any AI image backend."""

    preset_id: CraftPresetId
    board_width_mm: float
    board_height_mm: float
    min_printable_line_mm: float
    aspect_ratio_hint: str
    prompt: str
    mode: PromptMode = "edit"
    syntax: PromptSyntax = "natural"
    character_prompt: str | None = None
    undesired_content: str | None = None
    negative_constraints: list[str] = field(default_factory=list)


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


def _build_novelai_v5_brief(
    preset_id: CraftPresetId,
    *,
    board_width_mm: float,
    board_height_mm: float,
    min_line: float,
    aspect: str,
    mode: PromptMode,
    subject: str | None,
    extra_instructions: str | None,
) -> PcbStylizeBrief:
    """Compile authentic NovelAI V4.5/V5 tags & prose (using {}/N::, never SD parentheses)."""
    subj_desc = (
        subject or "anime character, confident expression, expressive dark eyelashes"
    ).strip()
    extra = f", {extra_instructions.strip()}" if extra_instructions else ""

    if preset_id == CraftPresetId.BLACK_GOLD_ENIG:
        base_prompt = (
            "1girl, solo, upper body, dynamic portrait, {limited palette}, "
            "{{black, white, and metallic gold only}}, woodcut print, ink illustration, "
            "clean bold vector lineart, crisp tapered black outlines, 1.3::flat color::, "
            "1.3::high contrast::, dramatic solid black cel shadows, pure white background, "
            "minimalist graphic design, {gold jewelry and star hairpins only}, medium complexity, "
            "The illustration is a stark 3-color flat woodcut print engineered for black-and-gold "
            f"ENIG PCB engraving ({board_width_mm:.0f}x{board_height_mm:.0f}mm), with bold black "
            "ink lines, spotless white skin and background, and restrained flat matte gold only "
            "on metallic ornaments and hero lettering; never add hatching inside flat black "
            f"silhouettes{extra}. very aesthetic, masterpiece, no text"
        )
        char_prompt = f"girl, {subj_desc}, small metallic gold star hairpins"
        undesired = (
            "lowres, bad anatomy, bad hands, blurry, gradient, soft shading, greyscale gradient, "
            "painterly, watercolor, 3d, photorealistic, glowing aura, lens flare, bloom, bokeh, "
            "sparkle particles, busy background, lace micro-pattern, stippling, halftone, "
            "sketch lines, messy hatching, watermark, signature, copyright notice, "
            "pink, blue, purple, green, red, colorful"
        )
        negatives = ["gradients", "soft shading", "greyscale", "micro-particles", "extra colors"]
    elif preset_id == CraftPresetId.WHITE_COLOR_SILK:
        base_prompt = (
            "1girl, solo, compact centered composition, generous white margin at top, "
            "{pure solid white background}, {clean outer silhouette}, vibrant anime cel shading, "
            "crisp dark outlines, flat vivid colors, acrylic keychain merch design, "
            "medium complexity, The character has a unified compact silhouette with zero detached "
            "floating petals or debris, isolated cleanly on pure solid white background ready for "
            f"die-cut PCB keychain contour extraction{extra}. very aesthetic, masterpiece, no text"
        )
        char_prompt = f"girl, {subj_desc}"
        undesired = (
            "lowres, bad anatomy, bad hands, busy background, scenery, shadow on background, "
            "floating petals, scattered particles, detached objects, cropped head, cut off, "
            "blurry, watermark, signature, copyright notice"
        )
        negatives = ["busy background", "floating debris", "cropped head", "watermarks"]
    elif preset_id == CraftPresetId.CYBER_TRANSLUCENT:
        base_prompt = (
            "1girl, solo, dramatic silhouette, {stark black and white}, "
            "{pure two-tone monochrome}, solid jet black background, glowing bright white eyes, "
            "glowing geometric magic circle halo, bold stencil art, laser-cut papercut aesthetic, "
            "clean thick black bridges, low complexity, A stark 2-color black-and-white stencil "
            "illustration for 0.8mm backlit FR-4 translucent PCB with bold contiguous white "
            f"light windows and solid jet black blocking frame{extra}. "
            "very aesthetic, masterpiece, no text"
        )
        char_prompt = f"girl, {subj_desc}, glowing white eyes"
        undesired = (
            "color, colorful, greyscale, gradient, soft glow, fog, smoke, blur, fine hatching, "
            "tiny dots, stippling, complex texture, busy details, lowres, watermark"
        )
        negatives = ["greyscale", "gradients", "soft glow", "stippling", "tiny floating dots"]
    else:  # HALFTONE_RETRO
        base_prompt = (
            "1girl, solo, close-up portrait, head and shoulders, {dramatic chiaroscuro lighting}, "
            "strong rim light, monochrome, high contrast black and white, clean dark solid "
            "background, crisp facial features, bold ink contours, pop art poster composition, "
            f"medium complexity{extra}. very aesthetic, masterpiece, no text"
        )
        char_prompt = f"girl, {subj_desc}"
        undesired = (
            "flat low contrast, washed out, busy background, tiny face, distant view, blurry, "
            "fog, motion blur, watermark, signature"
        )
        negatives = ["low contrast", "busy background", "tiny distant face", "blur"]

    return PcbStylizeBrief(
        preset_id=preset_id,
        board_width_mm=board_width_mm,
        board_height_mm=board_height_mm,
        min_printable_line_mm=min_line,
        aspect_ratio_hint=aspect,
        prompt=base_prompt,
        mode=mode,
        syntax="novelai_v5",
        character_prompt=char_prompt,
        undesired_content=undesired,
        negative_constraints=negatives,
    )


def build_pcb_stylize_prompt(
    preset_id: CraftPresetId,
    *,
    board_width_mm: float = 100.0,
    board_height_mm: float = 56.0,
    min_feature_mm: float = 0.22,
    side: str = "front",
    mode: PromptMode = "edit",
    syntax: PromptSyntax = "natural",
    subject: str | None = None,
    extra_instructions: str | None = None,
) -> PcbStylizeBrief:
    """Compile a PCB-manufacturing-aware AI prompt for either text-to-art or image-to-art.

    Supports both:
    - `syntax="natural"` (Google Nano Banana 3, Gemini Image, GPT-Image-1.5, Flux)
    - `syntax="novelai_v5"` (NovelAI V4.5/V5 & ComfyUI Novel Studio native tag/prose syntax)
    """
    aspect = _format_aspect_ratio(board_width_mm, board_height_mm)
    min_line = max(0.20, min_feature_mm)
    min_text_mm = round(max(1.8, min_line * 8.0), 1)

    if syntax == "novelai_v5":
        return _build_novelai_v5_brief(
            preset_id,
            board_width_mm=board_width_mm,
            board_height_mm=board_height_mm,
            min_line=min_line,
            aspect=aspect,
            mode=mode,
            subject=subject,
            extra_instructions=extra_instructions,
        )

    lead = (
        f"Create an original anime PCB merch artwork ({side} side) featuring: "
        f"{subject or 'an expressive anime character portrait'} — "
        if mode == "generate"
        else f"Redraw and edit the input image ({side} side) into "
    )

    if preset_id == CraftPresetId.BLACK_GOLD_ENIG:
        prompt = (
            f"{lead}an ultra-crisp, museum-grade 3-color flat vector woodcut / manga ink artwork "
            f"engineered specifically for physical Black-Gold ENIG PCB silkscreen manufacturing "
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
            "SEMANTIC DECLUTTERING & ANTI-HALLUCINATION FOR PHYSICAL PCB MANUFACTURABILITY:\n"
            "- Remove all faint background textures, swirling fog/smoke, low-contrast geometric "
            "facets, lens flares, and outer text glow halos.\n"
            f"- Remove all microscopic unprintable fine print, watermarks, and copyright text "
            f"smaller than ~{min_text_mm} mm tall on the finished board.\n"
            "- Simplify busy lace, mesh, and soft color gradients into bold, clean, flat "
            "black-and-white graphic shapes with zero stippling, speckles, or hairline scratches.\n"
            "- NEVER invent extra woodcut hatching, feather lines, or decorative textures inside "
            "originally smooth solid dark silhouettes; keep flat dark masses clean jet black.\n"
            "- Preserve the exact subject identity, pose, facial expression, composition, and "
            f"exact {aspect} framing."
        )
        negatives = [
            "gradients",
            "gray midtones",
            "outer glow halo",
            "microscopic copyright text",
            "stippling or speckles",
            "fragile hairlines thinner than 0.20mm",
            "invented hatching inside flat dark silhouettes",
            "gold bleeding onto skin or hair",
        ]
    elif preset_id == CraftPresetId.CYBER_TRANSLUCENT:
        prompt = (
            f"{lead}a stark 2-color laser-cut stencil illustration for a 0.8mm backlit FR-4 "
            f"translucent PCB light-art plaque ({board_width_mm:.0f} x {board_height_mm:.0f} mm, "
            f"{aspect} framing).\n\n"
            "STRICT 2 FLAT SOLID COLORS ONLY:\n"
            "1. PURE JET BLACK (#000000): opaque light-blocking copper + black solder mask, "
            "including a solid outer border frame (>= 1.5 mm).\n"
            "2. PURE BRIGHT WHITE (#FFFFFF): bold contiguous backlit FR-4 translucent light "
            "windows (glowing eyes, magic circle, wings, or geometric highlights).\n"
            "- Every black bridge and white light window must be >= 0.40 mm wide at physical size; "
            "ZERO grays, ZERO gradients, ZERO soft glow falloff, ZERO tiny dots."
        )
        negatives = ["grays", "gradients", "soft glow", "tiny floating dots", "hairlines"]
    elif preset_id == CraftPresetId.HALFTONE_RETRO:
        prompt = (
            f"{lead}a {board_width_mm:.0f} x {board_height_mm:.0f} mm high-contrast monochrome "
            f"halftone-ready portrait ({aspect}): dramatic chiaroscuro lighting, clean dark "
            "solid background, bold primary contours, zero muddy midtones or microscopic text."
        )
        negatives = ["muddy low-contrast midtones", "microscopic text", "busy background"]
    else:
        prompt = (
            f"{lead}a clean, print-ready vibrant anime cel-shaded merch artwork for a "
            f"{board_width_mm:.0f} x {board_height_mm:.0f} mm white-soldermask color silkscreen "
            f"PCB ({aspect}): place the character on a pure solid flat white background (#FFFFFF) "
            "with a compact continuous silhouette, generous top margin for a lanyard hole lug, "
            "zero detached floating debris, and zero watermarks."
        )
        negatives = ["busy background", "floating debris", "watermarks", "blurry edges"]

    if extra_instructions:
        prompt = f"{prompt}\n\nADDITIONAL ART DIRECTION:\n{extra_instructions.strip()}"

    return PcbStylizeBrief(
        preset_id=preset_id,
        board_width_mm=board_width_mm,
        board_height_mm=board_height_mm,
        min_printable_line_mm=min_line,
        aspect_ratio_hint=aspect,
        prompt=prompt,
        mode=mode,
        syntax="natural",
        negative_constraints=negatives,
    )
