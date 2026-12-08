# LCEDA-Art2PCB 软件工程架构设计（Architecture Specification）

> **项目定位**：面向零电路/零 EDA 基础用户的 AI 驱动「嘉立创EDA原生电路板艺术画」全自动工坊。
> **参赛赛道**：嘉立创EDA「AI驱动硬件开发—工具生态热身赛」—— **AI Agent 赛道**（Agent Skill + Workflow + MCP 工具链，支持多模型兼容性实测验证）。
> **赛程与话题**：2026-12-03 至 2027-02-12｜必填参赛话题：`#嘉立创EDA AI生态热身赛`
> **立项申报书**：详见 [PROPOSAL.md](./PROPOSAL.md)
> **核心价值**：打通 **“创意/图片 → AI 工艺分层 → 嘉立创EDA专业版 V4 原生 `.eprj3` 工程 → `lceda-pro` 原生校验与 DRC 清零 → 物理材质预览 → 免费券防踩坑下单核对卡”** 全自动化闭环，并支持自然语言增量改版与异常自愈。

---

## 1. 为什么解决的是真痛点？

零基础用户想用嘉立创每月免费打样券、2-4 层沉金 EDA 专用券或彩色丝印券制作电路板艺术画（挂件、书签、名片、桌面摆件）时，普遍卡在 5 个硬门槛：

1. **普通“图片转 Gerber”工具无法核销 EDA 专用券**：例如“2-4层沉金EDA专用券”要求必须从**嘉立创EDA原生工程**一键下单，普通 Gerber 上传会直接显示优惠券不可用。
2. **不知道如何把一张普通图拆成真实 PCB 物理工艺层**：把画印成塑料感贴纸很容易，但要做出**黑油沉金露铜、白油彩色丝印、铜皮暗纹、FR-4 透光开窗、闭合异形板框与防歪挂孔**，手工在 EDA 里处理极其耗时。
3. **极易踩中制造与镜像翻车坑**：黑白极性反了、背面忘记镜像或镜像两次、细线低于制板工艺极限断线、孤立碎铜、尺寸不小心超 `100×100mm` 导致触发收费。
4. **看不见最终真实物理效果**：没打板前不知道黑油+沉金反光、白油+彩印、背光透光实际长什么样。
5. **想加一点点互动科技感（如 NFC 感应名片 / 透光亮灯）却完全不懂电路**：连最简单的 2~3 个元件也不知道怎么画原理图、选立创商城基础库 `C 编号` 以及避免正面铜皮屏蔽 NFC 信号。

---

## 2. 核心软件工程原则

1. **Plan / Preflight 先于 Build（先预检、再写工程）**
   所有生成任务先产出冻结的 `DesignSpec` 与 `PreflightReport`（尺寸红线、免费券合规项、工艺极限、物料清单），预检通过后才驱动 `lceda-pro` 写入工程。
2. **零硬绑定的可插拔架构（Pluggable Providers）**
   - **默认零外部依赖**：任何开源用户/评委只需本地图片即可 100% 跑通全流程。
   - **可选 AI 绘图联动**：通过松耦合 HTTP 接口无缝对接本机已有的 **ComfyUI / `ComfyUI-NAI-Simple-Workbench`（Novel Studio）** 或通用生图 API，提供专门面向 PCB 工艺优化的构图与提示词配方。
3. **凭据与隐私严格隔离**
   绝不读取、复制或持久化外部插件（如 `ComfyUI-NAI-Simple-Workbench`）的 `credentials.json` 或明文 API Key；联动仅走本地受控 HTTP 接口或只读输出归档。
4. **以“最终原生几何”重建预览（Single Source of Truth）**
   预览图绝不直接拿输入原图 P 一下充数，而是从写入 `.eprj3` 的**最终原生多边形/图元数据**反向光栅化渲染，保证“预览看到什么，嘉立创工厂就做出什么”。
5. **独立会话验收闭环（Independent Session Verification）**
   遵循嘉立创官方最佳实践：写入前先过 `lceda-pro format validate` 静态校验，写入后关闭并开启独立 `--headless` 会话重开验证可编辑性、板框闭合与原生 `pcb_Drc`。
6. **诚实能力边界（Honest Capability Boundaries）**
   校验报告明确区分：
   - **程序已硬校验**：尺寸、板框闭合、最小线宽/间距、孤立碎铜、底面单次镜像、原生格式与 DRC；
   - **需用户下单页核对**：优惠券实时有效期、账号领券状态、实物油墨色差。

---

## 3. 五层模块化系统架构

依赖方向严格单向向下（上层依赖下层，下层禁止反向依赖上层）：

