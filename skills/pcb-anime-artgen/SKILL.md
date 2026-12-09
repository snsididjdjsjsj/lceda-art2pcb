---
name: pcb-anime-artgen
description: 面向二次元 PCB 艺术画（书签、异形钥匙扣、吧唧、透光立牌）的专用 AI 文生图提示词与构图 Skill。覆盖 NovelAI V4.5/V5（正确使用 {}/N:: 与复杂度控制）以及 Nano Banana 3 / Gemini / GPT-Image / Flux，将普通二次元创意直接转化为符合嘉立创 10cm 实物制板物理极限的高级原画。
---

# 二次元 PCB 艺术画文生图专精 Skill (`pcb-anime-artgen`)

> 普通二次元 AI 绘画提示词追求“厚涂、柔焦、丁达尔光、极致繁碎粒子（`ultra complexity`）”，但这些元素印到 `100×56mm` 实体电路板上会直接糊线、断丝印、变脏点。本 Skill 将**嘉立创真实 PCB 物理色阶与制板工艺**前置到生图阶段，让画作从诞生第一秒就是“典藏级 PCB 谷子”。

## 什么时候启用本 Skill？

- 用户**手头没有合适的原图**，希望先用 AI 绘画（NovelAI / ComfyUI Novel Studio / Nano Banana 3 / Gemini / GPT-Image / Flux）生成适合做 PCB 艺术画的二次元立绘、书签、异形挂件或透光画。
- 需要把一句口语化需求（例如“画一个白发红瞳赛博巫女做黑金沉金书签”）编译为**符合目标模型原生语法 + 符合目标 PCB 工艺物理极限**的精准提示词。

---

## 第一步：按用户想要的“二次元谷子形态”匹配 PCB 工艺

| 用户想要的周边形态 | 推荐工艺预设 (`preset_id`) | 物理色阶与板厚 | 生图最核心的视觉约束 |
| :--- | :--- | :--- | :--- |
| **高级黑金书签 / 收藏卡 / 吧唧** | `black_gold_enig` | 哑光黑油 + 暖白丝印 + 克制沉金（5%–15%），`1.6mm` | **严格 3 色扁平版画/漫画精勾线**；粗细果断（≥0.22mm）；零灰阶渐变、零柔光晕；金色仅限主标题/星形发饰/金属饰品 |
| **异形角色钥匙扣 / 痛包挂件** | `white_color_silk` + `contour` + `--hole` | 纯白油 + 全彩 UV 丝印 + 外圈沉金描边，`1.0–1.2mm` | **纯白无杂物背景**（便于 `isnet-anime` 精准抠出闭合异形板框）；轮廓紧凑无孤立悬浮碎件；顶部留白供质心挂孔自然衔接 |
| **背光氛围立牌 / 赛博透光挂件** | `cyber_translucent` | `0.8mm` 薄板：黑油+双面铜遮光 vs 无铜无阻焊裸 FR-4 琥珀透光 | **强黑白剪影 + 大块连贯发光区**（发光眼眸、魔法阵、逆光翼/窗）；外圈留 ≥1.5mm 实心黑边保机械强度 |
| **复古黑金头像卡 / 纪念牌** | `halftone_retro` | 哑光黑油 + 六边形沉金露铜网点 + 精简白油勾边，`1.6mm` | **特写半身/头肩构图** + 强烈大光比（Chiaroscuro / Rim Light）+ 干净纯深色背景（网点化后五官依旧立体） |

详细物理色阶（含阻焊油墨色差、铜皮暗纹、客编避让与板厚建议）见 [references/pcb-merch-craft-guide.md](references/pcb-merch-craft-guide.md)。

---

## 第二步：按生图后端选择正确语法（严禁混用语法！）

### 通道 A：NovelAI Diffusion V4.5 / V5（含本机 ComfyUI Novel Studio）
完整配方见 [references/novelai-v5-pcb-recipes.md](references/novelai-v5-pcb-recipes.md)。**必须遵守 6 条 NAI V5 铁律**：
1. **禁用 Stable Diffusion 权重语法**：用 `{tag}`（×1.05）、`{{tag}}`、`[tag]`（减弱）或 `1.3::tag::` / `-1::tag::`，**绝对不要写 `(tag:1.3)`**！
2. **控制复杂度标签**：黑金版画与透光画用 `low complexity` 或 `medium complexity`，**严禁加 `ultra complexity`**（会生出印不出来的蕾丝碎点与发丝杂毛）。
3. **双层提示词结构**：Base Prompt 控制人数（`1girl, solo`）、风格、配色与全局构图；Character Prompt 单独描述角色外貌（不写 `1girl`，只写 `girl`），杜绝发色与饰品颜色串色。
4. **质量词放末尾**：使用 `very aesthetic, masterpiece, no text`（若用户明确需要排版文字，移除 `no text` 并在最末尾加 `Text: "..."` 区块）。
5. **负向词（Undesired Content）按工艺定制**：黑金版画必须强压 `gradient, soft shading, greyscale shading, watercolor, painterly, glowing aura, lens flare, tiny particles, cluttered background, watermark, copyright notice`；白油彩印挂件必须压 `busy background, floating debris, cropped head`。
6. **成本与凭据安全**：调用本机 Novel Studio 时严守免费档位/确认机制，绝不读取 `credentials.json`。

### 通道 B：多模态自然语言生图（Nano Banana 3 / Gemini Image / GPT-Image / Flux）
完整配方见 [references/multimodal-pcb-recipes.md](references/multimodal-pcb-recipes.md)。结构化模板为：
`板材尺寸与画幅 -> 严格物理色板限制 -> 二次元角色主体与构图（含挂孔/裁剪留白） -> 线宽与平面化约束 -> 明确 Avoid 清单`。

---

## 第三步：生图后的无缝衔接

- **命令行编译提示词**：可直接运行 `art2pcb stylize --mode generate --syntax novelai_v5`（或 `natural`）生成标准化提示词包。
- **生图完成后**：进入 [pcb-artwork-stylize-qa](../pcb-artwork-stylize-qa/SKILL.md) 执行视觉自检（确认无碎斑、无细碎杂字、无误镀金、人物轮廓完整），再交给 [lceda-art2pcb](../lceda-art2pcb/SKILL.md) 执行 `art2pcb preview` → `art2pcb build` 写入原生 `.eprj3` 并跑通 `DRC = 0`。
