---
name: lceda-art2pcb
description: 面向零基础用户的嘉立创EDA专业版原生电路板艺术画自动化设计与校验工作流。支持繁碎图复杂度诊断、AI 三色版画语义减法重绘（适配 Nano Banana / Gemini / ComfyUI）、Rust vtracer 三次贝塞尔矢量化、.eprj3 原生写入、format validate 与独立 --headless 原生 DRC 零错误闭环。
---

# LCEDA-Art2PCB Agent Skill

## 协同专精 Skills（遇到 AI 生图或繁碎原图时务必先读！）

- **用户无图起手 / 需 AI 绘画（NovelAI V4.5/V5 / ComfyUI Novel Studio / Nano Banana 3 / Gemini）**：先加载并遵循 [pcb-anime-artgen/SKILL.md](../pcb-anime-artgen/SKILL.md)，按目标二次元 PCB 谷子工艺（黑金书签 / 白油异形钥匙扣 / 赛博透光 / 半调网点）与对应模型原生语法生成“天生可制板”的高质原画。
- **用户上传了繁碎原图 / 需图生图重绘与 400% 视觉质检**：先加载并遵循 [pcb-artwork-stylize-qa/SKILL.md](../pcb-artwork-stylize-qa/SKILL.md)，锁定原图五官与构图不变项、严防 AI 凭空添加羽毛/排线幻觉，并按 6 项实物制板红线完成视觉验收后再写 `.eprj3`。

## 核心约束

1. **先探测、再诊断、后出图**：执行任何工程写入前，必须先运行 `art2pcb doctor` 验证本机 `lceda-pro` 状态，并通过 `preflight` 冻结 `DesignSpec`。
2. **繁碎图强制分流（禁止硬转烂图）**：
   - 当用户上传繁碎彩色原图（多渐变、光效、蕾丝、背景杂物、显微小字）并指定 `black_gold_enig`（黑金沉金版画）时，必须先经 `art2pcb stylize`（或调用宿主 Agent 内置生图工具，如 Antigravity Nano Banana 3 / Gemini Image / ComfyUI）执行 **PCB 专用三色（纯黑/纯白/克制纯金）版画语义减法重绘**，或明确建议用户切换为 `white_color_silk`（白油高清彩印）。
   - 重绘得到的三色版画稿送入 `art2pcb preview` 后，管线将自动识别为 `tritone_pcb_master` 并进入零损 Lab 分色与 Rust `vtracer` 三次贝塞尔矢量化。
3. **禁止跳过免费券、物理 DFM 与视觉自审门禁**：
   - 免费券模式下尺寸必须满足 `<= 100.0 × 100.0 mm`；
   - 必须检查 `thin_black_ratio`（<0.14mm 过细黑线率）、`speckle_density_per_cm2`（碎斑密度）并亲自查看渲染后的正反面 4K 预览图，确认无误镀金斑、无断线、无杂点后再写入 `.eprj3`。
4. **强制双重原生验收**：
   - 写入 `.epcb2` 后必须调用 `lceda-pro format validate --lenient` 确认 0 error；
   - 保存关闭后必须通过独立 `--headless` 会话重开 `.eprj3`，执行原生 `pcb_Drc` 检查并确认 `error_count == 0`。
5. **会话资源必清理**：每次打开的 `--headless` 会话必须在结束或异常时调用 `session close --destroy`，避免残留后台编辑器进程。

## 标准工作流（Diagnose → Stylize → Preview & Vision QA → Build & Verify）

1. `art2pcb doctor` / MCP `lceda_doctor`：检查本机 `lceda-pro` 可执行文件、版本及桥接状态。
2. `art2pcb presets` / MCP `list_craft_presets`：根据用户意图选择工艺预设（`black_gold_enig` / `white_color_silk` / `halftone_retro` / `cyber_translucent`）。
3. `art2pcb preflight` / MCP `preflight_check`：校验输入尺寸、工艺边界与免费券合规项；若触发告警，应用自动修复并二次预检。
4. `art2pcb stylize` / MCP `stylize_artwork`（针对繁碎彩图转黑金沉金）：按目标板框尺寸与物理线宽约束生成 PCB 专用三色版画重绘任务包（`host_agent` / `gemini` / `comfyui`），产出干净无杂字的三色版画主稿。
5. `art2pcb preview` / MCP `preview_artwork`：执行零损三色 Lab 分色、物理 DFM 净尘、Rust `vtracer` 三次贝塞尔矢量化、4K 超采样物理预览与物理线宽/碎斑自检，并由 Agent 视觉复核预览图。
6. `art2pcb build` / `art2pcb modify`（MCP `build_pcb_project` / `modify_pcb_project`）：将验收通过的原生几何写入 `.eprj3` 工程（自动写入默认黑/白板色与板厚），跑通 `format validate`、板框闭合门禁、独立重开 `pcb_Drc` 零错误与新手 `README_下单核对卡.md` 交付。
7. `art2pcb open` / MCP `open_in_lceda`：直接在用户桌面拉起嘉立创EDA专业版可视化打开生成的 `.eprj3` 并缩放到全板，方便用户直接核对 2D/3D 预览与下单。
