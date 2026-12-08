# LCEDA-Art2PCB 开源工具链、UI/动效 Skills 与宿主集成决策

## 1. 宿主架构决策：为什么「不魔改 DSH 内核」，而是「独立内核 + MCP/Skill + 可选 DSH 插件」？

经过对本机 `D:\Deepseek Harness`（`DSH`）架构与比赛规则的联合评估，明确采用 **“独立轻内核 + 多宿主标准适配”** 策略：

| 方案 | 优点 | 风险与短板 | 结论 |
| :--- | :--- | :--- | :--- |
| **直接魔改 DSH 源码内核** | 复用 DSH 现成聊天/工作区 UI | ① 强绑定单一宿主，使用 Claude Code / Cursor / Trae / Antigravity / 嘉立创专用 Agent 的评委和用户无法直接复现，大幅拉低大众评审与社区影响力；② 上游庞大代码混入仓库，不利于评审核验原创代码 | **不采用** |
| **独立核心引擎 + MCP/Skill + 轻量独立 WebUI + 可选 DSH 插件** | ① **零宿主绑定**：DSH 可直接通过 `dsh-mcp-manager` 与 Skill 零魔改挂载，同时天然兼容所有主流 Agent 平台拿满多模型兼容性加分；② **纯小白友好**：不装任何 Agent 也能用独立浏览器 Web 工作台拖图出板；③ 如需 DSH 内嵌画布，仅需数百行轻量插件调本地 API | 需维护清晰的 API 契约（已在 `domain/` 解决） | **✅ 采用** |

---

## 2. 核心算法与工程开源库（Python 生态）

| 能力域 | 选用开源项目 / 库 | 协议 | 用途 | 状态 |
| :--- | :--- | :--- | :--- | :--- |
| **神经线稿与版画提取** | `dghs-imgutils`（ControlNet `lineart_anime` ONNX）+ `scikit-image`（滞后阈值） | MIT / BSD | 从任意彩色插画自动提取连续、粗细有致的钢笔级线稿，杜绝断线与模糊 | 已集成 |
| **语义前景/背景分离与抠图** | `rembg`（`isnet-anime` ONNX） | MIT | ① 异形钥匙扣一键精准抠图；② 黑金沉金工艺中保护角色发丝与面部不被误镀金 | 已集成 |
| **图像预处理、阴影分块与半调** | `opencv-python-headless`（Mean-Shift 赛璐珞阴影 / CLAHE）/ `Pillow` / `numpy` | Apache / MIT / BSD | 赛璐珞级平滑黑块阴影、暗底高反差小字保护、六边形沉金半调网点与 DFM 净尘 | 已集成 |
| **2D 计算几何与矢量平滑** | `Shapely` + `pyclipper` + `vtracer`（Rust 内核） | BSD-3 / MIT | 多边形 `RETR_TREE` 全层级嵌套保护、保角 Chaikin 曲线平滑、外环/内孔绕向、异形板框与质心挂孔 | 已集成 |
| **AI Agent 协议** | `mcp` (`FastMCP`) | MIT | 将 `doctor / preflight / build / modify / verify` 暴露为标准 MCP Tools | Phase 1 引入 |
| **Web 工作台后端** | `FastAPI` + `uvicorn` | MIT / BSD | 轻量本地 HTTP 服务，为 WebUI 与可选 DSH 插件提供统一后端 | Phase 2 引入 |
| **官方生态参考** | `easyeda/easyeda-cli-skill`、`easyeda/eext-image-contour-to-pcb` | MIT | 官方 V4 CLI 规范、等待屏障与图像轮廓转 PCB 参考 | 已吸收 |

---

## 3. 统一视觉设计、UI 与动效 Skills（已在本机就绪）

为确保本地 Web 工作台、物理效果预览卡片与参赛演示视频具备 **“精密硬件工坊（Precision PCB Atelier）”** 的统一高质感审美（拒绝廉价 AI 模板风），开发前端与演示素材时统一遵循以下本机已安装的 Skills：

1. **设计系统规划**：`ui-ux-pro-max`（`C:\Users\helloworld\.codex\skills\ui-ux-pro-max`）
   - 在写 WebUI 代码前先生成统一设计令牌：主视觉采用 **「哑光黑油阻焊 (`#0E1116`) + 沉金哑光金 (`#D4AF37`) + 实验室白油 (`#F8FAFC`) + 工艺蓝 (`#2563EB`)」**，数据/尺寸/DRC 数值全部使用等宽字体。
2. **前端工程规范**：`frontend-skill`（`C:\Users\helloworld\.codex\skills\frontend-skill`）
3. **交互动效原则**：`motion-design-principles`（`C:\Users\helloworld\.codex\skills\motion-design-principles`）
   - 动效服务于物理隐喻与状态反馈：正反面 PCB 卡片 3D 翻转预览、工艺材质切换平滑过渡、DFM 预检红绿灯自修复动画、步骤流水线状态推进。
4. **演示视频与自动化验证**：`product-demo-director`、`video-storyboard`、`remotion-best-practices`、`playwright-interactive`（均已位于 `C:\Users\helloworld\.codex\skills\`）。

---

## 4. Web 工作台前端技术与资源包（Phase 2）

* **基础架构**：`Vite + React 19 + TypeScript + Tailwind CSS v4`
* **组件库**：`shadcn/ui`（源码可控、克制精密的桌面工坊质感）
* **动效库**：`motion` (`motion/react`) + 精选 `Magic UI` 组件（如卡片沉金流光微效、拖拽区反馈，严格克制使用）
* **图标与字体**：`Lucide Icons` + `JetBrains Mono`（尺寸/DRC/坐标等宽数字）+ `Inter` / `Noto Sans SC`