```mermaid
flowchart TD
    subgraph L5["Layer 5: 交付交互层 (Interfaces)"]
        CLI["CLI (Typer + Rich)"]
        MCP["MCP Server (FastMCP)"]
        SKILL["Agent Skill (SKILL.md)"]
        WEB["WebUI (FastAPI + 轻量前端)"]
    end

    subgraph L4["Layer 4: 编排与规则层 (Orchestration & Rules)"]
        ORCH["Workflow Orchestrator (Plan -> Build -> Verify)"]
        RULES["Coupon & DFM Rules Engine (100x100红线/工艺极限/下单清单)"]
    end

    subgraph L3["Layer 3: 核心算法与桥接层 (Pipeline & Bridge)"]
        PROV["ArtSourceProvider (Local / ComfyUI Novel Studio / Generic API)"]
        SEG["Image Segment & Style (抠图 / 双色版画 / 沉金分层 / 半调 / 透光)"]
        VEC["Geometry & Vectorizer (Shapely / 绕向 / 圆角异形框 / 重心挂孔 / 镜像)"]
        PREV["Physics Preview Renderer (黑金 / 白油彩印 / 透光仿真预览)"]
        MICRO["Micro-Circuit Templates (可选: NFC天线+防屏蔽挖空 / 透光背光LED)"]
        BRIDGE["LCEDA-Pro Bridge (lceda-pro --headless / invoke / format validate / DRC)"]
    end

    subgraph L2["Layer 2: 领域契约层 (Domain Models)"]
        DOMAIN["Pydantic v2 Schemas (DesignSpec / CraftPreset / LayerGeometry / Reports)"]
    end

    CLI & MCP & SKILL & WEB --> ORCH
    ORCH --> RULES & PROV & SEG & VEC & PREV & MICRO & BRIDGE
    RULES & PROV & SEG & VEC & PREV & MICRO & BRIDGE --> DOMAIN
```

---

## 4. 目录结构规范

```text
d:\嘉立创比赛\
├── pyproject.toml                  # uv 项目配置、依赖锁定与脚本入口
├── README.md                       # 项目总览（中英文）、快速开始、实物与效果展示
├── .gitignore
├── docs/
│   ├── ARCHITECTURE.md             # 本文档：架构与工程规范
│   ├── ROADMAP.md                  # 里程碑计划与各阶段验收标准（Definition of Done）
│   └── FREE_COUPON_GUIDE.md        # 面向纯小白的嘉立创免费券/沉金券/彩印券避坑指南
├── skills/
│   └── lceda-art2pcb/
│       └── SKILL.md                # 面向 AI Coding Agent 的标准 Skill 指令与约束
├── src/
│   └── lceda_art2pcb/
│       ├── __init__.py
│       ├── domain/                 # 纯数据结构与工艺预设契约（无外部副作用）
│       │   ├── models.py           # DesignSpec, BoardConfig, LayerArtifact, VerificationReport
│       │   └── presets.py          # 黑金沉金 / 白油彩印 / 赛博透光 / 异形挂件等内置工艺预设
│       ├── providers/              # 可插拔素材输入层
│       │   ├── base.py             # ArtSourceProvider 抽象协议
│       │   ├── local_image.py      # 本地图片导入（零外部依赖默认实现）
│       │   └── novel_studio.py     # 松耦合对接 ComfyUI-NAI-Simple-Workbench HTTP/归档
│       ├── pipeline/               # 纯算法处理管线（可在无 EDA 的 CI 环境全量测试）
│       │   ├── preprocess.py       # 裁剪、安全区缩放、抠图、去噪
│       │   ├── layer_split.py      # 工艺分层（铜皮/阻焊开窗/彩印/半调网点/透光）
│       │   ├── vectorize.py        # 掩膜转闭合多边形、内外环绕向、细线保护、异形框、重心挂孔
│       │   ├── preview.py          # 从最终原生几何重建正反面物理工艺预览图
│       │   └── micro_circuit.py    # （Phase 2）可选 NFC 天线与背光 LED 标准微电路生成器
│       ├── rules/                  # 规则与防踩坑体检引擎
│       │   ├── coupon_rules.py     # 100x100mm、层数、板厚、原生工程下单等免费券规则检查
│       │   └── dfm_rules.py        # 最小线宽/间距、孤立碎铜、板边安全距、闭合性、单次镜像校验
│       ├── bridge/                 # 嘉立创EDA专业版 V4 CLI 驱动层
│       │   ├── cli_runner.py       # lceda-pro 发现、管道捕获 JSON、headless 会话生命周期
│       │   ├── js_templates.py     # 经过真机验证的扩展 API JS 原子脚本模板
│       │   └── project_builder.py  # .eprj3 生成、format validate、独立重开 DRC 验收、ZIP 打包
│       ├── orchestrator.py         # 顶层编排器：plan() -> build() -> verify() -> export_guide()
│       ├── cli/                    # Typer + Rich 命令行入口
│       ├── mcp/                    # FastMCP Server（供各类 AI Agent 直接调用）
│       └── web/                    # （Phase 2）FastAPI + 极简前端，面向零基础小白拖拽出板
├── tests/
│   ├── unit/                       # 纯算法/几何/规则单元测试（CI 必跑，秒级完成）
│   └── integration/                # 真机 lceda-pro --headless 端到端集成测试
└── examples/                       # 公开示例素材、预设配方与验收输出样例
```

