# LCEDA-Art2PCB

> 面向零基础用户的 AI 驱动「嘉立创EDA专业版原生电路板艺术画」智能体与工程化工作流。
>
> **参赛话题**：`#嘉立创EDA AI生态热身赛`（AI Agent 赛道）

---

## 项目简介

`LCEDA-Art2PCB` 基于 **嘉立创EDA专业版 V4 客户端内置 CLI（`lceda-pro`）** 与 **`.eprj3` 原生工程格式** 构建，解决零电路基础用户在使用嘉立创每月免费打样券、2-4 层沉金 EDA 专用券或彩色丝印券制作电路板艺术画时的真实工程痛点：

- **原生 `.eprj3` 闭环交付**：直出嘉立创EDA 原生可编辑工程（而非无法核销 EDA 专用券的纯 Gerber），支持客户端一键下单与后续微调。
- **多工艺智能分层**：支持黑金沉金版画、白油彩色丝印、复古半调网点与透光开窗分层，自动处理内外环绕向、异形闭合板框、质心防歪挂孔与底面单次生产镜像。
- **免费券与 DFM 硬门禁自愈**：内置 `100×100mm` 免费红线检查、最小特征保护、孤立碎铜清理、`lceda-pro format validate` 静态校验及独立 `--headless` 会话 `pcb_Drc` 闭环复验。
- **物理重建预览与自然语言增量改版**：直接从最终写入工程的原生几何反向渲染正反面效果，并支持在原工程上按自然语言指令完成增量改版。
- **可插拔素材源 & 多模型兼容**：默认零依赖支持任意本地图片，同时可松耦合对接 ComfyUI / Novel Studio 等绘图后端，并提供标准 `SKILL.md` 与 MCP 接口适配多厂商大模型。

## 工程文档

- 架构设计：[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- 研发路线图与验收标准：[docs/ROADMAP.md](docs/ROADMAP.md)
- 赛事立项申报书：[docs/PROPOSAL.md](docs/PROPOSAL.md)
- 小白免费券避坑指南：[docs/FREE_COUPON_GUIDE.md](docs/FREE_COUPON_GUIDE.md)
- MCP 与多宿主挂载指南：[docs/MCP_INTEGRATION.md](docs/MCP_INTEGRATION.md)
- 多厂商大模型兼容评测：[docs/MODEL_COMPATIBILITY.md](docs/MODEL_COMPATIBILITY.md)
- 官方 5+1 组真机验收报告：[benchmarks/ACCEPTANCE_REPORT.md](benchmarks/ACCEPTANCE_REPORT.md)
- Agent Skill 套件（3 技能模块化协作）：
  - 主控编排 Skill：[skills/lceda-art2pcb/SKILL.md](skills/lceda-art2pcb/SKILL.md)
  - 二次元 PCB 文生图专精 Skill（NovelAI V4.5/V5 + 多模态）：[skills/pcb-anime-artgen/SKILL.md](skills/pcb-anime-artgen/SKILL.md)
  - 原图风格化重绘与防幻觉视觉质检 Skill：[skills/pcb-artwork-stylize-qa/SKILL.md](skills/pcb-artwork-stylize-qa/SKILL.md)

## 快速开始（Phase 0 开发版）

### 环境要求
- Windows 10/11（x64）
- 嘉立创EDA专业版客户端 **V4.1.70+**（已验证 `V4.1.126`）
- Python 3.11+ 与 [uv](https://docs.astral.sh/uv/)

### 快速开始（CLI 全链路）

```powershell
uv sync --extra dev
uv run art2pcb doctor
uv run art2pcb presets

# 1A. 无图起手：生成适配 NovelAI V5 的二次元黑金沉金文生图提示词任务包
uv run art2pcb stylize --mode generate --syntax novelai_v5 --preset black_gold_enig --subject "white-haired shrine maiden, red eyes, star halo" --width 100 --height 56 --out work/front_nai.png

# 1B. 有繁碎彩图：生成 PCB 三色版画保真重绘任务包（支持 Nano Banana / Gemini / ComfyUI）
uv run art2pcb stylize --mode edit --image front.jpg --preset black_gold_enig --width 100 --height 56 --out work/front_3tone.png

# 2. 离线 4K 物理预览与真实 DFM 线宽/碎斑自检
uv run art2pcb preview --front front.jpg --back back.jpg --preset black_gold_enig --width 100 --height 56 --out work/preview

# 3. 端到端生成原生 .eprj3 工程 + format validate + 独立重开 DRC=0 + 交付 ZIP + 下单核对卡
uv run art2pcb build --name My_ArtPCB --front front.jpg --back back.jpg --preset black_gold_enig --width 100 --height 56 --out work/my_pcb

# 4. 在原 .eprj3 上增量改版（改尺寸/挂孔/铭牌，保留免费券约束并自动复验 DRC=0）
uv run art2pcb modify --work-dir work/my_pcb --width 85 --height 48 --hole --hole-dia 3.5 --back-label "LCEDA-Art2PCB"

# 5. 对任意现有 .eprj3 独立执行格式校验、板框闭合门禁与重开 DRC 验收
uv run art2pcb verify --project work/my_pcb/My_ArtPCB

# 6. 在桌面可视化拉起嘉立创EDA专业版打开工程（可选截屏）
uv run art2pcb open --project work/my_pcb/My_ArtPCB

# 7. 启动标准 FastMCP 服务（供 DSH / Antigravity / Claude / Cursor 等宿主挂载）
uv run art2pcb mcp

# 8. 启动本地桌面级 Web 工作台（Three.js PBR 3D 影棚 + 2D 印前 CAD + React Flow 节点工作流）
cd web; npm install; npm run build; cd ..
uv run art2pcb web --port 8765

# 9. 一键复现官方 5+1 组真机验收用例（N1/N2/N3/E1/E2/N4）
uv run python benchmarks/run_acceptance.py
```

### 运行单元测试

```powershell
uv run pytest tests/unit
```

## 当前进度

- [x] Phase 0：架构规范、立项申报书、仓库骨架、领域契约与 `lceda-pro` CLI 桥接底座
- [x] Iteration 1.1：可插拔 AI 三色版画风格化 + 零损 Lab 分色 + Rust `vtracer` 三次贝塞尔矢量化 + 4K 物理预览与真实 DFM 审计
- [x] Iteration 1.2：原生 `.eprj3` 全量矢量构建、增量改版（`build / modify / verify`）、独立重开 `DRC=0` 与新手下单核对卡
- [x] Iteration 1.3：`FastMCP` Server（9 工具）、自动黑/白油与板厚写入、第四种 `cyber_translucent` 透光工艺、6/6 赛事官方真机验收 PASS 及二次元 PCB 专精 AI 生图/重绘/质检 3-Skill 套件
- [x] Iteration 2.1：桌面级本地 Web 工作台 `LCEDA-Art2PCB Studio`（Three.js WebGL PBR 物理 3D 影棚与 5 层实体爆破、2D 印前 CAD 卷帘对比与 DFM 红区热力图、React Flow 可扩展节点工作流、自由拉伸/折叠分栏与离线思源黑体）
- [ ] Iteration 2.2：NFC 互动名片线圈模块、多厂商大模型兼容实测与真实嘉立创实物打板对照
- [ ] Phase 3：演示视频与开源正式发布
