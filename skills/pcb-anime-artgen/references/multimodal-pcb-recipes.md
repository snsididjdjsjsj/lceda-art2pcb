# Nano Banana 3 / Gemini / GPT-Image / Flux 二次元 PCB 文生图配方

> 适用于支持自然语言精确指令的多模态生图模型（如 Antigravity 内置 Nano Banana 3、Gemini Image API、GPT-Image-1.5、Flux）。采用「结构化工艺契约 + 显式 Avoid」格式。

---

## 1. 黑金沉金版画书签 / 收藏卡（`black_gold_enig`）

```text
Asset type: Double-sided Black-Gold ENIG PCB art bookmark (100 x 56 mm, 16:9 horizontal)
Style/medium: Ultra-crisp 3-color flat vector woodcut / manga ink print
Subject: <用户的二次元角色、动作、氛围与可选标题>
Color palette (STRICT 3 FLAT SOLID COLORS ONLY):
- Pure jet black (#000000): bold decisive calligraphic ink outlines (minimum thickness >= 0.25mm at 10cm card scale), expressive solid black eyes/eyelashes, clean graphic woodcut shadow blocks.
- Pure crisp warm white (#FBF9F4): lit character skin, lit hair, lit light-colored clothing, pure solid clean empty background.
- Flat solid matte metallic gold (#C99A2E, RESTRAINED 5%-15% area ONLY): hero typography, metallic hairpins/stars/jewelry/chains, primary focal emblem ONLY. Never put gold on hair, skin, or faces.
Composition & manufacturability:
- Clean bold graphic readability at 10cm physical size; smooth vector-like curves with sharp tapered tips.
- If a title is requested, render it in bold clean flat vector serif typography with zero glow halo.
Avoid: gradients, gray midtones, soft shading, painterly brush strokes, outer glow halos, bloom, stippling, tiny particles, lace micro-patterns, microscopic copyright text, fragile thin hairlines, invented hatching inside flat black silhouettes, extra colors.
```

---

## 2. 白油高清彩色丝印异形钥匙扣（`white_color_silk` + `contour`）

```text
Asset type: Die-cut acrylic/PCB anime keychain (70 x 70 mm, 1:1 square)
Style/medium: High-definition vibrant anime cel-shaded merch illustration
Subject: <用户的二次元角色/萌物 Q 版或紧凑半身像>
Scene/background: Pure solid flat white background (#FFFFFF) with zero drop shadows or background scenery.
Composition & manufacturability:
- Compact, continuous outer silhouette with generous white margin around all sides (extra margin at top center for a 3.2mm lanyard hole lug).
- Bold crisp dark outer outline and clean high-saturation cel-shaded colors.
- Zero detached floating sparkles, petals, or thin fragile wisps outside the main character silhouette.
Avoid: busy background, soft background gradients, detached floating debris, cropped head or wings, watermarks, low-contrast muddy gray shading.
```

---

## 3. 赛博 FR-4 透光画（`cyber_translucent`，`0.8mm` 薄板）

```text
Asset type: 0.8mm backlit FR-4 translucent PCB light-art plaque (80 x 50 mm)
Style/medium: Stark 2-color laser-cut stencil / negative-space graphic illustration
Subject: <用户的二次元角色剪影 + 发光锚点（眼眸、法阵、羽翼或霓虹徽章）>
Color palette (STRICT 2 FLAT SOLID COLORS ONLY):
- Pure jet black (#000000): opaque light-blocking copper & black solder mask, forming a solid border frame around all edges.
- Pure bright white (#FFFFFF): contiguous backlit translucent FR-4 light windows.
Manufacturability: Every black opaque bridge and white light window must be bold and contiguous (>= 0.4mm wide at 8cm scale).
Avoid: grays, gradients, soft glow falloff, fine stippling, isolated tiny floating dots, delicate thin hairlines.
```