---

## 5. 与本机 `ComfyUI-NAI-Simple-Workbench`（Novel Studio）的联动设计

已排查确认本机 `D:\ConfyUI\ComfyUI\ComfyUI\custom_nodes\ComfyUI-NAI-Simple-Workbench` 已提供完整的本地 HTTP API（`/nai-simple/studio/status`、`/nai-simple/studio/generations`、`/nai-simple/studio/preflight`、`/nai-simple/studio/design` 等）。

我们在 `providers/novel_studio.py` 中采用**两级松耦合对接**：

1. **Level 1（只读归档联动，最安全零风险）**：
   直接列出或读取 `Novel Studio` 最近生成的归档作品及配方（调用 `GET /nai-simple/studio/generations` 或读取归档目录），一键挑选满意的画作送入 `Art2PCB` 管线。
2. **Level 2（PCB 工艺感知提示词辅助，严格遵守成本档位）**：
   内置专门针对不同 PCB 工艺的构图约束词包：
   - **黑金沉金版画风**：高对比度黑白版画/木刻线条、干净主体轮廓、避免灰阶渐变与细碎噪点；
   - **白油彩色丝印风**：高饱和度扁平赛璐璐/插画色块、清晰边缘、留白友好；
   - **赛博透光风**：暗底强发光锚点（眼睛/法阵/霓虹轮廓）便于自动提取透光开窗区。
   所有触发式生图遵循原插件的 **Plan/Preflight 与成本分档确认**，绝不静默刷付费 Anlas 额度。

---

## 6. 核心工艺预设矩阵（MVP → 冲奖版）

| 预设 ID | 中文名称 | 适用优惠券 | 物理层映射策略 | 阶段 |
| :--- | :--- | :--- | :--- | :--- |
| `black_gold_enig` | 经典黑金沉金版画 | 2-4层沉金 EDA 专用券 / 免费打样券 | 黑色阻焊 + 完整铜面 + 亮金区阻焊开窗（沉金）+ 白色丝印高光 + 圆角/异形板框 | Phase 1 (MVP) |
| `white_color_silk` | 白油高清彩色丝印 | 彩色丝印券 | 白色阻焊 + 彩色丝印主体 + 可选边缘沉金边框装饰 + 圆角/异形板框 | Phase 1 (MVP) |
| `halftone_retro` | 复古黑金半调网点 | 2-4层沉金 EDA 专用券 | 任意照片自动转几何网点/线雕矩阵，在单色油墨+沉金上还原照片明暗层次 | Phase 1.5 |
| `cyber_translucent` | 赛博 FR-4 透光画 | 免费打样券（薄板 0.6/0.8mm） | 双面去铜 + 双面阻焊开窗形成透光区，其余区域黑油+铜皮遮光 | Phase 2 |
| `nfc_card_addon` | NFC 互动名片叠加 | 沉金券 / 免费券 | 背面自动植入标准 13.56MHz PCB 线圈 + NTAG 焊盘，**自动挖空正面防屏蔽铜皮**，走通原理图→PCB→DRC=0 | Phase 2（冲奖王牌） |

---

## 7. 关键质量门禁（Quality Gates）

每一次工程构建结束，自动输出 `verification_report.json` 与 `README_下单核对卡.md`，必须全部满足以下门禁才标记 `OVERALL = PASS`：

1. **格式门禁**：`lceda-pro format validate` 返回 `ok: true` 且 0 error。
2. **会话门禁**：关闭后经独立 `--headless` 会话重开 `.eprj3`，确认工程、PCB 文档、图元完整可编辑。
3. **DRC 门禁**：客户端原生 `pcb_Drc` 检查通过（`error_count == 0`）。
4. **几何与制造门禁**：板框严格闭合、尺寸 `≤ 100.0×100.0mm`（免费券模式）、无零面积/自交多边形、底面仅镜像一次、最小露铜/丝印特征满足工艺下限。
5. **可追溯门禁**：记录所有输入哈希、输出 `.eprj3` ZIP 的 SHA-256、物理重建预览图与下单参数核对表。
