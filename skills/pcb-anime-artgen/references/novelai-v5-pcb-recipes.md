# NovelAI Diffusion V4.5 / V5 二次元 PCB 艺术画专精配方

> 严格遵循 NovelAI V4.5 / V5 官方提示词规范（使用 `{}` / `[]` / `N::text::` 权重、`low/medium complexity`、Base/Character 分离，绝不混入 Stable Diffusion `(tag:1.2)` 语法）。

---

## 1. 黑金沉金版画风（`black_gold_enig`）— 书签 / 收藏卡

- **推荐画幅**：`1216 × 832`（横版）或 `1024 × 1024`（方卡）；若是 `100×56mm` 书签，构图保持 16:9 视觉重心。
- **Base Prompt 模板**：
```text
1girl, solo, upper body, dynamic portrait, {limited palette}, {{black, white, and metallic gold only}},
woodcut print, ink illustration, clean bold vector lineart, crisp tapered black outlines,
flat color, dramatic solid black cel shadows, pure white background, minimalist graphic design,
{gold jewelry and star hairpins only}, medium complexity,
The illustration is a high-contrast 3-color flat woodcut print designed for black-and-gold metal engraving, with decisive bold black ink strokes, clean white unshaded skin and clothing, and restrained flat matte gold accents only on metallic ornaments and display lettering.
very aesthetic, masterpiece, no text
```
- **Character Prompt 模板**（独立隔离角色外貌，避免发色串色）：
```text
girl, <发色/发型如 long flowing hair>, <表情与眼神如 confident smile, expressive dark eyelashes>,
<服饰剪影如 gothic ribbon collar, angel wing silhouette>, small metallic gold star hairpins
```
- **Undesired Content（负向词）**：
```text
lowres, bad anatomy, bad hands, blurry, gradient, soft shading, greyscale gradient, painterly, watercolor,
3d, photorealistic, glowing aura, lens flare, bloom, bokeh, sparkle particles, busy background,
lace micro-pattern, stippling, halftone, sketch lines, messy hatching, watermark, signature, copyright notice,
pink, blue, purple, green, red, colorful
```
- **调优诀窍**：
  - 若画面灰阶过渡太多：在 Base Prompt 加强 `1.4::flat color::, 1.3::high contrast::, -1.2::soft shading::`。
  - 若需要版画主标题文字：去掉 `no text`，改为 `english text, typography, bold serif lettering` 并在末尾追加 `Text: "YOUR TITLE"`。

---

## 2. 白油高清彩色丝印异形钥匙扣（`white_color_silk` + `contour`）

- **核心目标**：人物轮廓完整闭合、纯白干净底、无悬浮碎屑、顶部留白方便自动打挂孔。
- **Base Prompt 模板**：
```text
1girl, solo, chibi or compact full body, centered composition, generous white margin at top,
{pure solid white background}, {clean outer silhouette}, vibrant anime cel shading, crisp dark outlines,
flat vivid colors, sticker art style, acrylic keychain merch design, medium complexity,
The character has a compact unified silhouette with no detached floating petals or scattered particles, isolated cleanly on a pure solid white background ready for die-cut keychain contour extraction.
very aesthetic, masterpiece, no text
```
- **Undesired Content**：
```text
lowres, bad anatomy, bad hands, busy background, complex background, scenery, shadow on background,
floating petals, scattered particles, detached objects, cropped head, cut off, blurry, watermark, signature
```

---

## 3. 赛博 FR-4 透光画（`cyber_translucent`，`0.8mm` 薄板）

- **核心目标**：极简强黑白剪影 + 大块连贯亮白透光区（眼睛、光环、法阵、翅膀）。
- **Base Prompt 模板**：
```text
1girl, solo, dramatic silhouette, {stark black and white}, {pure two-tone monochrome},
solid jet black background, glowing bright white eyes, glowing geometric magic circle halo behind head,
bold stencil art, laser-cut papercut aesthetic, clean thick black bridges, low complexity,
A stark two-tone black-and-white stencil illustration where bold contiguous white glowing shapes stand out against solid jet black, zero gray midtones and zero tiny dots.
very aesthetic, masterpiece, no text
```
- **Undesired Content**：
```text
color, colorful, greyscale, gradient, soft glow, fog, smoke, blur, fine hatching, tiny dots,
stippling, complex texture, busy details, lowres, watermark
```

---

## 4. 复古黑金半调网点摆件（`halftone_retro`）

- **核心目标**：大特写五官 + 强明暗对比（网点化后脸部依然立体清晰）。
- **Base Prompt 模板**：
```text
1girl, solo, close-up portrait, head and shoulders, {dramatic chiaroscuro lighting}, strong rim light,
monochrome, high contrast black and white, clean dark solid background, crisp facial features,
bold ink contours, pop art poster composition, medium complexity,
very aesthetic, masterpiece, no text
```
- **Undesired Content**：
```text
flat low contrast, washed out, busy background, tiny face, full body, distant view, blurry,
fog, motion blur, watermark, signature
```
