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
- Agent Skill 定义：[skills/lceda-art2pcb/SKILL.md](skills/lceda-art2pcb/SKILL.md)

## 快速开始（Phase 0 开发版）

### 环境要求
- Windows 10/11（x64）
- 嘉立创EDA专业版客户端 **V4.1.70+**（已验证 `V4.1.126`）
- Python 3.11+ 与 [uv](https://docs.astral.sh/uv/)

### 安装、环境自检与物理效果预览

```powershell
uv sync --extra dev
uv run art2pcb doctor
uv run art2pcb presets
uv run art2pcb preview --front your_art.jpg --preset black_gold_enig --width 90 --height 55 --out work/preview
```

### 运行单元测试

```powershell
uv run pytest tests/unit
```

## 当前进度

- [x] Phase 0：架构规范、立项申报书、仓库骨架、领域契约与 `lceda-pro` CLI 桥接底座
- [ ] Phase 1：多工艺分层引擎、原生 `.eprj3` 构建与免费券体检、物理预览与 MCP Server
- [ ] Phase 2：可插拔 AI 绘图源联动、透光/NFC 互动模板、小白 WebUI 与真实打板验证
- [ ] Phase 3：多模型兼容性评测报告、演示视频与开源正式发布
