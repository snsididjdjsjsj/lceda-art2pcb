# 多厂商大模型兼容性评测记录（AI Agent 赛道）

> 本项目基于标准 **MCP (`stdio`)** + 标准 **`SKILL.md`**，不绑定单一模型厂商或私有宿主内核。使用同一套 9 个 MCP Tools 与 5+1 组验收用例，即可跨模型复现。

## 兼容评测矩阵（对应立项申报的 5 家全球模型厂商）

| 模型厂商 | 典型接入形态 | 挂载方式 | 工具调用与预检 | 异常自愈 (E1/E2) | 实测状态 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Google** | Antigravity (Gemini + Nano Banana 3) | MCP + `SKILL.md` + 内置生图 | 通过（已完成 N1 双面黑金书签、N2 异形钥匙扣+增量改版、N3 半调、N4 透光全链路实测） | 通过 | **已实测 PASS** |
| **DeepSeek** | DeepSeek Harness (DSH) / OpenAI 兼容 Agent | `art2pcb mcp` (`dsh-mcp-manager`) + `SKILL.md` | 计划实测 | 计划实测 | 待 Phase 2 跑全表 |
| **MiniMax** | MCP 兼容 Agent 宿主 | `art2pcb mcp` + `SKILL.md` | 计划实测 | 计划实测 | 待 Phase 2 跑全表 |
| **阿里云 (Qwen)** | Qwen-Agent / Cursor / Trae | `art2pcb mcp` + `SKILL.md` | 计划实测 | 计划实测 | 待 Phase 2 跑全表 |
| **智谱 (GLM)** | MCP 兼容 Agent 宿主 | `art2pcb mcp` + `SKILL.md` | 计划实测 | 计划实测 | 待 Phase 2 跑全表 |

## 统一复现方法

1. 在目标 Agent 宿主挂载 `art2pcb mcp`（配置见 [MCP_INTEGRATION.md](./MCP_INTEGRATION.md)）并加载 [SKILL.md](../skills/lceda-art2pcb/SKILL.md)。
2. 发送统一测试提示词：
   - *“请检查本机嘉立创EDA环境，把测试图做成 90×55mm 双面黑金沉金书签，要求满足免费券红线且通过原生 DRC 零错误验收。”*
   - *“请把尺寸改成 125×90mm 试一下，看是否会提醒超限并自动等比缩放到 100mm 以内重新构建通过。”*
3. 核对返回的 `verification_report.json` 中 `overall == "PASS"`、`format_valid == true`、`reopen_verified == true`、`drc.error_count == 0`。
