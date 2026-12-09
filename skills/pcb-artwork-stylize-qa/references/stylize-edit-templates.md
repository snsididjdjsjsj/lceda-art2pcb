# 图生图（繁碎原图 → PCB 工艺主稿）编辑指令模板库

> 适用于 Nano Banana 3 / Gemini Image / GPT-Image-1.5 / Flux Kontext 等多模态图生图模型。

---

## 模板 1：繁碎二次元彩图 → 黑金沉金三色版画主稿（`black_gold_enig`）

```text
Edit the source image into an ultra-crisp, museum-grade 3-color flat vector woodcut / manga ink artwork engineered for physical Black-Gold ENIG PCB silkscreen manufacturing ({width_mm} x {height_mm} mm, {aspect_ratio}).

INVARIANTS (MUST PRESERVE EXACTLY):
- Preserve exact character likeness, facial expression, eye gaze, hand anatomy, hair flow, outfit silhouette, composition, and original {aspect_ratio} framing.
- Keep ONLY these requested text elements verbatim with sharp flat vector typography and zero glow halo: {verbatim_titles_or_none}.

STRICT 3 FLAT SOLID COLORS ONLY (ZERO gradients, ZERO gray tones, ZERO bloom, ZERO extra colors):
1. Pure jet black (#000000): bold decisive tapered manga ink outlines (minimum printable weight >= 0.22mm at {width_mm}mm width), expressive solid black pupils/eyelashes, clean solid black graphic shadow blocks, solid jet-black dark outfits/backdrops.
2. Pure warm white (#FBF9F4): clean lit character skin, lit hair, lit white clothing/wings, pure solid clean empty background canvas, crisp white text inside compact corner studio badges.
3. Flat solid matte metallic gold (#C99A2E, restrained 5%-15% area ONLY): apply ONLY to {gold_allowlist: e.g. hero display lettering, metallic star hairpins, chains, focal emblem}. NEVER put gold on hair, skin, face, or dark cloth.

DECLUTTERING & ANTI-HALLUCINATION (CRITICAL):
- Remove all faint background facets, swirling fog/clouds, lens flares, outer text glows, overlapping watermark text, and all microscopic unprintable fine print (< 2mm tall at {width_mm}mm board scale).
- Simplify busy sheer-lace or mesh gradients into clean bold flat black-and-white shapes with zero stippling or speckled dots.
- NEVER invent extra woodcut hatching, feather strokes, decorative lines, or new objects inside originally smooth solid dark silhouettes; keep flat dark masses clean, smooth jet black.
```

---

## 模板 2：繁碎二次元彩图 → 白油彩印异形钥匙扣净图（`white_color_silk` + `contour`）

```text
Edit the source image into a clean, print-ready vibrant anime merch illustration for a die-cut white-soldermask color-silkscreen PCB keychain ({width_mm} x {height_mm} mm).

INVARIANTS:
- Preserve exact character likeness, pose, colors, and anime cel-shaded style.

EDITS:
- Replace the entire background cleanly with pure flat solid white (#FFFFFF), removing all scenery, background text, clouds, shadows, and floating particles.
- Ensure the character's outer contour is crisp, continuous, and compact with generous pure white margin around all sides (extra margin at top center for a lanyard hole).
- Remove any microscopic corner logos, watermarks, or copyright text.
- Boost color clarity slightly for vivid UV silkscreen printing without changing character palette.
```

---

## 模板 3：繁碎原图 → 0.8mm 赛博 FR-4 透光画剪影稿（`cyber_translucent`）

```text
Edit the source image into a stark 2-color laser-cut stencil illustration for a 0.8mm backlit FR-4 translucent PCB light-art plaque ({width_mm} x {height_mm} mm).

STRICT 2 FLAT SOLID COLORS ONLY:
- Pure jet black (#000000): opaque copper & black solder-mask regions, including a solid outer border frame.
- Pure bright white (#FFFFFF): large, bold, contiguous translucent glowing light windows (eyes, magic circle, highlights, luminous wings/background shapes).

CONSTRAINTS:
- Preserve recognizable character silhouette and key luminous focal motifs from the source image.
- Keep every black bridge and white window >= 0.40mm wide at {width_mm}mm scale.
- ZERO gray tones, ZERO gradients, ZERO soft glow falloff, ZERO stippling, ZERO fine hairlines or microscopic text.
```
