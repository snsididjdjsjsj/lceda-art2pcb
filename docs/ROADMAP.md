# LCEDA-Art2PCB 研发路线图与验收标准（Roadmap & DoD）

> 距离比赛提交（二月）时间充裕，采用 **“小步快跑、每阶段可独立交付验收”** 的软件工程节奏，确保任何节点都有完整可提交的高质量版本。

---

## Phase 0：工程底座与 `lceda-pro` CLI 闭环验证（预计 3–4 天）

**目标**：建立规范的代码仓库与测试体系，彻底摸清并封装 `lceda-pro V4.1.126` 的真实行为（零猜想）。

- [x] 初始化 Git 仓库、`pyproject.toml`（`uv` 依赖管理）、`.gitignore` 与标准 `src/` 目录结构
- [x] 完成 `domain/models.py` 与 `domain/presets.py` 数据契约定义
- [x] 完成 `bridge/cli_runner.py`：封装 `lceda-pro` 发现、Windows 管道 JSON 解析、`doctor`、`open --headless`、`session close/abort`、`invoke`、`format validate`
- [x] 真机冒烟测试：通过 Python 全自动创建一个最小 `.eprj3` 工程 → 写入闭合板框 + 原生 `FILL` 多边形 + 丝印文本 → `format validate` 校验 → 独立 `--headless` 会话重开 → 跑原生 `pcb_Drc` 并确认 `totalCount == 0` → 安全关闭会话
- [x] 完成官网立项报名（已提交审核）

**Phase 0 验收标准（DoD）**：
- `pytest tests/unit` 全绿；
- 一条集成测试命令可无人工干预跑通“建工程 → 写图元 → 重开验证 → DRC 检查 → 打包 ZIP”。

---

## Phase 1：Art2PCB 核心引擎 MVP（预计 1–2 周）

**目标**：跑通零基础小白“本地图片 → 嘉立创EDA原生 `.eprj3` → 免费券下单核对卡”全链路。

- [x] 实现 `pipeline/preprocess.py` & `pipeline/layer_split.py` & `stylize/`：
  - 支持 **黑金沉金版画 (`black_gold_enig`)**、**白油彩色丝印 (`white_color_silk`)** 与 **复古半调网点 (`halftone_retro`)**；
  - 支持繁碎图繁碎度诊断、可插拔 **AI 三色版画减法重绘**（Nano Banana / Gemini / ComfyUI）与零损 Lab 分色；
  - 支持一键自动抠图（`rembg:isnet-anime`）生成平滑闭合 **异形板框 + 质心防歪挂孔**。
- [x] 实现 `pipeline/vectorize.py`：
  - 集成 Rust `vtracer` 三次贝塞尔样条矢量化、CW 外环 / CCW 内孔绕向、底面单次镜像与亚 10 微米自适应采样。
- [x] 实现 `rules/coupon_rules.py` & `pipeline/quality_audit.py`：
  - 100×100mm 免费券红线体检与自动修复、基于 `distanceTransform` 的真实毫米级线宽/碎斑自检、自动生成小白 `README_下单核对卡.md`。
- [x] 实现 `pipeline/preview.py` & `bridge/project_builder.py` & `orchestrator.py`：
  - 4K 超采样物理预览、`art2pcb build / modify / verify` 原生 `.eprj3` 写入、静态 `format validate` 与独立重开 `DRC=0` 闭环。
- [x] 实现 `mcp/`（`MCPServer` / FastMCP 标准服务，暴露 9 个工具）+ `art2pcb open` + `cyber_translucent` 透光工艺 + 5+1 组官方可复现验收用例脚本。

**Phase 1 验收标准（DoD）**：
- 拿 3 张不同风格的真实图片（二次元立绘、普通照片、极简 Logo）一键跑通，均生成 `OVERALL=PASS` 的 `.eprj3` 工程、预览图和下单核对卡；
- 可在嘉立创EDA专业版客户端直接双击打开编辑并调起一键下单检查优惠券可用；
- 任意 AI Coding Agent 挂载 MCP + Skill 后，用一句中文即可驱动生成完整工程。

---

## Phase 2：生态联动、透光/NFC 互动冲奖模块 & 小白 WebUI（预计 2 周）

**目标**：拉开与普通参赛作品的代差，打造真正具备冲刺前 35 / 前 7 实力的亮点。

- [ ] 实现 `providers/novel_studio.py`：
  - 松耦合对接本机 `ComfyUI-NAI-Simple-Workbench`（读取作品库 + 内置 PCB 工艺友好型构图提示词配方 + 严守免费/付费档位确认）。
  - 增加通用生图 API 适配层，保障无 NovelAI 的开源用户同样可玩“文生 PCB 艺术画”。
- [ ] 实现 `cyber_translucent`（赛博 FR-4 透光预设：双面去铜+双面开窗）。
- [ ] 实现 `pipeline/micro_circuit.py`（**硬核加分王牌**）：
  - **一键挂载 NFC 电子名片模块**：在背面安全区自动生成标准 13.56MHz 线圈 + NTAG213/215 焊盘（使用立创商城真实 `C 编号` 官方封装），并**自动对正面对应天线区域执行防屏蔽铜皮挖空**，走通**原理图 → 网表 → PCB → 原生 DRC=0**完整闭环！
  - （可选）**透光背光 LED 模块**：根据正面透光区质心在背面自动配反向贴装 LED + 限流电阻 + Type-C 供电。
- [ ] 实现 `web/` 轻量本地 Web 工作台（FastAPI + 简洁拖拽页面）：让完全不懂命令行的纯小白也能在浏览器里“拖图 → 选工艺 → 实时预览 + 免费券红绿灯 → 一键导出 `.eprj3`”。
- [ ] **真实打板验证**：使用嘉立创每月免费券/彩印券实际下单打样 2~3 块不同工艺（黑金沉金 + 白油彩印 + NFC 互动挂件）的实物板，拍摄高清实物照与手机碰一碰演示视频！

**Phase 2 验收标准（DoD）**：
- WebUI、CLI、MCP 三端一致复用同一套 `Orchestrator`；
- NFC 互动艺术画走通完整原理图+PCB+DRC=0；
- 至少获得 2 块真实打样实物照片，验证预览图与实物高度一致。

---

## Phase 3：开源工程化包装与比赛冲刺（预计 1 周）

**目标**：让评委打开 GitHub 仓库的第一眼就觉得“这是一个高完成度的明星开源项目”。

- [ ] 配置 GitHub Actions CI（自动跑 `pytest tests/unit` 与 `ruff` 代码检查，README 挂绿标）
- [ ] 撰写高质量中英文 `README.md`（核心痛点、架构图、3 分钟小白上手、GIF 动图演示、虚拟预览 vs 实物打板对比图、多模型/多案例评测表）
- [ ] 录制 2–3 分钟精华演示视频（展示：一句话通过 AI + Novel Studio/图片 → 自动出板 → 嘉立创EDA 打开确认 → 真实实物展示）
- [ ] 完成 OSHWHub 赛事页面作品提交与开源仓库校验
